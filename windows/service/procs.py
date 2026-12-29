"""Process and socket ownership lookups."""

import ctypes
import os
import socket
import struct
from ctypes import wintypes as w

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)
iphlp = ctypes.WinDLL("iphlpapi", use_last_error=True)


def _sig(fn, res, *args):
    fn.restype = res
    fn.argtypes = list(args)
    return fn


H, P = w.HANDLE, ctypes.c_void_p
open_process = _sig(k32.OpenProcess, H, w.DWORD, w.BOOL, w.DWORD)
close = _sig(k32.CloseHandle, w.BOOL, H)
_image = _sig(k32.QueryFullProcessImageNameW, w.BOOL, H, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD))
_times = _sig(k32.GetProcessTimes, w.BOOL, H, P, P, P, P)
_exit = _sig(k32.GetExitCodeProcess, w.BOOL, H, ctypes.POINTER(w.DWORD))
_snap = _sig(k32.CreateToolhelp32Snapshot, H, w.DWORD, w.DWORD)
_token = _sig(adv.OpenProcessToken, w.BOOL, H, w.DWORD, ctypes.POINTER(H))
_tinfo = _sig(adv.GetTokenInformation, w.BOOL, H, ctypes.c_int, P, w.DWORD, ctypes.POINTER(w.DWORD))
_sidstr = _sig(adv.ConvertSidToStringSidW, w.BOOL, P, ctypes.POINTER(w.LPWSTR))
local_free = _sig(k32.LocalFree, P, P)
_tcp = _sig(iphlp.GetExtendedTcpTable, w.DWORD, P, ctypes.POINTER(w.DWORD), w.BOOL, w.ULONG, ctypes.c_int, w.ULONG)
_udp = _sig(iphlp.GetExtendedUdpTable, w.DWORD, P, ctypes.POINTER(w.DWORD), w.BOOL, w.ULONG, ctypes.c_int, w.ULONG)


class ENTRY(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t),
                ("module", w.DWORD), ("threads", w.DWORD), ("parent", w.DWORD), ("prio", w.LONG),
                ("flags", w.DWORD), ("exe", ctypes.c_wchar * 260)]


_first = _sig(k32.Process32FirstW, w.BOOL, H, ctypes.POINTER(ENTRY))
_next = _sig(k32.Process32NextW, w.BOOL, H, ctypes.POINTER(ENTRY))


def image(pid):
    h = open_process(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = w.DWORD(1024)
        return buf.value if _image(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        close(h)


def started(pid):
    h = open_process(0x1000, False, pid)
    if not h:
        return None
    try:
        code = w.DWORD()
        if not _exit(h, ctypes.byref(code)) or code.value != 259:
            return None
        t = [ctypes.c_uint64() for _ in range(4)]
        if not _times(h, *(ctypes.byref(x) for x in t)):
            return None
        return t[0].value
    finally:
        close(h)


def token_sid(token):
    size = w.DWORD()
    _tinfo(token, 1, None, 0, ctypes.byref(size))
    buf = ctypes.create_string_buffer(size.value or 256)
    if not _tinfo(token, 1, buf, len(buf), ctypes.byref(size)):
        return ""
    sid = ctypes.c_void_p.from_buffer(buf).value
    out = w.LPWSTR()
    if not _sidstr(sid, ctypes.byref(out)):
        return ""
    value = out.value
    local_free(ctypes.cast(out, P))
    return value


def token_elevated(token):
    value, size = w.DWORD(), w.DWORD()
    return bool(_tinfo(token, 20, ctypes.byref(value), 4, ctypes.byref(size)) and value.value)


def owner(pid):
    h = open_process(0x1000, False, pid)
    if not h:
        return ""
    try:
        token = H()
        if not _token(h, 0x0008, ctypes.byref(token)):
            return ""
        try:
            return token_sid(token)
        finally:
            close(token)
    finally:
        close(h)


def parents():
    snap = _snap(2, 0)
    if not snap or snap == H(-1).value:
        return {}
    try:
        e = ENTRY()
        e.size = ctypes.sizeof(e)
        out = {}
        ok = _first(snap, ctypes.byref(e))
        while ok:
            out[e.pid] = e.parent
            ok = _next(snap, ctypes.byref(e))
        return out
    finally:
        close(snap)


def norm(path):
    return os.path.normcase(os.path.normpath(path))


def _table(fn, family, cls):
    size = w.DWORD(64 * 1024)
    for _ in range(5):
        buf = ctypes.create_string_buffer(size.value)
        code = fn(buf, ctypes.byref(size), False, family, cls, 0)
        if code == 0:
            return buf.raw
        if code != 122:
            return b""
        size.value += 8192
    return b""


def port_owners(proto, version):
    """Map local ports to owning process IDs."""
    family = socket.AF_INET if version == 4 else socket.AF_INET6
    if proto == 6:
        raw = _table(_tcp, family, 5)
        stride, port_at, pid_at = (24, 8, 20) if version == 4 else (56, 20, 52)
    else:
        raw = _table(_udp, family, 1)
        stride, port_at, pid_at = (12, 4, 8) if version == 4 else (28, 20, 24)
    owners = {}
    if len(raw) < 4:
        return owners
    count = struct.unpack_from("<I", raw, 0)[0]
    for i in range(count):
        base = 4 + i * stride
        if base + stride > len(raw):
            break
        port = struct.unpack_from(">H", raw, base + port_at)[0]
        owners[port] = struct.unpack_from("<I", raw, base + pid_at)[0]
    return owners
