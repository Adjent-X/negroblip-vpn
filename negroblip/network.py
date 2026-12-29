"""Detect whether the computer's own internet connection is usable."""

import os
import socket
import subprocess
import threading
from pathlib import Path

TARGETS4 = (("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443))
TARGETS6 = (("2606:4700:4700::1111", 443), ("2001:4860:4860::8888", 443))
OWN = ("ngate", "nwarp")


def _output(args, timeout=2):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def _link_up(dev):
    base = Path("/sys/class/net") / dev
    if not base.exists():
        return False
    state = _read(base / "operstate")
    if state in ("down", "lowerlayerdown", "notpresent"):
        return False
    return _read(base / "carrier") != "0"


def uplink():
    """Return (device, family) for the default route outside our own tunnels."""
    for family, flag in ((4, "-4"), (6, "-6")):
        for line in _output(["ip", flag, "route", "show", "default", "table", "main"]).splitlines():
            parts = line.split()
            if "dev" not in parts or parts[0] == "unreachable":
                continue
            dev = parts[parts.index("dev") + 1]
            if dev.startswith(OWN) or "linkdown" in parts:
                continue
            if _link_up(dev):
                return dev, family
    return "", 0


def link_signature():
    try:
        return tuple(sorted(link.name for link in Path("/sys/class/net").iterdir()
                            if link.name != "lo" and not link.name.startswith(OWN) and _read(link / "operstate") == "up"))
    except OSError:
        return ()


def _wireless_present():
    try:
        return any((link / "wireless").exists() for link in Path("/sys/class/net").iterdir())
    except OSError:
        return False


def _radio_off():
    for radio in Path("/sys/class/rfkill").glob("rfkill*"):
        if _read(radio / "type") == "wlan" and (_read(radio / "soft") == "1" or _read(radio / "hard") == "1"):
            return True
    return False


def _tcp(address, port, hit):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.settimeout(2.5)
            sock.connect((address, port))
            hit.set()
    except OSError:
        pass


def _icmp(address, hit):
    try:
        result = subprocess.run(["ping", "-n", "-c", "1", "-W", "2", address], capture_output=True, timeout=3)
        if result.returncode == 0:
            hit.set()
    except (OSError, subprocess.SubprocessError):
        pass


def reachable(family=4, extra=()):
    hit = threading.Event()
    targets = list(TARGETS4 if family == 4 else TARGETS6)
    jobs = [threading.Thread(target=_tcp, args=(a, p, hit), daemon=True) for a, p in targets]
    jobs += [threading.Thread(target=_icmp, args=(a, hit), daemon=True) for a in (targets[0][0], *extra)]
    for job in jobs:
        job.start()
    for _ in range(30):
        if hit.wait(0.1):
            return True
        if not any(job.is_alive() for job in jobs):
            break
    return hit.is_set()


def _families(iface):
    families = []
    for family, flag in ((4, "-4"), (6, "-6")):
        if _output(["ip", flag, "-o", "addr", "show", "dev", iface, "scope", "global"]):
            families.append(family)
    return families


def _tunnel_tcp(iface, address, port, hit):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, iface.encode() + b"\0")
            except OSError:
                route = _output(["ip", "-o", "route", "get", address]).split()
                if "dev" not in route or route[route.index("dev") + 1] != iface or "src" not in route:
                    return
                sock.bind((route[route.index("src") + 1], 0))
            sock.connect((address, port))
            hit.set()
    except OSError:
        pass


def _tunnel_icmp(iface, address, hit):
    try:
        result = subprocess.run(["ping", "-n", "-c", "1", "-W", "3", "-I", iface, address],
                                capture_output=True, timeout=4)
        if result.returncode == 0:
            hit.set()
    except (OSError, subprocess.SubprocessError):
        pass


def _warp_up():
    if os.name == "nt":
        from .win import net

        return net.exists("nwarp0")
    return Path("/sys/class/net/nwarp0").exists()


def tunnel_reaches_internet(iface):
    """Return whether the internet answers through iface, or None if it can't be tested."""
    families = _families(iface)
    if not families:
        return None
    # Port 443 is rerouted through WARP when that is on, so test the base tunnel on other ports.
    ports = (53, 853) if _warp_up() else (443, 53)
    hosts = []
    if 4 in families:
        hosts += [address for address, _ in TARGETS4]
    if 6 in families:
        hosts += [address for address, _ in TARGETS6]
    hit = threading.Event()
    jobs = [threading.Thread(target=_tunnel_tcp, args=(iface, host, port, hit), daemon=True)
            for host in hosts for port in ports]
    jobs.append(threading.Thread(target=_tunnel_icmp, args=(iface, hosts[0], hit), daemon=True))
    for job in jobs:
        job.start()
    for _ in range(40):
        if hit.wait(0.1):
            return True
        if not any(job.is_alive() for job in jobs):
            break
    return hit.is_set()


def _portal():
    return _output(["nmcli", "networking", "connectivity"]) == "portal"


def check(vpn_active=False, server=""):
    """Return (state, title, detail). state is online, nolink, offline or portal."""
    dev, family = uplink()
    if not dev:
        if _radio_off():
            return "nolink", "Wi-Fi is turned off", "Turn on Wi-Fi or plug in a cable to use the VPN."
        if _wireless_present():
            return "nolink", "Wi-Fi is disconnected", "Connect to Wi-Fi or plug in a cable to use the VPN."
        return "nolink", "No network connection", "Connect to a network to use the VPN."
    if vpn_active:
        return "online", "", ""
    if _portal():
        return "portal", "Sign in to this network", "This network needs a browser sign-in before the VPN can connect."
    extra = ()
    if server:
        try:
            socket.inet_pton(socket.AF_INET6 if ":" in server else socket.AF_INET, server)
            extra = (server,)
        except OSError:
            pass
    if reachable(family, extra):
        return "online", "", ""
    return "offline", "Your internet isn't working", "You're on a network, but your ISP isn't reaching the internet."


if os.name == "nt":
    from .win import network as _win

    for _name in ("uplink", "link_signature", "_wireless_present", "_radio_off", "_icmp", "_families",
                  "_tunnel_tcp", "_tunnel_icmp", "_portal"):
        globals()[_name] = getattr(_win, _name)
