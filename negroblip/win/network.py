"""Windows connectivity checks."""

import http.client
import socket

from . import net


def uplink():
    a, gw = net.uplink()
    if not a:
        return "", 0
    return a["name"], 6 if ":" in gw else 4


def link_signature():
    return tuple(sorted(a["name"] for a in net.adapters()
                        if a["up"] and a["type"] != 24 and not a["name"].startswith(net.OWN)))


def _wireless_present():
    return any(a["type"] == 71 for a in net.adapters())


def _radio_off():
    return False


def _icmp(address, hit):
    try:
        if net.ping(address, timeout=2)[0] == 0:
            hit.set()
    except (OSError, ValueError):
        pass


def _families(iface):
    a = net.adapter(iface)
    return [v for v in (4, 6) if net.source(a, v)]


def _tunnel_tcp(iface, address, port, hit):
    a = net.adapter(iface)
    version = 6 if ":" in address else 4
    src = net.source(a, version)
    if not src:
        return
    try:
        with socket.socket(socket.AF_INET6 if version == 6 else socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            net.bind_interface(sock, a)
            sock.bind((src, 0))
            sock.connect((address, port))
            hit.set()
    except OSError:
        pass


def _tunnel_icmp(iface, address, hit):
    src = net.source(net.adapter(iface), 6 if ":" in address else 4)
    if not src:
        return
    try:
        if net.ping(address, src, 3)[0] == 0:
            hit.set()
    except (OSError, ValueError):
        pass


def _portal():
    conn = http.client.HTTPConnection("www.msftconnecttest.com", 80, timeout=2)
    try:
        conn.request("GET", "/connecttest.txt")
        resp = conn.getresponse()
        body = resp.read(64)
        return resp.status in (301, 302, 303, 307) or (resp.status == 200 and body != b"Microsoft Connect Test")
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()
