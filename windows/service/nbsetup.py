"""Install-time setup and verification for the Windows installer."""

import os
import shutil
import sys
import time
import traceback
from pathlib import Path

from negroblip.win import ipc, net, paths

LOG = paths.state_dir() / "install.log"
REQUIRED = ("NegroBlipVPN.exe", "_internal", "service/negroblip-service.exe", "service/WinDivert.dll",
            "service/WinDivert64.sys", "deps/wireguard.msi", "deps/openvpn.msi")


def log(message):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass


def sc(*args):
    r = net.run([paths.system32("sc.exe"), *args], timeout=60)
    log(f"sc {' '.join(args)} -> {r.returncode} {r.stdout.strip()[:200]}")
    return r


def service_state(name):
    r = net.run([paths.system32("sc.exe"), "query", name], timeout=15)
    if r.returncode == 1060:
        return "missing"
    for line in r.stdout.splitlines():
        if "STATE" in line or ": 4 " in line:
            parts = line.split()
            for p in parts:
                if p.isdigit():
                    return {"1": "stopped", "2": "starting", "3": "stopping", "4": "running"}.get(p, p)
    return "unknown"


def wait_state(name, want, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        if service_state(name) == want:
            return True
        time.sleep(0.5)
    return False


def ensure_system_service(name, label):
    state = service_state(name)
    if state == "running":
        return
    if state == "missing":
        raise RuntimeError(f"The {label} service is missing from this Windows installation.")
    sc("config", name, "start=", "auto")
    sc("start", name)
    if not wait_state(name, "running"):
        raise RuntimeError(f"The {label} service could not be started. NegroBlip VPN needs it.")


def install_msi(msi, check, label):
    if check().is_file():
        log(f"{label} already installed")
        return
    code = None
    for attempt in range(1, 4):
        msi_log = paths.state_dir() / f"{msi.stem}-install.log"
        r = net.run([paths.system32("msiexec.exe"), "/i", msi, "/qn", "/norestart", "DO_NOT_LAUNCH=1",
                     "/l*v", msi_log], timeout=300)
        code = r.returncode
        log(f"{label} install attempt {attempt} -> {code}")
        if code in (0, 3010, 1641) or check().is_file():
            break
        if code == 1618:
            time.sleep(10)
            continue
        if code in (1603, 1619, 1620, 1633):
            break
        time.sleep(3)
    if not check().is_file():
        reasons = {
            1603: "the installer hit a fatal error",
            1618: "another installation is in progress",
            1619: "the installer package could not be opened",
            1625: "system policy blocks this installation",
            1633: "this package does not support this processor",
            1638: "a conflicting version is already installed",
        }
        raise RuntimeError(f"{label} could not be installed: {reasons.get(code, f'error {code}')}.")


def install_service():
    name = paths.SERVICE_NAME
    exe = paths.service_dir() / paths.HELPER_EXE
    if service_state(name) != "missing":
        sc("stop", name)
        wait_state(name, "stopped", 20)
        sc("delete", name)
        if not wait_state(name, "missing", 20):
            raise RuntimeError("An older NegroBlip VPN service could not be removed. Restart Windows and try again.")
    import subprocess
    cmd = f'"{paths.system32("sc.exe")}" create {name} binPath= "\\"{exe}\\"" start= auto DisplayName= "NegroBlip VPN"'
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=net.NO_WINDOW)
    log(f"sc create -> {r.returncode} {r.stdout.strip()}")
    if r.returncode:
        raise RuntimeError(f"The NegroBlip VPN service could not be created (error {r.returncode}).")
    sc("description", name, "Manages VPN connections for NegroBlip VPN.")
    sc("failure", name, "reset=", "86400", "actions=", "restart/5000/restart/10000/restart/30000")
    for attempt in range(1, 4):
        sc("start", name)
        if wait_state(name, "running", 30):
            for _ in range(20):
                try:
                    if ipc.call({"cmd": "version"}, 5).get("code") == 0:
                        return
                except OSError:
                    pass
                time.sleep(0.5)
        log(f"service start attempt {attempt} failed")
        sc("stop", name)
        time.sleep(2)
    raise RuntimeError("The NegroBlip VPN service was installed but did not start.")


def verify_files(root):
    missing = [item for item in REQUIRED if not (root / item).exists()]
    if missing:
        raise RuntimeError("Some NegroBlip VPN files are missing: " + ", ".join(missing) +
                           ". Your antivirus may have removed them. Allow NegroBlip VPN and run the installer again.")


def run():
    root = paths.install_dir()
    result = root / "setup-result.txt"
    try:
        result.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        import service
        service.prepare_state()
        log(f"---- setup started on Windows {sys.getwindowsversion().major}.{sys.getwindowsversion().build} ----")
        verify_files(root)
        free = shutil.disk_usage(root).free
        if free < 100 * 1024 * 1024:
            raise RuntimeError("At least 100 MB of free disk space is needed.")
        ensure_system_service("BFE", "Base Filtering Engine")
        ensure_system_service("Dnscache", "DNS Client")
        ensure_system_service("nsi", "Network Store Interface")
        install_msi(root / "deps" / "wireguard.msi", lambda: paths.wireguard_dir() / "wireguard.exe",
                    "WireGuard for Windows")
        install_msi(root / "deps" / "openvpn.msi", lambda: paths.openvpn_dir() / "bin" / "openvpn.exe",
                    "OpenVPN for Windows")
        if not (paths.wireguard_dir() / "wg.exe").is_file():
            raise RuntimeError("WireGuard for Windows is incomplete. Reinstall it and try again.")
        if not (paths.openvpn_dir() / "bin" / "tapctl.exe").is_file():
            raise RuntimeError("OpenVPN for Windows is missing its adapter tools. Reinstall it and try again.")
        install_service()
        import divert
        d = divert.lib()
        h = d.WinDivertOpen(b"false", 0, 0, 0x1 | 0x4)
        if not h or h == ipc.INVALID:
            log("warning: WinDivert could not be loaded; split tunneling and WARP routing may be unavailable")
        else:
            d.WinDivertClose(h)
        log("setup complete")
        return 0
    except Exception as exc:
        log(traceback.format_exc())
        try:
            result.write_text(str(exc) or exc.__class__.__name__, encoding="utf-8")
        except OSError:
            pass
        return 1
