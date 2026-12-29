"""Per-flow rerouting with WinDivert for split tunneling and WARP routing.

Selected flows are redirected to a local relay, which opens the real connection
from the interface the flow should leave through.
"""

import ctypes
import ipaddress
import selectors
import socket
import struct
import threading
import time
from ctypes import wintypes as w

import procs
from negroblip.win import net, paths

LAN = [ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "224.0.0.0/4",
    "255.255.255.255/32", "127.0.0.0/8", "fc00::/7", "fe80::/10", "ff00::/8", "::1/128")]


class ADDRESS(ctypes.Structure):
    _fields_ = [("ts", ctypes.c_int64), ("bits", ctypes.c_uint32), ("reserved", ctypes.c_uint32),
                ("ifidx", ctypes.c_uint32), ("subidx", ctypes.c_uint32), ("pad", ctypes.c_ubyte * 56)]


OUTBOUND = 1 << 17
IPV6 = 1 << 20
_lib = None


def lib():
    global _lib
    if _lib is None:
        path = paths.service_dir() / "WinDivert.dll"
        if not path.is_file():
            raise OSError("WinDivert is missing. Reinstall NegroBlip VPN.")
        d = ctypes.WinDLL(str(path), use_last_error=True)
        H, P, A = w.HANDLE, ctypes.c_void_p, ctypes.POINTER(ADDRESS)
        for fn, res, args in (
            (d.WinDivertOpen, H, (ctypes.c_char_p, ctypes.c_int, ctypes.c_int16, ctypes.c_uint64)),
            (d.WinDivertRecv, w.BOOL, (H, P, w.UINT, ctypes.POINTER(w.UINT), A)),
            (d.WinDivertSend, w.BOOL, (H, P, w.UINT, ctypes.POINTER(w.UINT), A)),
            (d.WinDivertShutdown, w.BOOL, (H, ctypes.c_int)),
            (d.WinDivertClose, w.BOOL, (H,)),
            (d.WinDivertSetParam, w.BOOL, (H, ctypes.c_int, ctypes.c_uint64)),
            (d.WinDivertHelperCalcChecksums, w.BOOL, (P, w.UINT, A, ctypes.c_uint64)),
        ):
            fn.restype, fn.argtypes = res, list(args)
        _lib = d
    return _lib


def parse_ports(text):
    ports = set()
    for part in text.split(","):
        lo, _, hi = part.strip().partition("-")
        ports.update(range(int(lo), int(hi or lo) + 1))
    return ports


def port_filter(text, field):
    terms = []
    for part in text.split(","):
        lo, _, hi = part.strip().partition("-")
        terms.append(f"({field} >= {lo} and {field} <= {hi})" if hi else f"{field} == {lo}")
    return "(" + " or ".join(terms) + ")"


def _ip(raw):
    return str(ipaddress.ip_address(raw))


class Target:
    def __init__(self, adapter, mtu=0):
        self.adapter = adapter
        self.name = adapter["name"]
        self.src = {v: net.source(adapter, v) for v in (4, 6) if net.source(adapter, v)}
        self.mtu = mtu or adapter["mtu"]

    def socket(self, version, kind):
        sock = socket.socket(socket.AF_INET if version == 4 else socket.AF_INET6, kind)
        try:
            net.bind_interface(sock, self.adapter)
            sock.bind((self.src[version], 0))
        except OSError:
            sock.close()
            raise
        return sock


class Flow:
    __slots__ = ("target", "seen", "local", "lport", "remote", "rport", "ifidx", "subidx", "sock", "version")

    def __init__(self, target, local, lport, remote, rport, addr):
        self.target, self.local, self.lport, self.remote, self.rport = target, local, lport, remote, rport
        self.ifidx, self.subidx = addr.ifidx, addr.subidx
        self.version = 4 if len(local) == 4 else 6
        self.seen = time.monotonic()
        self.sock = None


class Router:
    def __init__(self, base, split=None, split_apps=(), split_sid="", warp=None, warp_ports="", skip=()):
        self.base_idx = {base["index"], base["index6"]}
        self.split = split
        self.apps = {procs.norm(a) for a in split_apps}
        self.sid = split_sid
        self.warp = warp
        self.warp_ports = parse_ports(warp_ports) if warp else set()
        self.skip = {ipaddress.ip_address(s).packed for s in skip}
        self.tcp = {}
        self.udp = {}
        self.pid_cache = {}
        self.owner_cache = {}
        self.running = True
        self.error = ""
        self.moved = 0
        self.relayed = 0
        self.listeners = []
        self.conns = set()
        self.lock = threading.Lock()
        self.selector = selectors.DefaultSelector()
        self.udp_pending = []

        self.port = self._listen()
        base_f = " or ".join(f"ifIdx == {i}" for i in sorted(self.base_idx))
        if split:
            scope = "(tcp or udp)"
        else:
            scope = (f"({port_filter(warp_ports, 'tcp.DstPort')} or {port_filter(warp_ports, 'udp.DstPort')}"
                     f" or tcp.SrcPort == {self.port})")
        flt = f"outbound and !loopback and ({base_f}) and {scope}"
        d = lib()
        self.handle = d.WinDivertOpen(flt.encode(), 0, 0, 0)
        if not self.handle or self.handle == w.HANDLE(-1).value:
            err = ctypes.get_last_error()
            for s in self.listeners:
                s.close()
            raise OSError(f"WinDivert could not start (error {err}).")
        d.WinDivertSetParam(self.handle, 0, 8192)
        d.WinDivertSetParam(self.handle, 2, 16 * 1024 * 1024)
        self.threads = [threading.Thread(target=self._loop, daemon=True),
                        threading.Thread(target=self._udp_loop, daemon=True)]
        self.threads += [threading.Thread(target=self._accept, args=(s,), daemon=True) for s in self.listeners]
        for t in self.threads:
            t.start()

    def _listen(self):
        v4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        v4.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        v4.bind(("0.0.0.0", 0))
        port = v4.getsockname()[1]
        v4.listen(128)
        self.listeners.append(v4)
        try:
            v6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            v6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            v6.bind(("::", port))
            v6.listen(128)
            self.listeners.append(v6)
        except OSError:
            pass
        return port

    def stop(self):
        self.running = False
        d = lib()
        d.WinDivertShutdown(self.handle, 3)
        for s in self.listeners:
            s.close()
        with self.lock:
            conns = list(self.conns)
        for s in conns:
            try:
                s.close()
            except OSError:
                pass
        for t in self.threads:
            t.join(2)
        d.WinDivertClose(self.handle)

    # selection ----------------------------------------------------------
    def _split_pid(self, pid):
        now = time.monotonic()
        hit = self.pid_cache.get(pid)
        if hit and now - hit[1] < 5:
            return hit[0]
        result = False
        if pid > 4:
            path = procs.image(pid)
            result = bool(path) and procs.norm(path) in self.apps
            if not result:
                tree = procs.parents()
                cur = tree.get(pid, 0)
                for _ in range(4):
                    if cur <= 4:
                        break
                    p = procs.image(cur)
                    if p and procs.norm(p) in self.apps:
                        result = True
                        break
                    cur = tree.get(cur, 0)
            if result and self.sid and procs.owner(pid) != self.sid:
                result = False
        self.pid_cache[pid] = (result, now)
        return result

    def _owner(self, proto, version, port):
        key = (proto, version)
        now = time.monotonic()
        table, at = self.owner_cache.get(key, ({}, 0))
        if port not in table or now - at > 0.5:
            table = procs.port_owners(proto, version)
            if proto == 17 and version == 4 and port not in table:
                table.update({p: o for p, o in procs.port_owners(17, 6).items() if p not in table})
            self.owner_cache[key] = (table, now)
        return table.get(port, 0)

    def _choose(self, version, proto, sport, dport, dst):
        if dst in self.skip:
            return None
        ip = ipaddress.ip_address(dst)
        if any(ip in n for n in LAN if n.version == version):
            return None
        if self.split and version in self.split.src:
            if self._split_pid(self._owner(proto, version, sport)):
                return self.split
        if self.warp and version in self.warp.src and dport in self.warp_ports:
            return self.warp
        return None

    # packet loop --------------------------------------------------------
    def _loop(self):
        d = lib()
        buf = (ctypes.c_ubyte * 65536)()
        view = memoryview(buf).cast("B")
        size = w.UINT()
        addr = ADDRESS()
        last_gc = time.monotonic()
        while self.running:
            if not d.WinDivertRecv(self.handle, buf, 65536, ctypes.byref(size), ctypes.byref(addr)):
                if self.running:
                    self.error = f"WinDivert stopped (error {ctypes.get_last_error()})."
                break
            n = size.value
            try:
                action = self._handle(view, n, addr)
            except Exception:
                action = 0
            if action == 2:
                continue
            if action == 1:
                addr.bits &= ~OUTBOUND
                d.WinDivertHelperCalcChecksums(buf, n, ctypes.byref(addr), 0)
            d.WinDivertSend(self.handle, buf, n, None, ctypes.byref(addr))
            now = time.monotonic()
            if now - last_gc > 30:
                last_gc = now
                self._gc(now)

    def _handle(self, b, n, addr):
        version = b[0] >> 4
        if version == 4:
            off = (b[0] & 0x0F) * 4
            proto = b[9]
            s_at, d_at, alen = 12, 16, 4
            if struct.unpack_from(">H", b, 6)[0] & 0x3FFF:
                return 0
        elif version == 6:
            off, proto = 40, b[6]
            s_at, d_at, alen = 8, 24, 16
        else:
            return 0
        if proto not in (6, 17) or n < off + 8:
            return 0
        sport, dport = struct.unpack_from(">HH", b, off)
        src, dst = bytes(b[s_at:s_at + alen]), bytes(b[d_at:d_at + alen])
        now = time.monotonic()

        if proto == 6:
            if n < off + 20:
                return 0
            if sport == self.port:
                flow = self.tcp.get((dst, dport))
                if not flow or not flow.target:
                    return 0
                flow.seen = now
                b[s_at:s_at + alen], b[d_at:d_at + alen] = flow.remote, flow.local
                struct.pack_into(">HH", b, off, flow.rport, flow.lport)
                addr.ifidx, addr.subidx = flow.ifidx, flow.subidx
                return 1
            key = (dst, sport)
            flow = self.tcp.get(key)
            syn = (b[off + 13] & 0x12) == 0x02
            if syn and (flow is None or flow.rport != dport or flow.local != src):
                flow = Flow(self._choose(version, 6, sport, dport, dst), src, sport, dst, dport, addr)
                self.tcp[key] = flow
                if flow.target:
                    self.moved += 1
            if not flow or not flow.target or flow.rport != dport:
                return 0
            flow.seen = now
            b[s_at:s_at + alen], b[d_at:d_at + alen] = flow.remote, flow.local
            struct.pack_into(">HH", b, off, flow.lport, self.port)
            return 1

        key = (src, sport, dst, dport)
        flow = self.udp.get(key)
        if flow is None:
            flow = Flow(self._choose(version, 17, sport, dport, dst), src, sport, dst, dport, addr)
            if flow.target:
                try:
                    flow.sock = flow.target.socket(version, socket.SOCK_DGRAM)
                    flow.sock.connect((_ip(dst), dport))
                    flow.sock.setblocking(False)
                    with self.lock:
                        self.udp_pending.append(flow)
                    self.moved += 1
                except OSError:
                    flow.target = None
            self.udp[key] = flow
        flow.seen = now
        if not flow.target:
            return 0
        try:
            flow.sock.send(bytes(b[off + 8:n]))
        except OSError:
            pass
        return 2

    # TCP relay ----------------------------------------------------------
    def _accept(self, listener):
        while self.running:
            try:
                client, peer = listener.accept()
            except OSError:
                if not self.running:
                    return
                continue
            try:
                remote = ipaddress.ip_address(peer[0].split("%")[0]).packed
            except ValueError:
                client.close()
                continue
            flow = self.tcp.get((remote, peer[1]))
            if not flow or not flow.target:
                client.close()
                continue
            threading.Thread(target=self._relay, args=(client, flow), daemon=True).start()

    def _relay(self, client, flow):
        upstream = None
        try:
            upstream = flow.target.socket(flow.version, socket.SOCK_STREAM)
            with self.lock:
                self.conns.update((client, upstream))
            upstream.settimeout(10)
            upstream.connect((_ip(flow.remote), flow.rport))
            upstream.settimeout(None)
            client.settimeout(None)
            self.relayed += 1
            t = threading.Thread(target=self._pipe, args=(upstream, client), daemon=True)
            t.start()
            self._pipe(client, upstream)
            t.join()
        except OSError:
            pass
        finally:
            for s in (client, upstream):
                if s is not None:
                    with self.lock:
                        self.conns.discard(s)
                    s.close()

    @staticmethod
    def _pipe(a, b):
        try:
            while True:
                data = a.recv(65536)
                if not data:
                    break
                b.sendall(data)
            b.shutdown(socket.SHUT_WR)
        except OSError:
            for s in (a, b):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    # UDP relay ----------------------------------------------------------
    def _udp_loop(self):
        d = lib()
        while self.running:
            with self.lock:
                pending, self.udp_pending = self.udp_pending, []
            for flow in pending:
                try:
                    self.selector.register(flow.sock, selectors.EVENT_READ, flow)
                except (KeyError, ValueError, OSError):
                    pass
            if not self.selector.get_map():
                time.sleep(0.02)
                continue
            try:
                events = self.selector.select(0.02)
            except OSError:
                for k in list(self.selector.get_map().values()):
                    if k.fileobj.fileno() == -1:
                        self.selector.unregister(k.fileobj)
                continue
            for k, _ in events:
                flow = k.data
                try:
                    data = flow.sock.recv(65535)
                except BlockingIOError:
                    continue
                except OSError:
                    continue
                flow.seen = time.monotonic()
                self.relayed += 1
                self._inject_udp(d, flow, data)
        for k in list(self.selector.get_map().values()):
            k.fileobj.close()

    def _inject_udp(self, d, flow, data):
        udp = struct.pack(">HHHH", flow.rport, flow.lport, 8 + len(data), 0) + data
        addr = ADDRESS()
        if flow.version == 4:
            head = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0, flow.remote, flow.local)
        else:
            head = struct.pack(">IHBB16s16s", 6 << 28, len(udp), 17, 64, flow.remote, flow.local)
            addr.bits |= IPV6
        packet = head + udp
        buf = ctypes.create_string_buffer(packet, len(packet))
        addr.ifidx, addr.subidx = flow.ifidx, flow.subidx
        d.WinDivertHelperCalcChecksums(buf, len(packet), ctypes.byref(addr), 0)
        d.WinDivertSend(self.handle, buf, len(packet), None, ctypes.byref(addr))

    def _gc(self, now):
        for key, flow in list(self.tcp.items()):
            if now - flow.seen > (1800 if flow.target else 120):
                self.tcp.pop(key, None)
        for key, flow in list(self.udp.items()):
            if now - flow.seen > 120:
                self.udp.pop(key, None)
                if flow.sock:
                    flow.sock.close()
        if len(self.pid_cache) > 2000:
            self.pid_cache.clear()
