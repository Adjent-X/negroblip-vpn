"""IP geolocation, flag caching, and per-config IP history."""

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from . import store

HISTORY = store.CONFIG / "ip-history.json"
CACHE = store.CONFIG / "geo-cache.json"
FLAGS = store.CONFIG / "flags"
GEO_TTL = 7 * 86400
DNS_TTL = 3600
HISTORY_LIMIT = 90 * 86400

_lock = threading.RLock()
_cache = None
_history = None


def _load(path, default):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else default
    except (OSError, ValueError):
        return default


def _save(path, data):
    try:
        store.ensure_dirs()
        store._write(path, json.dumps(data, indent=1))
    except OSError as exc:
        store.log_event(f"could not save {path.name}: {exc}")


def _get_cache():
    global _cache
    if _cache is None:
        _cache = _load(CACHE, {})
        for key in ("ips", "dns", "servers", "edited"):
            value = _cache.get(key)
            _cache[key] = value if isinstance(value, dict) else {}
        for key in ("ips", "dns", "servers"):
            _cache[key] = {k: v for k, v in _cache[key].items() if isinstance(v, dict)}
    return _cache


def _get_history():
    global _history
    if _history is None:
        _history = {k: [r for r in v if isinstance(r, dict)] for k, v in _load(HISTORY, {}).items() if isinstance(v, list)}
    return _history


def _fetch(url, timeout=5):
    request = urllib.request.Request(url, headers={"User-Agent": "negroblip"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read(1_000_000)


def is_public(address):
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def _route_get(address):
    if os.name == "nt":
        from .win import net

        route = net.best_route(address)
        if not route:
            return []
        for adapter in net.adapters():
            if adapter["luid"] == route["luid"]:
                return ["dev", adapter["name"], "src", route["source"]]
        return []
    return subprocess.run(["ip", "-o", "route", "get", address], capture_output=True, text=True, timeout=2).stdout.split()


def _tunnel_route(host, iface):
    """Return (remote, source) when traffic to host leaves through iface."""
    try:
        if "negroblip-direct" in Path("/proc/self/cgroup").read_text():
            return None
    except OSError:
        pass
    try:
        address = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
        out = _route_get(address)
        if out[out.index("dev") + 1] != iface:
            return None
        return address, out[out.index("src") + 1]
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        return None


def _fetch_via(host, path, remote, source, timeout=4):
    connection = http.client.HTTPSConnection(host, timeout=timeout, context=ssl.create_default_context())
    connection._create_connection = lambda _addr, *args, **kwargs: socket.create_connection(
        (remote, 443), timeout, (source, 0)
    )
    try:
        connection.request("GET", path, headers={"User-Agent": "negroblip"})
        response = connection.getresponse()
        return response.read(256).decode("utf-8", "replace").strip() if response.status == 200 else ""
    finally:
        connection.close()


def _dns_public_ip(iface):
    """Ask OpenDNS for our public address over port 53, which WARP port routing leaves alone."""
    server = "208.67.222.222"
    try:
        out = _route_get(server)
        if out[out.index("dev") + 1] != iface:
            return ""
        source = out[out.index("src") + 1]
        ident = os.urandom(2)
        query = ident + b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
        for label in (b"myip", b"opendns", b"com"):
            query += bytes([len(label)]) + label
        query += b"\x00\x00\x01\x00\x01"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(3)
            sock.bind((source, 0))
            sock.connect((server, 53))
            sock.send(query)
            reply = sock.recv(512)
        if reply[:2] != ident or int.from_bytes(reply[6:8], "big") < 1:
            return ""
        address = socket.inet_ntoa(reply[-4:])
        return address if is_public(address) else ""
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        return ""


def public_ip(iface):
    from . import backend

    if backend.iface_exists("nwarp0"):
        return _dns_public_ip(iface)
    for host, path in (("api.ipify.org", "/"), ("ifconfig.me", "/ip")):
        route = _tunnel_route(host, iface)
        if route is None:
            continue
        try:
            text = _fetch_via(host, path, *route)
        except Exception:
            continue
        if is_public(text):
            return text
    return ""


def server_host(path):
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return ""
    for line in text.splitlines():
        stripped = line.split("#", 1)[0].strip()
        if stripped.lower().startswith("endpoint") and "=" in stripped:
            value = stripped.split("=", 1)[1].strip()
            return value.rsplit(":", 1)[0].strip("[]")
        parts = stripped.split()
        if len(parts) >= 2 and parts[0].lstrip("-") == "remote":
            return parts[1].strip('"\'')
    return ""


def resolve(host):
    if not host:
        return ""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    now = time.time()
    with _lock:
        entry = _get_cache()["dns"].get(host)
        if entry and now - entry.get("at", 0) < DNS_TTL:
            return entry.get("ip", "")
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return entry.get("ip", "") if entry else ""
    addresses = [info[4][0] for info in infos]
    address = next((a for a in addresses if ":" not in a), addresses[0] if addresses else "")
    with _lock:
        cache = _get_cache()
        cache["dns"][host] = {"ip": address, "all": sorted(set(addresses)), "at": now}
        _save(CACHE, cache)
    return address


def cached(address):
    with _lock:
        return _get_cache()["ips"].get(address)


def lookup(address):
    if not is_public(address):
        return None
    now = time.time()
    entry = cached(address)
    if entry and now - entry.get("at", 0) < GEO_TTL:
        ensure_flag(entry.get("code", ""))
        return entry
    info = _lookup_ipwhois(address) or _lookup_ipinfo(address)
    if not info:
        return entry
    info["at"] = now
    ensure_flag(info.get("code", ""))
    with _lock:
        cache = _get_cache()
        cache["ips"][address] = info
        _save(CACHE, cache)
    return info


def _lookup_ipwhois(address):
    try:
        data = json.loads(_fetch(f"https://ipwho.is/{address}"))
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("success"):
        return None
    conn = data.get("connection") or {}
    return {
        "ip": address,
        "code": (data.get("country_code") or "").upper(),
        "country": data.get("country") or "",
        "region": data.get("region") or "",
        "city": data.get("city") or "",
        "asn": f"AS{conn['asn']}" if conn.get("asn") else "",
        "org": conn.get("org") or conn.get("isp") or "",
    }


def _lookup_ipinfo(address):
    try:
        data = json.loads(_fetch(f"https://ipinfo.io/{address}/json"))
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("country"):
        return None
    org = data.get("org") or ""
    match = re.match(r"(AS\d+)\s*(.*)", org)
    return {
        "ip": address,
        "code": data["country"].upper(),
        "country": data["country"].upper(),
        "region": data.get("region") or "",
        "city": data.get("city") or "",
        "asn": match.group(1) if match else "",
        "org": match.group(2) if match else org,
    }


def flag_path(code):
    code = (code or "").lower()
    if not re.fullmatch(r"[a-z]{2}", code):
        return None
    return FLAGS / f"{code}.png"


def ensure_flag(code):
    path = flag_path(code)
    if path is None or path.exists():
        return path
    try:
        data = _fetch(f"https://flagcdn.com/w80/{path.stem}.png")
    except Exception:
        return None
    if not data.startswith(b"\x89PNG"):
        return None
    try:
        FLAGS.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    except OSError:
        return None
    return path


def resolve_server(path):
    host = server_host(path)
    address = resolve(host)
    info = lookup(address) if address else None
    if info and server_host(path) == host:
        with _lock:
            cache = _get_cache()
            cache["servers"][str(path)] = {"host": host, "ip": address, "at": time.time()}
            _save(CACHE, cache)
    seen = location_info(path)
    if seen:
        ensure_flag(seen.get("code", ""))
    return info


def server_info(path):
    with _lock:
        cache = _get_cache()
        entry = cache["servers"].get(str(path)) or {}
        return cache["ips"].get(entry.get("ip", ""))


def location_info(path):
    """Prefer the most recent WAN exit seen on this config, then the server itself."""
    with _lock:
        records = _get_history().get(str(path)) or []
        since = _get_cache().get("edited", {}).get(str(path), 0)
        for record in reversed(records):
            if record.get("last", 0) < since:
                break
            info = cached(record.get("public", ""))
            if info:
                return info
    return server_info(path)


def forget_server(path):
    """Drop the shown location after a config is pointed at a different server."""
    with _lock:
        cache = _get_cache()
        cache["servers"].pop(str(path), None)
        cache.setdefault("edited", {})[str(path)] = int(time.time()) + 1
        _save(CACHE, cache)


def drop_profile(path):
    """Remove the cached location and IP history of a deleted config."""
    key = str(path)
    with _lock:
        cache = _get_cache()
        cache["servers"].pop(key, None)
        cache["edited"].pop(key, None)
        _save(CACHE, cache)
        records = _get_history()
        if records.pop(key, None) is not None:
            _save(HISTORY, records)


def location_text(info):
    if not info:
        return "--"
    parts = [part for part in (info.get("city"), info.get("country")) if part]
    return ", ".join(dict.fromkeys(parts)) or "--"


def network_text(info):
    if not info:
        return "--"
    return " ".join(part for part in (info.get("asn"), info.get("org")) if part) or "--"


def record(path, public, private, endpoint, session=None):
    if not endpoint:
        endpoint = resolve(server_host(path))
    elif not is_public(endpoint):
        endpoint = resolve(endpoint) or endpoint
    info = lookup(public) or {}
    server = lookup(endpoint) or {}
    now = int(time.time())
    sample = {
        "public": public,
        "private": private,
        "endpoint": endpoint,
        "asn": info.get("asn", ""),
        "org": info.get("org", ""),
        "code": info.get("code", ""),
        "location": location_text(info) if info else "",
        "server_asn": server.get("asn", ""),
        "server_org": server.get("org", ""),
        "server_location": location_text(server) if server else "",
        "session": session,
    }
    with _lock:
        history = _get_history()
        records = history.setdefault(str(path), [])
        last = records[-1] if records else None
        same = last and all(last.get(k) == sample[k] for k in ("private", "endpoint", "session"))
        same = same and (last.get("public") == public or not last.get("public") or not public)
        if same and now - last.get("last", 0) < 600:
            last["last"] = now
            for key, value in sample.items():
                if value:
                    last[key] = value
        else:
            records.append({**sample, "first": now, "last": now})
        cutoff = now - HISTORY_LIMIT
        history[str(path)] = [r for r in records if r.get("last", 0) >= cutoff]
        _save(HISTORY, history)
    return sample


def history(path, hours):
    cutoff = time.time() - hours * 3600
    with _lock:
        records = list(_get_history().get(str(path)) or [])
    result = []
    for item in reversed(records):
        if item.get("last", 0) < cutoff:
            continue
        item = dict(item)
        if not item.get("asn") or not item.get("code"):
            info = cached(item.get("public", ""))
            if info:
                item.update(asn=info.get("asn", ""), org=info.get("org", ""), code=info.get("code", ""),
                            location=location_text(info))
        if not item.get("server_asn"):
            server = cached(item.get("endpoint", ""))
            if server:
                item.update(server_asn=server.get("asn", ""), server_location=location_text(server))
        result.append(item)
    return result


def backfill(path, hours):
    """Resolve any history entries whose geolocation lookup failed earlier."""
    changed = False
    for item in history(path, hours)[:20]:
        if item.get("public") and not item.get("code") and lookup(item["public"]):
            changed = True
        if item.get("endpoint") and not item.get("server_asn") and lookup(item["endpoint"]):
            changed = True
        flag = flag_path(item.get("code", ""))
        if flag is not None and not flag.exists() and ensure_flag(item["code"]):
            changed = True
    return changed


def endpoint_ip(value):
    value = (value or "").strip()
    if not value:
        return ""
    if value.startswith("["):
        return value[1:].split("]", 1)[0]
    if value.count(":") == 1:
        return value.split(":", 1)[0]
    return value
