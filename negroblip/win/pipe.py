"""Socket-like wrapper around a Windows named pipe for Discord IPC."""

import ctypes
import os
import socket
import time
from ctypes import wintypes as w

from . import ipc


def discord_pipes():
    try:
        names = set(os.listdir("\\\\.\\pipe\\"))
    except OSError:
        names = {f"discord-ipc-{i}" for i in range(10)}
    for i in range(10):
        if f"discord-ipc-{i}" in names:
            yield f"\\\\.\\pipe\\discord-ipc-{i}"


class PipeSocket:
    def __init__(self):
        self.h = None
        self.timeout = None

    def settimeout(self, value):
        self.timeout = value

    def connect(self, name):
        self.h = ipc.open_pipe(name, 0.5, 0xC0000000)

    def sendall(self, data):
        if not self.h:
            raise ConnectionError("closed")
        ipc.write_all(self.h, data)

    def recv(self, size, flags=0):
        if not self.h:
            raise ConnectionError("closed")
        end = None if self.timeout is None else time.monotonic() + self.timeout
        while True:
            try:
                ready = ipc.available(self.h)
            except OSError:
                return b""
            if ready:
                break
            if self.timeout == 0:
                raise BlockingIOError()
            if end is not None and time.monotonic() > end:
                raise socket.timeout("timed out")
            time.sleep(0.01)
        if flags & socket.MSG_PEEK:
            return b"x"
        buf = ctypes.create_string_buffer(min(size, ready))
        got = w.DWORD()
        if not ipc.read_file(self.h, buf, len(buf), ctypes.byref(got), None):
            return b""
        return buf.raw[:got.value]

    def close(self):
        if self.h:
            ipc.close(self.h)
            self.h = None
