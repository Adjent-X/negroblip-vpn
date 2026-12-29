"""Windows startup checks."""

import json
import os
import shutil
import time
import winreg
from pathlib import Path

from .. import backend, store
from . import backend as wbackend
from . import ipc, net, paths

VPN_HINTS = ("wireguard", "wintun", "tap-windows", "openvpn", "tailscale", "nordlynx", "proton", "mullvad",
             "zerotier", "fortinet", "anyconnect", "cloudflare warp")


def _issue(key, level, title, detail, fix=""):
    return {"key": key, "level": level, "title": title, "detail": detail, "fix": fix}


def _reg(path, name, default=None):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return default


def _service_running(name):
    out = net.run([paths.system32("sc.exe"), "query", name], timeout=5).stdout
    return "RUNNING" in out or ": 4 " in out


def check_packages(ctx):
    found = []
    if paths.portable() and not wbackend._service_up():
        return found
    kinds = {item["kind"] for item, _ in ctx["profiles"]}
    if not (paths.wireguard_dir() / "wireguard.exe").is_file():
        level = "warning" if kinds and "WireGuard" not in kinds else "error"
        found.append(_issue("pkg:wireguard", level, "WireGuard for Windows is missing",
                            "WireGuard support needs WireGuard for Windows.", "pkg:wireguard"))
    if not (paths.openvpn_dir() / "bin" / "openvpn.exe").is_file():
        level = "error" if "OpenVPN" in kinds else "warning"
        found.append(_issue("pkg:openvpn", level, "OpenVPN for Windows is missing",
                            "OpenVPN support needs OpenVPN for Windows.", "pkg:openvpn"))
    if not (paths.service_dir() / "WinDivert64.sys").is_file():
        found.append(_issue("windivert", "warning", "WinDivert is missing",
                            "Split tunneling and WARP routing need WinDivert. Reinstall NegroBlip VPN."))
    return found


def check_kernel(ctx):
    found = []
    if not _service_running("BFE"):
        found.append(_issue("bfe", "error", "Base Filtering Engine is stopped",
                            "The kill switch needs the Windows Base Filtering Engine service.", "svc:BFE"))
    if not _service_running("Dnscache"):
        found.append(_issue("dnscache", "warning", "DNS Client service is stopped",
                            "Windows needs the DNS Client service to apply VPN DNS servers."))
    return found


def check_helper(ctx):
    if not Path(backend.helper_path()).is_file():
        return [_issue("service-missing", "error", "VPN service is not installed",
                       "Reinstall NegroBlip VPN to restore the VPN service.")]
    try:
        ipc.call({"cmd": "version"}, 5)
    except OSError:
        if paths.portable():
            return []
        return [_issue("service", "error", "VPN service is not running",
                       "Start the NegroBlip VPN service so NegroBlip can manage connections.", "svc:NegroBlipVPN")]
    if not backend.has_access():
        level = "tip" if ctx["settings"].get("access_prompted") else "warning"
        return [_issue("helper", level, "VPN access is not allowed",
                       "Allow VPN access so NegroBlip can start and stop connections.", "helper")]
    return []


def check_ipv6(ctx):
    from ..preflight import _uses_ipv6

    disabled = _reg(r"SYSTEM\CurrentControlSet\Services\Tcpip6\Parameters", "DisabledComponents", 0) or 0
    note = "IPv6 will be on for VPN tunnels and off on your WAN interface, so your ISP's IPv6 address stays hidden."
    if disabled & 0xFF == 0xFF or disabled & 0x10:
        users = [item["name"] for item, text in ctx["profiles"] if _uses_ipv6(item, text)]
        if users:
            return [_issue("ipv6", "error", "IPv6 is disabled",
                           f"{', '.join(users)} uses IPv6 and may fail to connect until IPv6 is enabled. {note}",
                           "sysctl:ipv6")]
        return [_issue("ipv6", "warning", "IPv6 is disabled", f"WireGuard configs with IPv6 addresses need IPv6. {note}",
                       "sysctl:ipv6")]
    up, _ = net.uplink()
    if up and any(":" in a for a in up["addrs"]):
        return [_issue("wan-ipv6", "tip", "Keep IPv6 only for VPN tunnels",
                       f"Turns IPv6 off on {up['name']} so your ISP's IPv6 address can't show up next to the tunnel.",
                       "sysctl:ipv6")]
    return []


def check_conflicts(ctx):
    found = []
    for a in net.adapters():
        if not a["up"] or a["name"].startswith(net.OWN):
            continue
        desc = a["desc"].lower()
        if any(h in desc for h in VPN_HINTS) and (net.source(a, 4) or net.source(a, 6)):
            found.append(_issue(f"conflict:{a['name']}", "warning", f"Another tunnel is active ({a['name']})",
                                "Running two VPNs at once can break routing."))
    return found


def check_system(ctx):
    found = []
    out = net.run([paths.system32("w32tm.exe"), "/query", "/status"], timeout=5).stdout
    if "Local CMOS Clock" in out or "Free-running System Clock" in out:
        found.append(_issue("clock", "warning", "System clock is not synced",
                            "A wrong clock can break WireGuard handshakes and OpenVPN certificate checks.",
                            "sysctl:clock"))
    store.ensure_dirs()
    if shutil.disk_usage(store.CONFIG).free < 50 * 1024 * 1024:
        found.append(_issue("disk", "warning", "Disk space is low",
                            "Free up some space so NegroBlip can save settings and history."))
    for item, text in ctx["profiles"]:
        error = store.validate_profile(item["path"], text)
        if error:
            found.append(_issue(f"profile:{item['file']}", "warning", f"Config {item['name']} has a problem", error))
    return found


def check_tuning(ctx):
    found = []
    out = net.netsh("int", "tcp", "show", "global").stdout.lower()
    for line in out.splitlines():
        if "auto-tuning" in line and "normal" not in line:
            found.append(_issue("buffers", "tip", "Restore TCP receive window auto-tuning",
                                "Normal auto-tuning gives VPN connections better throughput.", "sysctl:buffers"))
    return found


def _ping_fits(target, size, tries=2):
    for _ in range(tries):
        status, _rtt = net.ping(target, timeout=1.0, size=size - 28, df=True)
        if status == 0:
            return True
        if status == 11009:
            return False
    return False


def probe_mtu(force=False):
    from .. import preflight as base

    route = net.best_route(base.MTU_TARGETS[0])
    if not route:
        return None
    a = next((x for x in net.adapters() if x["luid"] == route["luid"]), None)
    if not a:
        return None
    if a["name"].startswith("ngate"):
        return base._load_mtu_cache() or None
    iface, link = a["name"], a["mtu"] or 1500
    gateway = route["hop"] if route["hop"] != "0.0.0.0" else ""
    key = f"{iface}|{gateway}|{link}"
    cached = base._load_mtu_cache()
    if not force and cached.get("network") == key and time.time() - cached.get("at", 0) < base.MTU_TTL:
        return cached
    target = next((t for t in base.MTU_TARGETS if _ping_fits(t, 576)), None)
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
    result = {"network": key, "iface": iface, "link": link, "mtu": best, "target": target, "at": int(time.time())}
    try:
        store.ensure_dirs()
        base.MTU_CACHE.write_text(json.dumps(result), encoding="utf-8")
    except OSError:
        pass
    return result


def apply_fixes(actions):
    from .. import preflight as base

    for action in actions:
        if action.startswith("mtu:"):
            _, mtu, path = action.split(":", 2)
            base.apply_mtu(path, int(mtu))
    actions = [a for a in actions if a and a != "helper" and not a.startswith("mtu:")]
    if actions:
        store.ensure_dirs()
        if paths.portable() and not wbackend._service_up():
            wbackend.start_portable()
        wbackend.elevate({"cmd": "fix", "keys": actions}, 600)
