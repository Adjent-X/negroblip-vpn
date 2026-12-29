"""Per-flow rerouting with WinDivert for split tunneling and WARP routing."""

import ctypes
import ipaddress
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


class Target:
    def __init__(self, adapter, mtu=0):
        self.name = adapter["name"]
        self.idx = {4: adapter["index"], 6: adapter["index6"]}
        self.src = {}
        for v in (4, 6):
            ip = net.source(adapter, v)
            if ip:
                self.src[v] = ipaddress.ip_address(ip).packed
        self.mtu = mtu or adapter["mtu"]


def clamp_mss(buf, off, limit):
    if not buf[off + 13] & 0x02:
        return
    end = off + (buf[off + 12] >> 4) * 4
    i = off + 20
    while i < end:
        kind = buf[i]
        if kind == 0:
            return
        if kind == 1:
            i += 1
            continue
        if i + 1 >= end or buf[i + 1] < 2:
            return
        if kind == 2 and buf[i + 1] == 4 and i + 4 <= end:
            if struct.unpack_from(">H", buf, i + 2)[0] > limit:
                struct.pack_into(">H", buf, i + 2, limit)
            return
        i += buf[i + 1]


class Router:
    def __init__(self, base, split=None, split_apps=(), split_sid="", warp=None, warp_ports="", skip=()):
        self.base = Target(base)
        self.base_idx = set(self.base.idx.values())
        self.split = split
        self.apps = {procs.norm(a) for a in split_apps}
        self.sid = split_sid
        self.warp = warp
        self.warp_ports = parse_ports(warp_ports) if warp else set()
        self.skip = {ipaddress.ip_address(s).packed for s in skip}
        self.flows = {}
        self.back = {}
        self.pid_cache = {}
        self.owner_cache = {}
        self.running = True
        self.error = ""
        self.moved = 0

        base_f = " or ".join(f"ifIdx == {i}" for i in sorted(self.base_idx))
        targets = set()
        for t in (split, warp):
            if t:
                targets.update(t.idx.values())
        tgt_f = " or ".join(f"ifIdx == {i}" for i in sorted(targets))
        if split:
            out = f"(outbound and ({base_f}))"
            inc = f"(inbound and ({tgt_f}))"
        else:
            out = f"(outbound and ({base_f}) and ({port_filter(warp_ports, 'tcp.DstPort')} or {port_filter(warp_ports, 'udp.DstPort')}))"
            inc = f"(inbound and ({tgt_f}) and ({port_filter(warp_ports, 'tcp.SrcPort')} or {port_filter(warp_ports, 'udp.SrcPort')}))"
        flt = f"(tcp or udp) and !loopback and ({out} or {inc})"
        d = lib()
        self.handle = d.WinDivertOpen(flt.encode(), 0, 0, 0)
        if not self.handle or self.handle == w.HANDLE(-1).value:
            raise OSError(f"WinDivert could not start (error {ctypes.get_last_error()}).")
        d.WinDivertSetParam(self.handle, 0, 8192)
        d.WinDivertSetParam(self.handle, 2, 16 * 1024 * 1024)
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        d = lib()
        d.WinDivertShutdown(self.handle, 3)
        self.thread.join(3)
        d.WinDivertClose(self.handle)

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
                if self._handle(view, n, addr):
                    d.WinDivertHelperCalcChecksums(buf, n, ctypes.byref(addr), 0)
            except Exception:
                pass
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
            if struct.unpack_from(">H", b, 6)[0] & 0x1FFF:
                return False
        elif version == 6:
            off, proto = 40, b[6]
            s_at, d_at, alen = 8, 24, 16
        else:
            return False
        if proto not in (6, 17) or n < off + 8:
            return False
        sport, dport = struct.unpack_from(">HH", b, off)
        src, dst = bytes(b[s_at:s_at + alen]), bytes(b[d_at:d_at + alen])
        now = time.monotonic()
        if addr.bits & OUTBOUND:
            if addr.ifidx not in self.base_idx:
                return False
            key = (proto, src, sport, dst, dport)
            flow = self.flows.get(key)
            syn = proto == 6 and n >= off + 20 and (b[off + 13] & 0x12) == 0x02
            if flow is None or (syn and flow[0] is None):
                if proto == 6 and not syn:
                    return False
                target = self._choose(version, proto, sport, dport, dst)
                flow = [target, now, addr.ifidx, addr.subidx, src]
                self.flows[key] = flow
                if target:
                    self.back[(proto, target.src[version], sport, dst, dport)] = flow
                    self.moved += 1
            flow[1] = now
            target = flow[0]
            if not target:
                return False
            b[s_at:s_at + alen] = target.src[version]
            addr.ifidx, addr.subidx = target.idx[version], 0
            if proto == 6 and n >= off + 20:
                clamp_mss(b, off, target.mtu - (40 if version == 4 else 60))
            return True
        flow = self.back.get((proto, dst, dport, src, sport))
        if not flow:
            return False
        flow[1] = now
        b[d_at:d_at + alen] = flow[4]
        addr.ifidx, addr.subidx = flow[2], flow[3]
        if proto == 6 and n >= off + 20:
            clamp_mss(b, off, flow[0].mtu - (40 if version == 4 else 60))
        return True

    def _gc(self, now):
        for key, flow in list(self.flows.items()):
            limit = 120 if key[0] == 17 else 1800
            if flow[0] is None:
                limit = 60
            if now - flow[1] > limit:
                del self.flows[key]
                if flow[0]:
                    version = 4 if len(key[1]) == 4 else 6
                    self.back.pop((key[0], flow[0].src[version], key[2], key[3], key[4]), None)
        if len(self.pid_cache) > 2000:
            self.pid_cache.clear()
