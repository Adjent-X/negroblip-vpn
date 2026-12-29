"""System fixes applied by the NegroBlip service."""

import json
import winreg

from negroblip.win import net, paths


def _msi(name):
    msi = paths.install_dir() / "deps" / name
    if not msi.is_file():
        raise RuntimeError(f"The {name} installer is missing. Reinstall NegroBlip VPN.")
    result = net.run([paths.system32("msiexec.exe"), "/i", msi, "/qn", "/norestart", "DO_NOT_LAUNCH=1"], timeout=300)
    if result.returncode not in (0, 3010, 1638):
        raise RuntimeError(f"Installing {name} failed (code {result.returncode}).")


def ensure_drivers():
    if not (paths.wireguard_dir() / "wireguard.exe").is_file():
        _msi("wireguard.msi")
    if not (paths.openvpn_dir() / "bin" / "openvpn.exe").is_file():
        _msi("openvpn.msi")


def _ipv6():
    key = r"SYSTEM\CurrentControlSet\Services\Tcpip6\Parameters"
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_ALL_ACCESS) as k:
        try:
            value = winreg.QueryValueEx(k, "DisabledComponents")[0]
        except OSError:
            value = 0
        if value & 0xFF == 0xFF or value & 0x10:
            winreg.SetValueEx(k, "DisabledComponents", 0, winreg.REG_DWORD, 0)
    marker = paths.state_dir() / "private" / "no-wan-ipv6.json"
    try:
        saved = json.loads(marker.read_text()).get("adapters", [])
    except (OSError, ValueError):
        saved = []
    listed = net.powershell("Get-NetAdapter -Physical | Get-NetAdapterBinding -ComponentID ms_tcpip6 | "
                            "Where-Object Enabled | ForEach-Object Name").stdout.splitlines()
    saved = sorted(set(saved) | {n.strip() for n in listed if n.strip()})
    marker.write_text(json.dumps({"adapters": saved}))
    net.powershell("Get-NetAdapter -Physical | Disable-NetAdapterBinding -ComponentID ms_tcpip6")


def restore():
    net.netsh("advfirewall", "firewall", "delete", "rule", "name=NegroBlip VPN relay")
    marker = paths.state_dir() / "private" / "no-wan-ipv6.json"
    try:
        saved = json.loads(marker.read_text()).get("adapters", [])
    except (OSError, ValueError):
        return
    for name in saved:
        quoted = name.replace("'", "''")
        net.powershell(f"Enable-NetAdapterBinding -Name '{quoted}' -ComponentID ms_tcpip6")
    marker.unlink(missing_ok=True)


def _clock():
    net.run([paths.system32("sc.exe"), "config", "w32time", "start=", "auto"])
    net.run([paths.system32("net.exe"), "start", "w32time"])
    net.run([paths.system32("w32tm.exe"), "/resync", "/force"])


FIXES = {
    "pkg:wireguard": lambda: _msi("wireguard.msi"),
    "pkg:openvpn": lambda: _msi("openvpn.msi"),
    "svc:BFE": lambda: net.run([paths.system32("net.exe"), "start", "BFE"]),
    "svc:NegroBlipVPN": lambda: None,
    "sysctl:ipv6": _ipv6,
    "sysctl:clock": _clock,
    "sysctl:buffers": lambda: net.netsh("int", "tcp", "set", "global", "autotuninglevel=normal"),
}


def apply(keys):
    errors = []
    for key in keys:
        fn = FIXES.get(key)
        if not fn:
            errors.append(f"Unknown fix {key}")
            continue
        try:
            fn()
        except Exception as exc:
            errors.append(str(exc))
    if errors:
        raise RuntimeError("; ".join(errors))
    return ""
