"""Named-pipe messages between the app and the NegroBlip service."""

import ctypes
import json
import struct
import time
from ctypes import wintypes as w

from . import paths

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
H, P = w.HANDLE, ctypes.c_void_p
INVALID = H(-1).value
LIMIT = 16 * 1024 * 1024


def sig(fn, res, *args):
    fn.restype = res
    fn.argtypes = list(args)
    return fn


create_file = sig(k32.CreateFileW, H, w.LPCWSTR, w.DWORD, w.DWORD, P, w.DWORD, w.DWORD, H)
read_file = sig(k32.ReadFile, w.BOOL, H, P, w.DWORD, ctypes.POINTER(w.DWORD), P)
write_file = sig(k32.WriteFile, w.BOOL, H, P, w.DWORD, ctypes.POINTER(w.DWORD), P)
close = sig(k32.CloseHandle, w.BOOL, H)
wait_pipe = sig(k32.WaitNamedPipeW, w.BOOL, w.LPCWSTR, w.DWORD)
peek = sig(k32.PeekNamedPipe, w.BOOL, H, P, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.POINTER(w.DWORD),
           ctypes.POINTER(w.DWORD))


def read_exact(h, n):
    out = bytearray()
    buf = ctypes.create_string_buffer(min(n, 65536) or 1)
    got = w.DWORD()
    while len(out) < n:
        want = min(len(buf), n - len(out))
        if not read_file(h, buf, want, ctypes.byref(got), None) or not got.value:
            raise OSError("The connection to the VPN service closed.")
        out += buf.raw[:got.value]
    return bytes(out)


def write_all(h, data):
    view = memoryview(data)
    put = w.DWORD()
    while view:
        chunk = bytes(view[:65536])
        if not write_file(h, chunk, len(chunk), ctypes.byref(put), None):
            raise OSError("Could not write to the VPN service.")
        view = view[put.value:]


def send(h, obj):
    data = json.dumps(obj).encode()
    write_all(h, struct.pack("<I", len(data)) + data)


def recv(h):
    n = struct.unpack("<I", read_exact(h, 4))[0]
    if n > LIMIT:
        raise OSError("Message too large.")
    return json.loads(read_exact(h, n))


def available(h):
    count = w.DWORD()
    if not peek(h, None, 0, None, ctypes.byref(count), None):
        raise OSError("pipe closed")
    return count.value


CLIENT_ACCESS = 0x0012019B


def open_pipe(name, timeout=3.0, access=CLIENT_ACCESS):
    end = time.monotonic() + timeout
    while True:
        # SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION lets the service identify the caller.
        h = create_file(name, access, 0, None, 3, 0x00100000 | 0x00010000, None)
        if h and h != INVALID:
            return h
        err = ctypes.get_last_error()
        if err == 231 and time.monotonic() < end:
            wait_pipe(name, 500)
            continue
        if err == 2 and time.monotonic() < end - timeout + 0.3:
            time.sleep(0.1)
            continue
        raise ctypes.WinError(err)


def call(request, timeout=90):
    h = open_pipe(paths.PIPE_NAME)
    try:
        send(h, request)
        end = time.monotonic() + timeout
        while available(h) < 4:
            if time.monotonic() > end:
                raise TimeoutError("The VPN helper took too long to respond.")
            time.sleep(0.05)
        return recv(h)
    finally:
        close(h)
