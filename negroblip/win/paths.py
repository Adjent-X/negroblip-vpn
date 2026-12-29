"""Install and data locations on Windows."""

import os
import sys
from pathlib import Path

SERVICE_NAME = "NegroBlipVPN"
PIPE_NAME = r"\\.\pipe\negroblip-vpn-helper"
HELPER_EXE = "negroblip-service.exe"
APP_EXE = "NegroBlipVPN.exe"


def bundle_dir():
    """Folder holding data/ and other bundled files."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def install_dir():
    if getattr(sys, "frozen", False):
        here = Path(sys.executable).resolve().parent
        return here.parent if here.name.lower() == "service" else here
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NegroBlip VPN"


def service_dir():
    return install_dir() / "service"


def program_files():
    return Path(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files")


def state_dir():
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "NegroBlip"


def portable():
    return (install_dir() / "portable").is_file()


def user_dir():
    if portable():
        return install_dir() / "userdata"
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "NegroBlip"


def wireguard_dir():
    return program_files() / "WireGuard"


def openvpn_dir():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\OpenVPN") as key:
            value = winreg.QueryValueEx(key, "")[0]
            if value and Path(value).is_dir():
                return Path(value)
    except OSError:
        pass
    return program_files() / "OpenVPN"


def system32(name):
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / name)
