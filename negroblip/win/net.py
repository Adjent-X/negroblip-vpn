"""Windows networking queries through the IP Helper API."""

import ctypes
import ipaddress
import socket
import struct
import subprocess
import time
from ctypes import wintypes as w

from . import paths

NO_WINDOW = 0x08000000
OWN = ("ngate", "nwarp")

iphlp = ctypes.WinDLL("iphlpapi", use_last_error=True)


class SOCKADDR(ctypes.Structure):
    _fields_ = [("family", ctypes.c_ushort), ("port", ctypes.c_ushort), ("data", ctypes.c_ubyte * 24)]


class SOCKET_ADDRESS(ctypes.Structure):
    _fields_ = [("lpSockaddr", ctypes.POINTER(SOCKADDR)), ("iSockaddrLength", ctypes.c_int)]


class ADDR(ctypes.Structure):
    pass


ADDR._fields_ = [
    ("Length", w.ULONG), ("Flags", w.DWORD), ("Next", ctypes.POINTER(ADDR)), ("Address", SOCKET_ADDRESS),
    ("PrefixOrigin", ctypes.c_int), ("SuffixOrigin", ctypes.c_int), ("DadState", ctypes.c_int),
    ("Valid", w.ULONG), ("Preferred", w.ULONG), ("Lease", w.ULONG), ("OnLinkPrefixLength", ctypes.c_ubyte),
]


class ADAPTER(ctypes.Structure):
    pass


ADAPTER._fields_ = [
    ("Length", w.ULONG), ("IfIndex", w.DWORD), ("Next", ctypes.POINTER(ADAPTER)), ("AdapterName", ctypes.c_char_p),
    ("Unicast", ctypes.POINTER(ADDR)), ("Anycast", ctypes.c_void_p), ("Multicast", ctypes.c_void_p),
    ("Dns", ctypes.POINTER(ADDR)), ("DnsSuffix", w.LPWSTR), ("Description", w.LPWSTR), ("FriendlyName", w.LPWSTR),
    ("PhysicalAddress", ctypes.c_ubyte * 8), ("PhysicalAddressLength", w.ULONG), ("Flags", w.ULONG),
    ("Mtu", w.ULONG), ("IfType", w.DWORD), ("OperStatus", ctypes.c_int), ("Ipv6IfIndex", w.DWORD),
    ("ZoneIndices", w.ULONG * 16), ("FirstPrefix", ctypes.c_void_p), ("TxSpeed", ctypes.c_uint64),
    ("RxSpeed", ctypes.c_uint64), ("Wins", ctypes.c_void_p), ("Gateway", ctypes.POINTER(ADDR)),
    ("Ipv4Metric", w.ULONG), ("Ipv6Metric", w.ULONG), ("Luid", ctypes.c_uint64),
]


class IF_ROW2(ctypes.Structure):
    _fields_ = [
        ("Luid", ctypes.c_uint64), ("Index", w.ULONG), ("Guid", w.DWORD * 4),
        ("Alias", ctypes.c_wchar * 257), ("Description", ctypes.c_wchar * 257),
        ("PhysLen", w.ULONG), ("Phys", ctypes.c_ubyte * 32), ("Perm", ctypes.c_ubyte * 32),
        ("Mtu", w.ULONG), ("Type", w.ULONG), ("TunnelType", ctypes.c_int), ("Media", ctypes.c_int), ("PhysMedia", ctypes.c_int), ("Access", ctypes.c_int),
        ("Direction", ctypes.c_int), ("Flags", ctypes.c_ubyte), ("OperStatus", ctypes.c_int),
        ("AdminStatus", ctypes.c_int), ("MediaConnect", ctypes.c_int), ("NetGuid", w.DWORD * 4),
        ("ConnType", ctypes.c_int), ("TxSpeed", ctypes.c_uint64), ("RxSpeed", ctypes.c_uint64),
        ("InOctets", ctypes.c_uint64), ("_in", ctypes.c_uint64 * 8), ("OutOctets", ctypes.c_uint64),
        ("_out", ctypes.c_uint64 * 9),
    ]


class PREFIX(ctypes.Structure):
    _fields_ = [("Prefix", SOCKADDR), ("Length", ctypes.c_ubyte)]


class ROUTE(ctypes.Structure):
    _fields_ = [
        ("Luid", ctypes.c_uint64), ("Index", w.ULONG), ("Dest", PREFIX), ("NextHop", SOCKADDR),
        ("SitePrefixLength", ctypes.c_ubyte), ("Valid", w.ULONG), ("Preferred", w.ULONG), ("Metric", w.ULONG),
        ("Protocol", ctypes.c_int), ("Loopback", ctypes.c_ubyte), ("Auto", ctypes.c_ubyte),
        ("Publish", ctypes.c_ubyte), ("Immortal", ctypes.c_ubyte), ("Age", w.ULONG), ("Origin", ctypes.c_int),
    ]


class ROUTE_TABLE(ctypes.Structure):
    _fields_ = [("Count", w.ULONG), ("Rows", ROUTE * 1)]


class IP_OPT(ctypes.Structure):
    _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte), ("Flags", ctypes.c_ubyte),
                ("OptionsSize", ctypes.c_ubyte), ("OptionsData", ctypes.c_void_p)]


class ECHO(ctypes.Structure):
    _fields_ = [("Address", w.ULONG), ("Status", w.ULONG), ("Rtt", w.ULONG), ("DataSize", w.USHORT),
                ("Reserved", w.USHORT), ("Data", ctypes.c_void_p), ("Options", IP_OPT)]


class ECHO6(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("Addr", ctypes.c_ubyte * 26), ("Status", w.ULONG), ("Rtt", w.UINT)]


def _sig(fn, res, *args):
    fn.restype = res
    fn.argtypes = list(args)
    return fn


_adapters = _sig(iphlp.GetAdaptersAddresses, w.ULONG, w.ULONG, w.ULONG, ctypes.c_void_p, ctypes.c_void_p,
                 ctypes.POINTER(w.ULONG))
_if2 = _sig(iphlp.GetIfEntry2, w.DWORD, ctypes.POINTER(IF_ROW2))
_table = _sig(iphlp.GetIpForwardTable2, w.DWORD, ctypes.c_ushort, ctypes.POINTER(ctypes.POINTER(ROUTE_TABLE)))
_free = _sig(iphlp.FreeMibTable, None, ctypes.c_void_p)
_init_route = _sig(iphlp.InitializeIpForwardEntry, None, ctypes.POINTER(ROUTE))
_add_route = _sig(iphlp.CreateIpForwardEntry2, w.DWORD, ctypes.POINTER(ROUTE))
_del_route = _sig(iphlp.DeleteIpForwardEntry2, w.DWORD, ctypes.POINTER(ROUTE))
_best_route = _sig(iphlp.GetBestRoute2, w.DWORD, ctypes.POINTER(ctypes.c_uint64), w.ULONG, ctypes.POINTER(SOCKADDR),
                   ctypes.POINTER(SOCKADDR), w.ULONG, ctypes.POINTER(ROUTE), ctypes.POINTER(SOCKADDR))
_icmp4 = _sig(iphlp.IcmpCreateFile, w.HANDLE)
_icmp6 = _sig(iphlp.Icmp6CreateFile, w.HANDLE)
_icmp_close = _sig(iphlp.IcmpCloseHandle, w.BOOL, w.HANDLE)
_echo4 = _sig(iphlp.IcmpSendEcho2Ex, w.DWORD, w.HANDLE, w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, w.ULONG,
              w.ULONG, ctypes.c_void_p, w.WORD, ctypes.POINTER(IP_OPT), ctypes.c_void_p, w.DWORD, w.DWORD)
_echo6 = _sig(iphlp.Icmp6SendEcho2, w.DWORD, w.HANDLE, w.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
              ctypes.POINTER(SOCKADDR), ctypes.POINTER(SOCKADDR), ctypes.c_void_p, w.WORD, ctypes.POINTER(IP_OPT),
              ctypes.c_void_p, w.DWORD, w.DWORD)


def run(args, timeout=30, input=None):
    try:
        return subprocess.run([str(a) for a in args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, creationflags=NO_WINDOW, input=input)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(args, 1, "", str(exc))


def netsh(*args):
    return run([paths.system32("netsh.exe"), *args])


def powershell(script, timeout=60):
    exe = paths.system32(r"WindowsPowerShell\v1.0\powershell.exe")
    return run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script], timeout)


def to_sockaddr(ip):
    addr = ipaddress.ip_address(ip)
    sa = SOCKADDR()
    raw = addr.packed
    if addr.version == 4:
        sa.family = socket.AF_INET
        sa.data[0:4] = raw
    else:
        sa.family = socket.AF_INET6
        sa.data[4:20] = raw
    return sa


def from_sockaddr(sa):
    if sa.family == socket.AF_INET:
        return socket.inet_ntop(socket.AF_INET, bytes(sa.data[0:4]))
    if sa.family == socket.AF_INET6:
        return socket.inet_ntop(socket.AF_INET6, bytes(sa.data[4:20]))
    return ""


def _walk(node):
    while node:
        item = node.contents
        yield item
        node = item.Next


def _ips(node):
    return [ip for item in _walk(node) if item.Address.lpSockaddr
            for ip in [from_sockaddr(item.Address.lpSockaddr.contents)] if ip]


def adapters():
    size = w.ULONG(32 * 1024)
    for _ in range(4):
        buf = ctypes.create_string_buffer(size.value)
        code = _adapters(0, 0x80 | 0x02 | 0x04, None, buf, ctypes.byref(size))
        if code == 0:
            break
        if code != 111:
            return []
    else:
        return []
    result = []
    for a in _walk(ctypes.cast(buf, ctypes.POINTER(ADAPTER))):
        addrs = []
        for u in _walk(a.Unicast):
            ip = from_sockaddr(u.Address.lpSockaddr.contents) if u.Address.lpSockaddr else ""
            if ip:
                addrs.append(f"{ip}/{u.OnLinkPrefixLength}")
        result.append({
            "name": a.FriendlyName or "", "desc": a.Description or "", "guid": (a.AdapterName or b"").decode(),
            "index": a.IfIndex or a.Ipv6IfIndex, "index6": a.Ipv6IfIndex or a.IfIndex, "luid": a.Luid,
            "up": a.OperStatus == 1, "type": a.IfType, "mtu": a.Mtu, "addrs": addrs,
            "gateways": _ips(a.Gateway), "dns": _ips(a.Dns), "metric4": a.Ipv4Metric, "metric6": a.Ipv6Metric,
            "speed": a.RxSpeed,
        })
    return result


def adapter(name):
    for a in adapters():
        if a["name"] == name:
            return a
    return None


def exists(name):
    a = adapter(name)
    return bool(a and a["up"])


def addresses(name):
    a = adapter(name)
    return list(a["addrs"]) if a else []


def source(a, family):
    if not a:
        return ""
    for item in a["addrs"]:
        ip = ipaddress.ip_interface(item).ip
        if ip.version == family and not ip.is_link_local:
            return str(ip)
    return ""


def counters(name):
    a = adapter(name)
    if not a:
        return None
    row = IF_ROW2()
    row.Luid = a["luid"]
    if _if2(ctypes.byref(row)):
        return None
    return row.InOctets, row.OutOctets


def routes(family=0):
    ptr = ctypes.POINTER(ROUTE_TABLE)()
    if _table(family, ctypes.byref(ptr)):
        return []
    try:
        count = ptr.contents.Count
        rows = ctypes.cast(ctypes.addressof(ptr.contents) + ROUTE_TABLE.Rows.offset, ctypes.POINTER(ROUTE))
        out = []
        for i in range(count):
            r = rows[i]
            dest = from_sockaddr(r.Dest.Prefix)
            if dest:
                out.append({"luid": r.Luid, "index": r.Index, "dest": f"{dest}/{r.Dest.Length}",
                            "hop": from_sockaddr(r.NextHop), "metric": r.Metric})
        return out
    finally:
        _free(ptr)


def uplink():
    """Return (adapter, gateway) for the best non-NegroBlip default route."""
    by_luid = {a["luid"]: a for a in adapters()}
    best = None
    for r in routes():
        if r["dest"] not in ("0.0.0.0/0", "::/0"):
            continue
        a = by_luid.get(r["luid"])
        if not a or not a["up"] or a["name"].startswith(OWN):
            continue
        v6 = r["dest"] == "::/0"
        score = (v6, r["metric"] + (a["metric6"] if v6 else a["metric4"]))
        if best is None or score < best[0]:
            best = (score, a, r["hop"])
    return (best[1], best[2]) if best else (None, "")


def best_route(ip):
    dest = to_sockaddr(ip)
    row, src = ROUTE(), SOCKADDR()
    if _best_route(None, 0, None, ctypes.byref(dest), 0, ctypes.byref(row), ctypes.byref(src)):
        return None
    return {"luid": row.Luid, "index": row.Index, "hop": from_sockaddr(row.NextHop), "source": from_sockaddr(src)}


def add_route(a, dest, hop=None, metric=0):
    net = ipaddress.ip_network(dest, strict=False)
    row = ROUTE()
    _init_route(ctypes.byref(row))
    row.Luid = a["luid"]
    row.Index = a["index"] if net.version == 4 else a["index6"]
    row.Dest.Prefix = to_sockaddr(str(net.network_address))
    row.Dest.Length = net.prefixlen
    row.NextHop = to_sockaddr(hop or ("0.0.0.0" if net.version == 4 else "::"))
    row.Metric = metric
    row.Protocol = 3
    code = _add_route(ctypes.byref(row))
    if code == 5010:
        _del_route(ctypes.byref(row))
        code = _add_route(ctypes.byref(row))
    if code:
        raise OSError(f"could not add route {dest} on {a['name']} (error {code})")
    return row


def delete_route(row):
    _del_route(ctypes.byref(row))


def ping(ip, src="", timeout=1.0, size=32, df=False):
    """Return (status, rtt_ms). status 0 is success; 11009 means fragmentation needed."""
    addr = ipaddress.ip_address(ip)
    payload = ctypes.create_string_buffer(b"n" * size, max(size, 1))
    opt = IP_OPT(128, 0, 0x02 if df else 0, 0, None)
    reply = ctypes.create_string_buffer(size + 512)
    ms = max(1, int(timeout * 1000))
    if addr.version == 4:
        h = _icmp4()
        try:
            s = struct.unpack("<I", socket.inet_aton(src))[0] if src else 0
            d = struct.unpack("<I", addr.packed)[0]
            n = _echo4(h, None, None, None, s, d, payload, size, ctypes.byref(opt), reply, len(reply), ms)
            if not n:
                return ctypes.get_last_error() or 11010, None
            e = ECHO.from_buffer(reply)
            return e.Status, float(e.Rtt)
        finally:
            _icmp_close(h)
    h = _icmp6()
    try:
        s, d = to_sockaddr(src or "::"), to_sockaddr(ip)
        n = _echo6(h, None, None, None, ctypes.byref(s), ctypes.byref(d), payload, size, ctypes.byref(opt),
                   reply, len(reply), ms)
        if not n:
            return ctypes.get_last_error() or 11010, None
        e = ECHO6.from_buffer(reply)
        return e.Status, float(e.Rtt)
    finally:
        _icmp_close(h)


def tcp_time(ip, port, src="", timeout=2.0):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        try:
            if src:
                sock.bind((src, 0))
            start = time.monotonic()
            sock.connect((ip, port))
            return (time.monotonic() - start) * 1000
        except ConnectionRefusedError:
            return (time.monotonic() - start) * 1000
        except OSError:
            return None


def bind_interface(sock, a):
    """Pin a socket to one adapter."""
    if sock.family == socket.AF_INET:
        sock.setsockopt(socket.IPPROTO_IP, 31, socket.htonl(a["index"]))
    else:
        sock.setsockopt(socket.IPPROTO_IPV6, 31, a["index6"])


def set_dns(a, servers):
    for fam, version in (("ipv4", 4), ("ipv6", 6)):
        mine = [s for s in servers if ipaddress.ip_address(s).version == version]
        idx = a["index"] if version == 4 else a["index6"]
        result = netsh("interface", fam, "set", "dnsservers", f"name={idx}", "source=static",
                       f"address={mine[0] if mine else 'none'}", "register=none", "validate=no")
        if result.returncode and mine:
            netsh("interface", fam, "set", "dnsservers", f"name={idx}", "source=static", f"address={mine[0]}",
                  "validate=no")
        for n, s in enumerate(mine[1:], 2):
            netsh("interface", fam, "add", "dnsservers", f"name={idx}", f"address={s}", f"index={n}", "validate=no")
    flush_dns()


def flush_dns():
    try:
        ctypes.WinDLL("dnsapi").DnsFlushResolverCache()
    except (OSError, AttributeError):
        pass


def set_metric(a, metric):
    netsh("interface", "ipv4", "set", "interface", a["index"], f"metric={metric}", "store=active")
    netsh("interface", "ipv6", "set", "interface", a["index6"], f"metric={metric}", "store=active")


def set_mtu(a, mtu):
    netsh("interface", "ipv4", "set", "subinterface", a["index"], f"mtu={mtu}", "store=active")
    netsh("interface", "ipv6", "set", "subinterface", a["index6"], f"mtu={max(mtu, 1280)}", "store=active")


def reset_connections(local_ips):
    """Close established IPv4 TCP connections that still use the given local addresses."""
    get = _sig(iphlp.GetTcpTable, w.DWORD, ctypes.c_void_p, ctypes.POINTER(w.ULONG), w.BOOL)
    put = _sig(iphlp.SetTcpEntry, w.DWORD, ctypes.c_void_p)
    size = w.ULONG(0)
    get(None, ctypes.byref(size), False)
    size.value += 4096
    buf = ctypes.create_string_buffer(size.value)
    if get(buf, ctypes.byref(size), False):
        return 0
    wanted = {struct.unpack("<I", socket.inet_aton(i))[0] for i in local_ips if ":" not in i}
    count = struct.unpack_from("<I", buf, 0)[0]
    closed = 0
    for i in range(count):
        state, laddr, lport, raddr, rport = struct.unpack_from("<5I", buf, 4 + i * 20)
        if state != 5 or laddr not in wanted:
            continue
        remote = ipaddress.ip_address(struct.pack("<I", raddr))
        if remote.is_private or remote.is_loopback or remote.is_link_local:
            continue
        row = (w.DWORD * 5)(12, laddr, lport, raddr, rport)
        if put(row) == 0:
            closed += 1
    return closed
