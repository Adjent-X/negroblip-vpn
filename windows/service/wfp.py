"""Windows Filtering Platform rules for the kill switch and subnet isolation."""

import ctypes
import ipaddress
import uuid
from ctypes import wintypes as w

fw = ctypes.WinDLL("fwpuclnt")


class GUID(ctypes.Structure):
    _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]


def guid(text):
    return GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


class BLOB(ctypes.Structure):
    _fields_ = [("size", w.UINT), ("data", ctypes.c_void_p)]


class DISPLAY(ctypes.Structure):
    _fields_ = [("name", w.LPWSTR), ("description", w.LPWSTR)]


class _VAL(ctypes.Union):
    _fields_ = [("u8", ctypes.c_ubyte), ("u16", ctypes.c_ushort), ("u32", ctypes.c_uint), ("ptr", ctypes.c_void_p)]


class VALUE(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("v", _VAL)]


class COND(ctypes.Structure):
    _fields_ = [("field", GUID), ("match", ctypes.c_int), ("value", VALUE)]


class ACTION(ctypes.Structure):
    _fields_ = [("type", w.UINT), ("key", GUID)]


class _CTX(ctypes.Union):
    _fields_ = [("raw", ctypes.c_uint64), ("key", GUID)]


class FILTER(ctypes.Structure):
    _fields_ = [
        ("key", GUID), ("display", DISPLAY), ("flags", w.UINT), ("provider", ctypes.c_void_p), ("data", BLOB),
        ("layer", GUID), ("sublayer", GUID), ("weight", VALUE), ("count", w.UINT),
        ("conds", ctypes.POINTER(COND)), ("action", ACTION), ("ctx", _CTX), ("reserved", ctypes.c_void_p),
        ("id", ctypes.c_uint64), ("effective", VALUE),
    ]


class SESSION(ctypes.Structure):
    _fields_ = [("key", GUID), ("display", DISPLAY), ("flags", w.UINT), ("wait", w.UINT), ("pid", w.DWORD),
                ("sid", ctypes.c_void_p), ("user", w.LPWSTR), ("kernel", w.BOOL)]


class SUBLAYER(ctypes.Structure):
    _fields_ = [("key", GUID), ("display", DISPLAY), ("flags", w.UINT), ("provider", ctypes.c_void_p),
                ("data", BLOB), ("weight", ctypes.c_ushort)]


class V4(ctypes.Structure):
    _fields_ = [("addr", w.UINT), ("mask", w.UINT)]


class V6(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_ubyte * 16), ("prefix", ctypes.c_ubyte)]


def _sig(fn, *args):
    fn.restype = w.DWORD
    fn.argtypes = list(args)
    return fn


H, P = w.HANDLE, ctypes.c_void_p
_open = _sig(fw.FwpmEngineOpen0, w.LPCWSTR, w.UINT, P, ctypes.POINTER(SESSION), ctypes.POINTER(H))
_close = _sig(fw.FwpmEngineClose0, H)
_sublayer = _sig(fw.FwpmSubLayerAdd0, H, ctypes.POINTER(SUBLAYER), P)
_filter = _sig(fw.FwpmFilterAdd0, H, ctypes.POINTER(FILTER), P, ctypes.POINTER(ctypes.c_uint64))
_begin = _sig(fw.FwpmTransactionBegin0, H, w.UINT)
_commit = _sig(fw.FwpmTransactionCommit0, H)
_app = _sig(fw.FwpmGetAppIdFromFileName0, w.LPCWSTR, ctypes.POINTER(ctypes.POINTER(BLOB)))
fw.FwpmFreeMemory0.argtypes = [P]

CONNECT = {4: "c38d57d1-05a7-4c33-904f-7fbceee60e82", 6: "4a72393b-319f-44bc-84c3-ba54dcb3b6b4"}
ACCEPT = {4: "e1cd9fe7-f4b5-4273-96c0-592e487b8650", 6: "a3b42c97-9f04-4672-b87e-cee9c483257f"}
REMOTE = "b235ae9a-1d64-49b8-a44c-5ff3d9095045"
IFACE = "4cd62a49-59c3-4969-b7f3-bda5d32890a4"
FLAGS = "632ce23b-5167-435c-86d7-e903684aa80c"
PROTO = "3971ef2b-623e-4f9a-8cb1-6e79b806b9a7"
RPORT = "c35a604d-d22b-4e1a-91b4-68f674ee674b"
LPORT = "0c1ba1af-5765-453f-af22-a8f791ac775b"
APPID = "d78e1e87-8644-4ea5-9437-d809ecefc971"
BLOCK, PERMIT = 0x1001, 0x1002

LAN = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "224.0.0.0/4",
       "255.255.255.255/32", "fc00::/7", "fe80::/10", "ff00::/8"]


def _check(code, what):
    if code:
        raise OSError(f"{what} failed (0x{code:08x})")


class Rules:
    """One dynamic WFP session. Closing it removes every rule it holds."""

    def __init__(self, name):
        self.name = name
        self.handle = H()
        self.keep = []
        self.apps = []
        session = SESSION()
        session.display.name = name
        session.flags = 1
        _check(_open(None, 10, None, ctypes.byref(session), ctypes.byref(self.handle)), "opening the firewall")
        try:
            _check(_begin(self.handle, 0), "starting a firewall update")
            sub = SUBLAYER()
            self.sub = guid(str(uuid.uuid4()))
            sub.key = self.sub
            sub.display.name = name
            sub.weight = 0xFFFF
            _check(_sublayer(self.handle, ctypes.byref(sub), None), "adding a firewall layer")
        except Exception:
            self.close()
            raise

    def _cond(self, field, kind, value, match=0):
        c = COND()
        c.field = guid(field)
        c.match = match
        c.value.type = kind
        if kind == 1:
            c.value.v.u8 = value
        elif kind == 2:
            c.value.v.u16 = value
        elif kind == 3:
            c.value.v.u32 = value
        elif isinstance(value, int):
            c.value.v.ptr = value
        else:
            self.keep.append(value)
            c.value.v.ptr = ctypes.addressof(value)
        return c

    def remote(self, net):
        net = ipaddress.ip_network(net, strict=False)
        if net.version == 4:
            return self._cond(REMOTE, 0x100, V4(int(net.network_address), int(net.netmask)))
        v6 = V6()
        v6.addr[:] = net.network_address.packed
        v6.prefix = net.prefixlen
        return self._cond(REMOTE, 0x101, v6)

    def iface(self, luid):
        return self._cond(IFACE, 4, ctypes.c_uint64(luid))

    def loopback(self):
        return self._cond(FLAGS, 3, 1, 6)

    def proto(self, n):
        return self._cond(PROTO, 1, n)

    def rport(self, n):
        return self._cond(RPORT, 2, n)

    def lport(self, n):
        return self._cond(LPORT, 2, n)

    def app(self, path):
        ptr = ctypes.POINTER(BLOB)()
        if _app(str(path), ctypes.byref(ptr)):
            return None
        self.apps.append(ptr)
        return self._cond(APPID, 12, ctypes.addressof(ptr.contents))

    def add(self, layer, action, weight, *conds):
        f = FILTER()
        f.display.name = self.name
        f.layer = guid(layer)
        f.sublayer = self.sub
        f.weight.type = 1
        f.weight.v.u8 = weight
        arr = (COND * len(conds))(*conds) if conds else None
        f.count = len(conds)
        f.conds = ctypes.cast(arr, ctypes.POINTER(COND)) if arr is not None else None
        f.action.type = action
        _check(_filter(self.handle, ctypes.byref(f), None, None), "adding a firewall rule")

    def commit(self):
        _check(_commit(self.handle), "applying firewall rules")
        self._release()

    def _release(self):
        for ptr in self.apps:
            fw.FwpmFreeMemory0(ctypes.byref(ptr))
        self.apps = []
        self.keep = []

    def close(self):
        if self.handle:
            _close(self.handle)
            self.handle = H()
        self._release()


def _version(net):
    return ipaddress.ip_network(net, strict=False).version


def kill_switch(tunnel_luids, endpoints, apps=()):
    """Block WAN traffic outside the tunnels while keeping the local network reachable."""
    r = Rules("NegroBlip kill switch")
    try:
        app_conds = [c for c in (r.app(p) for p in apps) if c is not None]
        for v in (4, 6):
            out, inc = CONNECT[v], ACCEPT[v]
            for layer in (out, inc):
                r.add(layer, BLOCK, 0)
                r.add(layer, PERMIT, 15, r.loopback())
                for luid in tunnel_luids:
                    r.add(layer, PERMIT, 14, r.iface(luid))
                for c in app_conds:
                    r.add(layer, PERMIT, 13, c)
                for ep in endpoints:
                    if _version(ep) == v:
                        r.add(layer, PERMIT, 13, r.remote(ep))
                if v == 4:
                    r.add(layer, PERMIT, 12, r.proto(17), r.lport(68), r.rport(67))
                else:
                    r.add(layer, PERMIT, 12, r.proto(17), r.lport(546), r.rport(547))
                for net in LAN:
                    if _version(net) == v:
                        r.add(layer, PERMIT, 10, r.remote(net))
        r.commit()
        return r
    except Exception:
        r.close()
        raise


def isolation(luid, subnets):
    """Drop inbound traffic from other hosts on the tunnel's private subnets."""
    r = Rules("NegroBlip subnet isolation")
    try:
        for net, gateway in subnets:
            layer = ACCEPT[_version(net)]
            r.add(layer, BLOCK, 10, r.iface(luid), r.remote(net))
            if gateway and _version(gateway) == _version(net):
                r.add(layer, PERMIT, 12, r.iface(luid), r.remote(gateway))
        r.commit()
        return r
    except Exception:
        r.close()
        raise
