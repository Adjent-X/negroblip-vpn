"""Discord / Vesktop rich presence over the local IPC socket."""

import json
import os
import socket
import struct
import threading
import time
import uuid
from pathlib import Path

from . import store

# Discord requires a registered application ID; the displayed name is overridden per activity.
DEFAULT_APP_ID = "1108588077900898414"
APP_NAME = "NegroBlip VPN"
EMOJI = "https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/{}.png"
ICONS = {"connected": "1f512", "connecting": "23f3", "blocked": "1f6e1", "offline": "1f4f5", "idle": "1f513"}


def sockets():
    if os.name == "nt":
        from .win.pipe import discord_pipes

        yield from discord_pipes()
        return
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    folders = [runtime, runtime / "app" / "com.discordapp.Discord", runtime / "app" / "dev.vencord.Vesktop",
               runtime / "snap.discord", Path("/tmp")]
    folders += sorted((runtime / ".flatpak").glob("*/xdg-run"))
    for folder in folders:
        for index in range(10):
            path = folder / f"discord-ipc-{index}"
            if path.exists():
                yield path


def _clip(text):
    text = " ".join(str(text).split())
    if len(text) < 2:
        text += "  "
    return text[:128]


def build(state, server="", location="", kind="", since=0, warp=False, offline=False):
    icon = ICONS["idle"]
    if state == "connected":
        icon = ICONS["connected"]
        details = f"Connected to {server}" if server else "Connected"
        extra = [part for part in (location, kind, "WARP" if warp else "") if part]
        status = " · ".join(extra) or "Tunnel active"
    elif state == "connecting":
        icon = ICONS["connecting"]
        details = f"Connecting to {server}" if server else "Connecting"
        status = "Verifying the tunnel"
    elif state == "blocked":
        icon = ICONS["blocked"]
        details = "Kill switch active"
        status = "Traffic is blocked"
    elif offline:
        icon = ICONS["offline"]
        details = "Waiting for internet"
        status = "Home network is offline"
    else:
        details = "Disconnected"
        status = f"Ready: {server}" if server else "No server selected"
    activity = {
        "name": APP_NAME,
        "type": 0,
        "details": _clip(details),
        "state": _clip(status),
        "assets": {"large_image": EMOJI.format(icon), "large_text": APP_NAME},
    }
    if state == "connected" and since:
        activity["timestamps"] = {"start": int(since)}
    return activity


class Presence:
    def __init__(self):
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._wanted = None
        self._app_id = DEFAULT_APP_ID
        self._stopped = False
        self._sock = None
        self.status = "Off"
        threading.Thread(target=self._run, daemon=True).start()

    def update(self, activity, app_id=""):
        app_id = app_id if str(app_id).isdigit() else DEFAULT_APP_ID
        with self._lock:
            if activity == self._wanted and app_id == self._app_id:
                return
            self._wanted = activity
            self._app_id = app_id
        self._wake.set()

    def stop(self):
        self._stopped = True
        self._wake.set()
        sock = self._sock
        if sock is not None:
            try:
                self._send(sock, 1, {"cmd": "SET_ACTIVITY", "nonce": uuid.uuid4().hex,
                                     "args": {"pid": os.getpid(), "activity": None}})
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    @staticmethod
    def _send(sock, op, payload):
        data = json.dumps(payload).encode()
        sock.sendall(struct.pack("<II", op, len(data)) + data)

    @staticmethod
    def _read(sock, size):
        data = b""
        while len(data) < size:
            chunk = sock.recv(size - len(data))
            if not chunk:
                raise ConnectionError("Discord closed the connection")
            data += chunk
        return data

    def _recv(self, sock):
        op, size = struct.unpack("<II", self._read(sock, 8))
        if size > 1_000_000:
            raise ConnectionError("Unexpected Discord reply")
        return op, json.loads(self._read(sock, size))

    def _connect(self, app_id):
        error = "Discord is not running"
        for path in sockets():
            if os.name == "nt":
                from .win.pipe import PipeSocket

                sock = PipeSocket()
            else:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(8)
            try:
                sock.connect(str(path))
                self._send(sock, 0, {"v": 1, "client_id": app_id})
                op, reply = self._recv(sock)
                if op == 1 and reply.get("evt") == "READY":
                    return sock
                error = reply.get("message") or "Discord refused the connection"
            except (OSError, ValueError) as exc:
                error = str(exc) or error
            sock.close()
        raise ConnectionError(error)

    def _set(self, sock, activity):
        nonce = uuid.uuid4().hex
        self._send(sock, 1, {"cmd": "SET_ACTIVITY", "nonce": nonce, "args": {"pid": os.getpid(), "activity": activity}})
        while True:
            op, reply = self._recv(sock)
            if op == 2:
                raise ConnectionError(reply.get("message") or "Discord closed the connection")
            if op == 3:
                self._send(sock, 4, reply)
                continue
            if reply.get("nonce") == nonce:
                if reply.get("evt") == "ERROR":
                    raise ValueError((reply.get("data") or {}).get("message") or "Discord rejected the activity")
                return

    def _close(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None

    def _run(self):
        sent, sent_at, current_id, retry_at, last_error = None, 0.0, "", 0.0, ""
        while not self._stopped:
            with self._lock:
                wanted, app_id = self._wanted, self._app_id
            now = time.time()
            try:
                if self._sock is not None and (wanted is None or app_id != current_id):
                    try:
                        self._set(self._sock, None)
                    finally:
                        self._close()
                    sent = None
                if wanted is None:
                    self.status = "Off"
                    retry_at = 0.0
                elif self._sock is None:
                    if now >= retry_at:
                        self._sock = self._connect(app_id)
                        current_id, sent = app_id, None
                        store.log_event("Discord rich presence connected")
                if self._sock is not None and wanted is not None and wanted != sent and now - sent_at >= 5:
                    self._set(self._sock, wanted)
                    sent, sent_at = wanted, now
                    self.status = "Showing in Discord"
                    last_error = ""
                elif self._sock is not None:
                    self._sock.settimeout(0)
                    try:
                        if self._sock.recv(1, socket.MSG_PEEK) == b"":
                            raise ConnectionError("Discord closed the connection")
                    except BlockingIOError:
                        pass
                    finally:
                        self._sock.settimeout(8)
            except Exception as exc:
                self._close()
                sent = None
                retry_at = time.time() + 15
                self.status = f"Waiting: {exc}"
                if str(exc) != last_error:
                    last_error = str(exc)
                    store.log_event(f"Discord rich presence unavailable: {exc}")
            self._wake.wait(1)
            self._wake.clear()
