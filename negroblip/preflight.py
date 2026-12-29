"""Startup checks for dependencies, system setup, and network tuning."""

import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

from . import backend, network, store

FIXER = Path(__file__).resolve().parent.parent / "helper" / "negroblip-fix"

SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/sbin:/usr/local/bin"


def _tool(name, fallback):
    return shutil.which(name, path=SYSTEM_PATH) or fallback


PACKAGES = (
    ("/usr/sbin/ip", "iproute2", "Network routing tools", "error"),
    ("/usr/sbin/nft", "nftables", "Firewall for the kill switch", "error"),
    ("/usr/bin/wg-quick", "wireguard-tools", "WireGuard support", "error"),
    ("/usr/sbin/openvpn", "openvpn", "OpenVPN support", "warning"),
    ("/usr/bin/ping", "iputils-ping", "Latency checks", "warning"),
    ("/usr/bin/notify-send", "libnotify-bin", "Desktop notifications", "tip"),
)


def _read(path, default=""):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return default


def _sysctl(key):
    return _read(Path("/proc/sys", *key.split(".")))


def _output(args, timeout=3):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _module_loaded(name):
    return Path("/sys/module", name).exists()


def _module_available(name):
    if _module_loaded(name):
        return True
    release = os.uname().release
    base = Path("/lib/modules", release)
    for listing in ("modules.dep", "modules.builtin"):
        if re.search(rf"/{re.escape(name)}\.ko", _read(base / listing)):
            return True
    return False


def _issue(key, level, title, detail, fix=""):
    return {"key": key, "level": level, "title": title, "detail": detail, "fix": fix}


def _profiles():
    result = []
    for item in store.list_profiles():
        try:
            result.append((item, store.read_profile(item["path"])))
        except OSError:
            continue
    return result


def _uses_ipv6(item, text):
    if item["kind"] == "WireGuard":
        for line in text.splitlines():
            line = line.split("#", 1)[0]
            if "=" not in line:
                continue
            key, value = (part.strip() for part in line.split("=", 1))
            if key.lower() in ("address", "allowedips"):
                for part in value.split(","):
                    try:
                        if ipaddress.ip_network(part.strip(), strict=False).version == 6:
                            return True
                    except ValueError:
                        continue
        return False
    return bool(re.search(r"(?m)^\s*(ifconfig-ipv6|route-ipv6)\s", text))


def check_packages(ctx):
    found = []
    kinds = {item["kind"] for item, _ in ctx["profiles"]}
    for path, package, purpose, level in PACKAGES:
        if Path(_tool(Path(path).name, path)).exists():
            continue
        if package == "openvpn" and "OpenVPN" in kinds:
            level = "error"
        if package == "wireguard-tools" and kinds and "WireGuard" not in kinds:
            level = "warning"
        found.append(_issue(f"pkg:{package}", level, f"{package} is missing", f"{purpose} needs the {package} package.", f"pkg:{package}"))
    if not shutil.which("pkexec"):
        found.append(_issue("pkexec", "error", "pkexec is missing", "Install the pkexec package so NegroBlip can manage VPN connections."))
    elif shutil.which("systemctl") and Path("/run/systemd/system").exists() and _output(["systemctl", "is-active", "polkit"]) != "active":
        found.append(_issue("polkit", "error", "polkit is not running", "Start the polkit service so NegroBlip can manage VPN connections."))
    return found


def check_kernel(ctx):
    found = []
    for name, purpose in (("wireguard", "WireGuard"), ("tun", "OpenVPN"), ("nf_tables", "the kill switch")):
        if not _module_available(name):
            found.append(_issue(f"mod:{name}", "error", f"Kernel module {name} is unavailable",
                                f"This kernel does not provide the {name} module needed for {purpose}."))
    if _module_available("tun") and not Path("/dev/net/tun").exists():
        found.append(_issue("tun", "warning", "The TUN device is not loaded", "OpenVPN needs /dev/net/tun.", "mod:tun"))
    if not Path("/sys/fs/cgroup/cgroup.controllers").exists():
        found.append(_issue("cgroup", "warning", "cgroup v2 is not available", "Split tunneling needs cgroup v2."))
    return found


def check_helper(ctx):
    if not Path(backend.helper_path()).is_file():
        level = "tip" if ctx["settings"].get("access_prompted") else "warning"
        return [_issue("helper", level, "VPN helper is not installed",
                       "Allow VPN access so NegroBlip can start and stop connections.", "helper")]
    if backend.helper_outdated():
        return [_issue("helper-update", "warning", "VPN helper is out of date",
                       "Update the helper to get the latest connection features.", "helper")]
    return []


def check_ipv6(ctx):
    cmdline = _read("/proc/cmdline")
    if "ipv6.disable=1" in cmdline or not Path("/proc/sys/net/ipv6").exists():
        return [_issue("ipv6-kernel", "warning", "IPv6 is disabled in the kernel",
                       "WireGuard configs that use IPv6 will fail until ipv6.disable=1 is removed from the boot options.")]
    if _sysctl("net.ipv6.conf.all.disable_ipv6") == "1" or _sysctl("net.ipv6.conf.default.disable_ipv6") == "1":
        users = [item["name"] for item, text in ctx["profiles"] if _uses_ipv6(item, text)]
        note = "IPv6 will be on for VPN tunnels and off on your WAN interface, so your ISP's IPv6 address stays hidden."
        if users:
            return [_issue("ipv6", "error", "IPv6 is disabled",
                           f"{', '.join(users)} uses IPv6 and will fail to connect until IPv6 is enabled. {note}", "sysctl:ipv6")]
        return [_issue("ipv6", "warning", "IPv6 is disabled",
                       f"WireGuard configs with IPv6 addresses need IPv6. {note}", "sysctl:ipv6")]
    exposed = []
    try:
        for link in sorted(Path("/sys/class/net").iterdir()):
            if (link / "device").exists() and _read(Path("/proc/sys/net/ipv6/conf", link.name, "disable_ipv6")) == "0":
                exposed.append(link.name)
    except OSError:
        pass
    if exposed and not Path("/etc/negroblip/no-wan-ipv6.json").exists():
        return [_issue("wan-ipv6", "tip", "Keep IPv6 only for VPN tunnels",
                       f"Turns IPv6 off on {', '.join(exposed)} so your ISP's IPv6 address can't show up next to the tunnel.",
                       "sysctl:ipv6")]
    if exposed:
        return [_issue("ipv6-wan", "warning", "IPv6 is back on your WAN interface",
                       f"IPv6 was turned back on for {', '.join(exposed)}. Apply the IPv6 fix again to keep it off.",
                       "sysctl:ipv6")]
    return []


def check_network(ctx):
    found = []
    active = backend.read_status().get("state") in ("connected", "connecting", "blocked")
    state, title, detail = network.check(active)
    if state != "online":
        ctx["offline"] = True
        found.append(_issue("offline", "error", title, detail))
        return found
    resolved = []

    def lookup():
        try:
            socket.getaddrinfo("one.one.one.one", 443)
            resolved.append(True)
        except OSError:
            pass

    worker = threading.Thread(target=lookup, daemon=True)
    worker.start()
    worker.join(3)
    if not resolved:
        found.append(_issue("dns", "warning", "DNS lookups are failing", "Hostnames cannot be resolved right now. Check your network or DNS settings."))
    resolv = Path("/etc/resolv.conf")
    if resolv.exists():
        attrs = _output(["lsattr", "-d", str(resolv.resolve())]).split()
        if attrs and "i" in attrs[0]:
            found.append(_issue("resolv-immutable", "warning", "/etc/resolv.conf is locked",
                                "The immutable flag stops NegroBlip from setting the VPN's DNS servers."))
    return found


def check_conflicts(ctx):
    found = []
    for link in sorted(Path("/sys/class/net").iterdir()):
        name = link.name
        if name.startswith(("ngate", "nwarp")):
            continue
        devtype = _read(link / "uevent")
        if "DEVTYPE=wireguard" in devtype or (link / "tun_flags").exists():
            if name.startswith(("virbr", "vnet", "docker")) or _read(link / "tun_flags") and int(_read(link / "tun_flags"), 16) & 0x2:
                continue
            found.append(_issue(f"conflict:{name}", "warning", f"Another tunnel is active ({name})",
                                "Running two VPNs at once can break routing."))
    return found


def check_system(ctx):
    found = []
    if _output(["timedatectl", "show", "-p", "NTPSynchronized", "--value"]) == "no":
        found.append(_issue("clock", "warning", "System clock is not synced",
                            "A wrong clock can break WireGuard handshakes and OpenVPN certificate checks."))
    free = shutil.disk_usage(store.CONFIG).free
    if free < 50 * 1024 * 1024:
        found.append(_issue("disk", "warning", "Disk space is low", "Free up some space so NegroBlip can save settings and history."))
    for item, text in ctx["profiles"]:
        error = store.validate_profile(item["path"], text)
        if error:
            found.append(_issue(f"profile:{item['file']}", "warning", f"Config {item['name']} has a problem", error))
    return found


def check_tuning(ctx):
    found = []
    if "1" in (_sysctl("net.ipv4.conf.all.rp_filter"), _sysctl("net.ipv4.conf.default.rp_filter")):
        found.append(_issue("rp_filter", "warning", "Strict reverse path filtering is on",
                            "Loose mode (rp_filter = 2) avoids dropped packets on VPN tunnels.", "sysctl:rp_filter"))
    try:
        rmem = int(_sysctl("net.core.rmem_max") or 0)
        wmem = int(_sysctl("net.core.wmem_max") or 0)
    except ValueError:
        rmem = wmem = 0
    if 0 < min(rmem, wmem) < 2_500_000:
        found.append(_issue("buffers", "tip", "Increase network buffer limits",
                            "Raises the maximum socket buffer size to 7.5 MB for better VPN throughput.", "sysctl:buffers"))
    if _sysctl("net.ipv4.tcp_congestion_control") not in ("", "bbr") and _module_available("tcp_bbr"):
        found.append(_issue("bbr", "tip", "Use BBR congestion control",
                            "BBR often improves speed and latency over VPN connections.", "sysctl:bbr"))
    return found


MTU_CACHE = store.CONFIG / "mtu-cache.json"
MTU_TTL = 6 * 3600
MTU_TARGETS = ("1.1.1.1", "8.8.8.8", "9.9.9.9")


def _ping_fits(target, size, tries=2):
    for _ in range(tries):
        try:
            result = subprocess.run(
                ["ping", "-n", "-q", "-c", "1", "-W", "1", "-M", "do", "-s", str(size - 28), target],
                capture_output=True, text=True, timeout=3,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        if result.returncode == 0:
            return True
        if "too long" in (result.stderr + result.stdout).lower() or "frag needed" in result.stdout.lower():
            return False
    return False


def probe_mtu(force=False):
    """Measure the largest unfragmented IPv4 packet that reaches the internet."""
    route = _output(["ip", "-o", "-4", "route", "get", MTU_TARGETS[0]]).split()
    if "dev" not in route:
        return None
    iface = route[route.index("dev") + 1]
    gateway = route[route.index("via") + 1] if "via" in route else ""
    if iface.startswith("ngate"):
        cached = _load_mtu_cache()
        return cached if cached else None
    try:
        link = int(_read(f"/sys/class/net/{iface}/mtu", "1500"))
    except ValueError:
        link = 1500
    network = f"{iface}|{gateway}|{link}"
    cached = _load_mtu_cache()
    if not force and cached.get("network") == network and time.time() - cached.get("at", 0) < MTU_TTL:
        return cached
    target = next((t for t in MTU_TARGETS if _ping_fits(t, 576)), None)
    if target is None:
        return None
    high = min(link, 1500)
    if _ping_fits(target, high):
        best = high
    else:
        low = 576
        while high - low > 1:
            mid = (low + high) // 2
            if _ping_fits(target, mid):
                low = mid
            else:
                high = mid
        best = low
    result = {"network": network, "iface": iface, "link": link, "mtu": best, "target": target, "at": int(time.time())}
    try:
        store.ensure_dirs()
        MTU_CACHE.write_text(json.dumps(result))
        os.chmod(MTU_CACHE, 0o600)
    except OSError:
        pass
    return result


def _load_mtu_cache():
    try:
        data = json.loads(MTU_CACHE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def tunnel_mtu(kind, wan):
    overhead = 80 if kind == "WireGuard" else 100
    return max(1280, wan - overhead)


def current_mtu(kind, text):
    if kind == "WireGuard":
        match = re.search(r"(?im)^\s*mtu\s*=\s*(\d+)", text)
    else:
        match = re.search(r"(?m)^\s*(?:--)?tun-mtu\s+(\d+)", text)
    return int(match.group(1)) if match else None


def with_mtu(kind, text, mtu):
    if kind == "WireGuard":
        if re.search(r"(?im)^\s*mtu\s*=", text):
            return re.sub(r"(?im)^(\s*)mtu\s*=.*$", rf"\g<1>MTU = {mtu}", text, count=1)
        return re.sub(r"(?im)^(\s*\[interface\][^\n]*\n)", rf"\g<1>MTU = {mtu}\n", text, count=1)
    if re.search(r"(?m)^\s*(?:--)?tun-mtu\s+\d+", text):
        text = re.sub(r"(?m)^(\s*(?:--)?tun-mtu\s+)\d+", rf"\g<1>{mtu}", text, count=1)
    else:
        text = f"tun-mtu {mtu}\n{text}"
    mss = mtu
    if re.search(r"(?m)^\s*(?:--)?mssfix\b", text):
        text = re.sub(r"(?m)^(\s*(?:--)?mssfix)\b.*$", rf"\g<1> {mss}", text, count=1)
    else:
        text = f"mssfix {mss}\n{text}"
    return text


def apply_mtu(path, mtu):
    text = store.read_profile(path)
    kind = store.profile_kind(text, Path(path).name)
    store.write_profile(path, with_mtu(kind, text, int(mtu)))


def check_mtu(ctx):
    if ctx.get("offline"):
        return []
    result = probe_mtu(ctx.get("force", False))
    ctx["mtu"] = result
    if not result:
        return [_issue("mtu-unknown", "tip", "Could not measure WAN MTU",
                       "No ping target answered, so no tunnel MTU is suggested.")]
    wan = result["mtu"]
    found = []
    for item, text in ctx["profiles"]:
        kind = item["kind"]
        suggested = tunnel_mtu(kind, wan)
        current = current_mtu(kind, text)
        if current == suggested:
            continue
        if current is None and kind == "WireGuard" and suggested == 1420:
            continue
        level = "warning" if (current or 0) > suggested or (current is None and wan < 1500) else "tip"
        now = f"currently {current}" if current else "not set"
        found.append(_issue(
            f"mtu:{item['file']}:{suggested}", level, f"Set {item['name']} MTU to {suggested}",
            f"Tested WAN MTU is {wan}. {kind} works best at {suggested} on this network ({now}).",
            f"mtu:{suggested}:{item['path']}",
        ))
    return found


CHECKS = (
    ("Checking dependencies", check_packages),
    ("Checking kernel modules", check_kernel),
    ("Checking VPN helper", check_helper),
    ("Checking IPv6 support", check_ipv6),
    ("Checking network and DNS", check_network),
    ("Looking for conflicting tunnels", check_conflicts),
    ("Checking system and configs", check_system),
    ("Looking for network optimizations", check_tuning),
    ("Testing WAN MTU", check_mtu),
)


class Preflight:
    def __init__(self, settings=None, force=False):
        self.settings = settings or {}
        self.force = force
        self.mtu = None
        self.issues = []
        self.step = 0
        self.label = CHECKS[0][0]
        self.done = threading.Event()

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
        return self

    def run(self):
        issues = []
        try:
            aliases = self.settings.get("aliases") or {}
            profiles = []
            for item, text in _profiles():
                item = dict(item, name=aliases.get(item["path"]) or item["name"])
                profiles.append((item, text))
            ctx = {"profiles": profiles, "settings": self.settings, "force": self.force}
            for index, (label, check) in enumerate(CHECKS):
                self.label = label
                self.step = index
                try:
                    issues.extend(check(ctx))
                except Exception as exc:
                    store.log_event(f"startup check {check.__name__} failed: {exc}")
            self.mtu = ctx.get("mtu")
        finally:
            order = {"error": 0, "warning": 1, "tip": 2}
            self.issues = sorted(issues, key=lambda issue: order[issue["level"]])
            self.step = len(CHECKS)
            self.label = "Checks complete"
            self.done.set()
        return self.issues

    @property
    def progress(self):
        return self.step / len(CHECKS)


def apply_fixes(actions):
    for action in actions:
        if action.startswith("mtu:"):
            _, mtu, path = action.split(":", 2)
            apply_mtu(path, int(mtu))
    actions = [a for a in actions if a and a != "helper" and not a.startswith("mtu:")]
    if actions:
        backend._run_privileged(["pkexec", str(FIXER), *actions], 600)


if os.name == "nt":
    from .win import preflight as _win

    for _name in ("check_packages", "check_kernel", "check_helper", "check_ipv6", "check_conflicts", "check_system",
                  "check_tuning", "probe_mtu", "apply_fixes"):
        globals()[_name] = getattr(_win, _name)
    CHECKS = (
        ("Checking dependencies", check_packages),
        ("Checking Windows services", check_kernel),
        ("Checking VPN service", check_helper),
        ("Checking IPv6 support", check_ipv6),
        ("Checking network and DNS", check_network),
        ("Looking for conflicting tunnels", check_conflicts),
        ("Checking system and configs", check_system),
        ("Looking for network optimizations", check_tuning),
        ("Testing WAN MTU", check_mtu),
    )
