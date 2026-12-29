import copy
import json
import shlex
import tempfile
import os
import re
import shutil
import time
from pathlib import Path

OLD_CONFIGS = (
    Path.home() / ".config" / "negrogate",
    Path.home() / ".config" / "umbren-vpn",
)
CONFIG = Path.home() / ".config" / "negroblip"
if os.name == "nt":
    from .win import paths as _win_paths

    CONFIG = _win_paths.user_dir()
    OLD_CONFIGS = ()
    PORTABLE = _win_paths.portable()
else:
    _ROOT = Path(__file__).resolve().parent.parent
    PORTABLE = (_ROOT / "portable").is_file()
    if PORTABLE:
        CONFIG = _ROOT / "userdata"
        OLD_CONFIGS = ()
PROFILES = CONFIG / "profiles"
SETTINGS = CONFIG / "settings.json"
SPLIT = CONFIG / "split.json"
AUTH = CONFIG / "auth.txt"
LOG = CONFIG / "connection.log"

DEFAULTS = {
    "kill_switch": True,
    "isolate_subnet": False,
    "warp_routing": True,
    "discord_presence": True,
    "discord_app_id": "",
    "launch_at_startup": False,
    "connect_on_launch": False,
    "last_profile": "",
    "split_enabled": False,
    "notifications": True,
    "prompts": {},
    "last_connected": {},
    "access_prompted": False,
    "wan_check": {},
    "latency": {},
    "retries": 3,
    "aliases": {},
    "ignored_checks": [],
    "offered_optimizations": [],
}

WG_KEYS = {
    "privatekey", "address", "dns", "mtu", "listenport", "fwmark", "table",
    "publickey", "presharedkey", "allowedips", "endpoint", "persistentkeepalive",
}


def log_event(message):
    try:
        ensure_dirs()
        if LOG.exists() and LOG.stat().st_size > 512_000:
            LOG.replace(LOG.with_suffix(".log.1"))
        with LOG.open("a") as handle:
            handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
        os.chmod(LOG, 0o600)
    except OSError:
        pass


def _write(path, text):
    """Atomically replace a private file."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        if os.name == "nt":
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            for attempt in range(10):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:
                    if attempt == 9:
                        raise
                    time.sleep(0.05)
            return
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def ensure_dirs():
    if not CONFIG.exists():
        for old in OLD_CONFIGS:
            if old.exists():
                shutil.move(str(old), str(CONFIG))
                break
    PROFILES.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG, 0o700)
    os.chmod(PROFILES, 0o700)
    if SETTINGS.exists():
        data = _read_json(SETTINGS)
        last = data.get("last_profile")
        if not isinstance(last, str):
            return
        updated = last.replace("/.config/umbren-vpn/", "/.config/negroblip/").replace("/.config/negrogate/", "/.config/negroblip/")
        if updated != last:
            data["last_profile"] = updated
            _write(SETTINGS, json.dumps(data, indent=2))


def load_settings():
    ensure_dirs()
    data = copy.deepcopy(DEFAULTS)
    if SETTINGS.exists():
        saved = _read_json(SETTINGS)
        if not saved and SETTINGS.stat().st_size > 2:
            try:
                shutil.copy2(SETTINGS, SETTINGS.with_suffix(".json.bad"))
            except OSError:
                pass
        for key, value in saved.items():
            default = DEFAULTS.get(key)
            if key in DEFAULTS and not isinstance(value, type(default)):
                continue
            data[key] = value
    for key in ("prompts", "latency"):
        data[key] = {k: v for k, v in data[key].items() if isinstance(v, dict)}
    data["aliases"] = {k: v for k, v in data["aliases"].items() if isinstance(v, str)}
    data["last_connected"] = {k: v for k, v in data["last_connected"].items() if isinstance(v, (int, float))}
    data["retries"] = max(0, min(10, data["retries"]))
    data.pop("theme", None)
    return data


def save_settings(data):
    try:
        ensure_dirs()
        _write(SETTINGS, json.dumps(data, indent=2))
    except OSError as exc:
        log_event(f"could not save settings: {exc}")


def asks_prompt(settings, path, kind):
    if not path:
        return True
    entry = (settings.get("prompts") or {}).get(str(path)) or {}
    return bool(entry.get(kind, True))


def set_prompt(settings, path, kind, ask):
    if not path:
        return
    prompts = settings.setdefault("prompts", {})
    entry = prompts.setdefault(str(path), {})
    entry[kind] = bool(ask)


def wan_check_enabled(settings, path):
    return bool((settings.get("wan_check") or {}).get(str(path), True))


def set_wan_check(settings, path, enabled):
    if path:
        settings.setdefault("wan_check", {})[str(path)] = bool(enabled)


def record_latency(settings, path, session, latency):
    """Fold new samples from the current session into the stored per-config totals."""
    if not path or not latency:
        return False
    if not isinstance(latency, dict):
        return False
    entry = settings.setdefault("latency", {}).setdefault(str(path), {})
    seen = entry.get("session") if isinstance(entry.get("session"), dict) else {}
    if seen.get("id") != session:
        seen = {"id": session}
    changed = False
    for name in ("gateway", "wan"):
        total = float(latency.get(f"{name}_sum") or 0)
        count = int(latency.get(f"{name}_count") or 0)
        prev_total = float(seen.get(f"{name}_sum") or 0)
        prev_count = int(seen.get(f"{name}_count") or 0)
        if count > prev_count:
            entry[f"{name}_sum"] = round(float(entry.get(f"{name}_sum") or 0) + (total - prev_total), 3)
            entry[f"{name}_count"] = int(entry.get(f"{name}_count") or 0) + (count - prev_count)
            seen[f"{name}_sum"] = total
            seen[f"{name}_count"] = count
            changed = True
    if changed:
        entry["session"] = seen
        entry["updated"] = int(latency.get("sampled_at") or 0)
    return changed


def average_latency(settings, path, name):
    entry = (settings.get("latency") or {}).get(str(path)) or {}
    count = int(entry.get(f"{name}_count") or 0)
    if not count:
        return None
    return float(entry.get(f"{name}_sum") or 0) / count


def load_split():
    ensure_dirs()
    data = _read_json(SPLIT)
    bypass = data.get("bypass")
    data["enabled"] = bool(data.get("enabled"))
    data["bypass"] = [b for b in bypass if isinstance(b, str)] if isinstance(bypass, list) else []
    return data


def save_split(data):
    ensure_dirs()
    _write(SPLIT, json.dumps(data, indent=2))


def profile_kind(text, name):
    if name.lower().endswith(".ovpn") or re.search(r"(?m)^\s*remote\s+", text):
        return "OpenVPN"
    if "[Interface]" in text and "PrivateKey" in text:
        return "WireGuard"
    return None


def list_profiles(settings=None):
    ensure_dirs()
    aliases = (settings or {}).get("aliases") or {}
    items = []
    for path in sorted(PROFILES.iterdir()):
        if not path.is_file():
            continue
        if path.name.startswith(".") or path.suffix.lower() not in (".conf", ".ovpn"):
            continue
        try:
            if path.stat().st_size > 1_000_000:
                continue
            text = path.read_text(errors="replace")
        except OSError:
            continue
        kind = profile_kind(text, path.name)
        if not kind:
            continue
        alias = aliases.get(str(path)) or ""
        items.append({"name": alias or path.stem, "alias": alias, "path": str(path), "kind": kind, "file": path.name})
    items.sort(key=lambda item: item["name"].lower())
    return items


def set_alias(settings, path, alias):
    alias = " ".join((alias or "").split())[:60]
    aliases = settings["aliases"] = dict(settings.get("aliases") or {})
    if not alias or alias == Path(path).stem:
        aliases.pop(str(path), None)
    else:
        aliases[str(path)] = alias
    return alias or Path(path).stem


def read_profile(path):
    return Path(path).read_text(errors="replace")


def validate_profile(path, text):
    """Return an error message for an edited profile, or an empty string."""
    path = Path(path)
    if not text.strip():
        return "The config is empty."
    if "\x00" in text:
        return "The config contains invalid characters."
    if len(text.encode()) > 1_000_000:
        return "The config is too large."
    expected = "OpenVPN" if path.suffix.lower() == ".ovpn" else "WireGuard"
    if profile_kind(text, path.name) != expected:
        if expected == "WireGuard":
            return "A WireGuard config needs an [Interface] section and a PrivateKey."
        return "This config is not a valid OpenVPN profile."
    if expected == "OpenVPN":
        if not re.search(r"(?m)^\s*(--)?remote\s+\S+", text):
            return "An OpenVPN config needs a remote server line."
        return ""
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line or line.lower() in ("[interface]", "[peer]"):
            continue
        if "=" not in line:
            return f"Line {number} is not a valid WireGuard option."
        key, value = (part.strip() for part in line.split("=", 1))
        if key.lower() not in WG_KEYS:
            return f"Line {number}: WireGuard option {key} is not supported."
        if key.lower() not in ("fwmark", "table") and not re.fullmatch(r"[A-Za-z0-9+/=.:_,\[\] \t-]*", value):
            return f"Line {number}: {key} has an invalid value."
    return ""


def write_profile(path, text):
    path = Path(path)
    error = validate_profile(path, text)
    if error:
        raise ValueError(error)
    if not text.endswith("\n"):
        text += "\n"
    _write(path, text)


def delete_profile(settings, path):
    """Remove a profile, its bundled key files and everything saved about it."""
    path = Path(path)
    if path.parent.resolve() != PROFILES.resolve() or path.suffix.lower() not in (".conf", ".ovpn"):
        raise ValueError("That file is not one of your saved configs.")
    path.unlink(missing_ok=True)
    keys = PROFILES / ".keys" / path.stem
    if path.suffix.lower() == ".ovpn" and keys.is_dir():
        shutil.rmtree(keys, ignore_errors=True)
    key = str(path)
    for name in ("aliases", "prompts", "last_connected", "wan_check", "latency"):
        if isinstance(settings.get(name), dict):
            settings[name].pop(key, None)
    if settings.get("last_profile") == key:
        settings["last_profile"] = ""
    save_settings(settings)


def import_profile(source):
    ensure_dirs()
    src = Path(source)
    if not src.is_file():
        raise ValueError("Choose a profile file.")
    if src.stat().st_size > 1_000_000:
        raise ValueError("That profile is too large.")
    text = src.read_text(errors="replace")
    if "\x00" in text:
        raise ValueError("That file is not a text profile.")
    kind = profile_kind(text, src.name)
    if not kind:
        raise ValueError("Choose an OpenVPN .ovpn file or a WireGuard .conf file.")
    suffix = ".ovpn" if kind == "OpenVPN" else ".conf"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", src.stem).strip("-") or "profile"
    dest = PROFILES / f"{stem}{suffix}"
    index = 2
    while dest.exists():
        dest = PROFILES / f"{stem}-{index}{suffix}"
        index += 1
    if kind == "OpenVPN":
        text = _bundle_sidecars(src, text, dest.stem)
    _write(dest, text)
    return dest


SIDECARS = {"ca", "cert", "key", "tls-auth", "tls-crypt", "tls-crypt-v2", "pkcs12", "crl-verify", "dh",
            "secret", "extra-certs", "http-proxy-user-pass", "auth-user-pass"}


def _bundle_sidecars(src, text, stem):
    """Copy certificate and key files an OpenVPN profile references next to it."""
    out = []
    block = ""
    for line in text.splitlines():
        stripped = line.strip()
        if block:
            if stripped == f"</{block}>":
                block = ""
            out.append(line)
            continue
        tag = re.fullmatch(r"<([A-Za-z0-9_-]+)>", stripped)
        if tag and tag.group(1) != "connection":
            block = tag.group(1)
            out.append(line)
            continue
        try:
            tokens = shlex.split(stripped, comments=True)
        except ValueError:
            tokens = []
        name = tokens[0].lstrip("-") if tokens else ""
        if name in SIDECARS and len(tokens) > 1 and tokens[1] not in ("[inline]", "none"):
            ref = Path(tokens[1])
            if not ref.is_absolute():
                source = src.parent / ref
                if not source.is_file():
                    raise ValueError(f"This profile needs {tokens[1]}, which is missing from the same folder.")
                if source.stat().st_size > 1_000_000:
                    raise ValueError(f"{tokens[1]} is too large.")
                folder = PROFILES / ".keys" / stem
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                target = folder / f"{name}-{len(out)}{source.suffix}"
                shutil.copyfile(source, target)
                os.chmod(target, 0o600)
                line = " ".join([name, shlex.quote(target.relative_to(PROFILES).as_posix()), *map(shlex.quote, tokens[2:])])
        out.append(line)
    return "\n".join(out) + "\n"


def needs_auth(path):
    text = Path(path).read_text(errors="replace")
    return bool(re.search(r"(?m)^\s*(?:--)?auth-user-pass\s*(?:[#;].*)?$", text))


def write_auth(username, password):
    ensure_dirs()
    _write(AUTH, f"{username}\n{password}\n")
    return AUTH


def clear_auth():
    try:
        AUTH.unlink(missing_ok=True)
    except OSError:
        pass
