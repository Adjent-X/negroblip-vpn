"""Cloudflare WARP WireGuard config generation, following lanrat/wireguard-warp-generator."""

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import store

API_URL = "https://api.cloudflareclient.com/v0a737/reg"
CONFIG = store.CONFIG / "warp.conf"
PORTS = "80, 443, 19302, 8080, 8443, 3478-3480"


def _wg(*args, data=None):
    if os.name == "nt":
        from .win import net, paths

        exe = paths.wireguard_dir() / "wg.exe"
        if not exe.is_file():
            raise RuntimeError("WARP needs wireguard-tools.")
        result = net.run([exe, *args], timeout=10, input=data)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "wg failed")
        return result.stdout.strip()
    try:
        result = subprocess.run(["wg", *args], input=data, capture_output=True, text=True, timeout=10)
    except FileNotFoundError:
        raise RuntimeError("WARP needs wireguard-tools.") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("wg took too long to respond.") from None
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "wg failed")
    return result.stdout.strip()


def generate():
    private = _wg("genkey")
    public = _wg("pubkey", data=private + "\n")
    payload = {
        "key": public,
        "install_id": "",
        "warp_enabled": True,
        "tos": time.strftime("%Y-%m-%dT%H:%M:%S.000+00:00", time.gmtime()),
        "type": "Linux",
        "locale": "en_US",
    }
    request = urllib.request.Request(
        API_URL, data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "curl/8.14.1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read(1_000_000))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise RuntimeError("Cloudflare WARP is rate limiting new registrations.") from None
        raise RuntimeError(f"Cloudflare WARP refused registration (HTTP {exc.code}).") from None
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Could not reach Cloudflare WARP: {getattr(exc, 'reason', exc)}") from None
    try:
        config = data.get("config") or {}
        peer = (config.get("peers") or [{}])[0]
        addresses = (config.get("interface") or {}).get("addresses") or {}
        endpoint = (peer.get("endpoint") or {}).get("host")
    except (AttributeError, TypeError, IndexError):
        raise RuntimeError("Cloudflare WARP returned an unexpected response.") from None
    if not peer.get("public_key") or not addresses.get("v4") or not endpoint:
        raise RuntimeError("Cloudflare WARP returned an incomplete config.")
    address = f"{addresses['v4']}/32"
    if addresses.get("v6"):
        address += f", {addresses['v6']}/128"
    return (
        "[Interface]\n"
        f"PrivateKey = {private}\n"
        f"Address = {address}\n"
        "MTU = 1280\n"
        "Table = off\n\n"
        "[Peer]\n"
        f"PublicKey = {peer['public_key']}\n"
        "AllowedIPs = 0.0.0.0/0, ::/0\n"
        f"Endpoint = {endpoint}\n"
        "PersistentKeepalive = 25\n"
    )


def valid(text):
    key = r"[A-Za-z0-9+/]{42,43}="
    return all(re.search(pattern, text, re.M) for pattern in (
        r"^\[Interface\]", r"^\[Peer\]", rf"^PrivateKey\s*=\s*{key}", rf"^PublicKey\s*=\s*{key}",
        r"^Address\s*=\s*\S+", r"^Endpoint\s*=\s*\S+:\d+",
    ))


def ensure_config(fresh=False):
    if not fresh:
        try:
            if valid(CONFIG.read_text()):
                return CONFIG
        except (OSError, ValueError):
            pass
    error = None
    for attempt in range(2):
        try:
            text = generate()
            break
        except RuntimeError as exc:
            error = exc
            if attempt == 0 and "rate limiting" not in str(exc) and "wireguard-tools" not in str(exc):
                time.sleep(2)
                continue
            raise
    else:
        raise error
    if not valid(text):
        raise RuntimeError("Cloudflare WARP returned an invalid config.")
    store.ensure_dirs()
    store._write(CONFIG, text)
    return CONFIG
