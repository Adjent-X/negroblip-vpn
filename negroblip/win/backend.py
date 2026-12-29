"""Windows implementation of the helper backend."""

import base64
import ctypes
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path

from . import ipc, net, paths
from .ipc import sig

HELPER_VERSION = 11
FILE_OPTIONS = {"ca", "cert", "key", "tls-auth", "tls-crypt", "tls-crypt-v2", "pkcs12", "crl-verify", "dh",
                "secret", "extra-certs", "auth-user-pass"}
_status_cache = {}


def helper_path():
    return str(paths.service_dir() / paths.HELPER_EXE)


def _b64(path, limit=1_000_000):
    path = Path(path)
    if path.stat().st_size > limit:
        raise RuntimeError(f"{path.name} is too large.")
    return base64.b64encode(path.read_bytes()).decode()


def user_sid():
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ipc.k32
    H, P = w.HANDLE, ctypes.c_void_p
    cur = sig(k32.GetCurrentProcess, H)
    open_tok = sig(adv.OpenProcessToken, w.BOOL, H, w.DWORD, ctypes.POINTER(H))
    info = sig(adv.GetTokenInformation, w.BOOL, H, ctypes.c_int, P, w.DWORD, ctypes.POINTER(w.DWORD))
    conv = sig(adv.ConvertSidToStringSidW, w.BOOL, P, ctypes.POINTER(w.LPWSTR))
    free = sig(k32.LocalFree, P, P)
    tok = H()
    if not open_tok(cur(), 0x0008, ctypes.byref(tok)):
        return ""
    try:
        buf = ctypes.create_string_buffer(256)
        size = w.DWORD()
        info(tok, 1, buf, 256, ctypes.byref(size))
        out = w.LPWSTR()
        if not conv(ctypes.c_void_p.from_buffer(buf).value, ctypes.byref(out)):
            return ""
        value = out.value
        free(ctypes.cast(out, P))
        return value
    finally:
        ipc.close(tok)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


class SHELLEXECUTEINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR),
                ("lpFile", w.LPCWSTR), ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR),
                ("nShow", ctypes.c_int), ("hInstApp", w.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD),
                ("hIcon", w.HANDLE), ("hProcess", w.HANDLE)]


def elevate(request, timeout=180):
    """Run one service request from an elevated copy of this app."""
    paths.user_dir().mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="negroblip-", suffix=".json", dir=str(paths.user_dir()))
    os.close(fd)
    job = Path(name)
    job.write_text(json.dumps({"request": request, "timeout": timeout}), encoding="utf-8")
    result = job.with_suffix(".out")
    args = ["--elevated", str(job)]
    if not getattr(sys, "frozen", False):
        args = ["-m", "negroblip.win.entry", *args]
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    execute = sig(shell.ShellExecuteExW, w.BOOL, ctypes.POINTER(SHELLEXECUTEINFO))
    wait = sig(ipc.k32.WaitForSingleObject, w.DWORD, w.HANDLE, w.DWORD)
    info = SHELLEXECUTEINFO()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x40 | 0x100
    info.lpVerb = "runas"
    info.lpFile = sys.executable
    info.lpParameters = subprocess.list2cmdline(args)
    info.lpDirectory = str(paths.bundle_dir())
    try:
        if is_admin():
            run_elevated_job(str(job))
            return _result(json.loads(result.read_text(encoding="utf-8")))
        if not execute(ctypes.byref(info)):
            if ctypes.get_last_error() == 1223:
                raise PermissionError("Authorization was cancelled.")
            raise PermissionError("Authorization failed.")
        try:
            if wait(info.hProcess, int(timeout * 1000)) != 0:
                raise TimeoutError("The VPN helper took too long to respond.")
        finally:
            ipc.close(info.hProcess)
        try:
            reply = json.loads(result.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise RuntimeError("The elevated VPN request did not finish.") from None
        return _result(reply)
    finally:
        job.unlink(missing_ok=True)
        result.unlink(missing_ok=True)


def run_elevated_job(name):
    job = Path(name)
    try:
        data = json.loads(job.read_text(encoding="utf-8"))
        request = data["request"]
        if request.get("cmd") == "fix" and "svc:NegroBlipVPN" in request.get("keys", []):
            net.run([paths.system32("sc.exe"), "config", paths.SERVICE_NAME, "start=", "auto"])
            net.run([paths.system32("sc.exe"), "start", paths.SERVICE_NAME])
            for _ in range(40):
                try:
                    ipc.call({"cmd": "version"}, 2)
                    break
                except OSError:
                    time.sleep(0.5)
        reply = ipc.call(request, data.get("timeout", 180))
    except Exception as exc:
        reply = {"code": 1, "err": str(exc)}
    job.with_suffix(".out").write_text(json.dumps(reply), encoding="utf-8")


def _result(reply):
    code = reply.get("code", 1)
    if code == 0:
        return reply.get("out", "")
    if code == 126:
        raise PermissionError(reply.get("err") or "Authorization failed.")
    raise RuntimeError(reply.get("err") or "The VPN helper failed.")


def _call(request, timeout=90):
    if not Path(helper_path()).is_file():
        raise FileNotFoundError("The VPN service is not installed. Reinstall NegroBlip VPN.")
    if paths.portable() and not _service_up():
        start_portable()
    try:
        reply = ipc.call(request, timeout)
    except TimeoutError:
        raise
    except OSError as exc:
        raise RuntimeError(f"The NegroBlip VPN service is not responding: {exc.strerror or exc}") from None
    if reply.get("code") == 126:
        return elevate({**request, "as": user_sid()}, timeout)
    return _result(reply)


def has_access():
    if not Path(helper_path()).is_file():
        return False
    try:
        return ipc.call({"cmd": "access"}, 5).get("out") == "1"
    except OSError:
        return False


def _service_up():
    try:
        ipc.call({"cmd": "version"}, 3)
        return True
    except OSError:
        return False


def start_portable():
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    execute = sig(shell.ShellExecuteExW, w.BOOL, ctypes.POINTER(SHELLEXECUTEINFO))
    code_of = sig(ipc.k32.GetExitCodeProcess, w.BOOL, w.HANDLE, ctypes.POINTER(w.DWORD))
    info = SHELLEXECUTEINFO()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x40 | 0x100
    info.lpVerb = "runas"
    info.lpFile = helper_path()
    info.lpParameters = f"--portable {os.getpid()} {user_sid()}"
    info.lpDirectory = str(paths.service_dir())
    if not execute(ctypes.byref(info)):
        if ctypes.get_last_error() == 1223:
            raise PermissionError("Authorization was cancelled.")
        raise PermissionError("Authorization failed.")
    try:
        end = time.monotonic() + 300
        while time.monotonic() < end:
            if _service_up():
                return True
            code = w.DWORD()
            if code_of(info.hProcess, ctypes.byref(code)) and code.value != 259:
                raise RuntimeError("The portable VPN helper could not start.")
            time.sleep(0.5)
        raise TimeoutError("The portable VPN helper took too long to start.")
    finally:
        ipc.close(info.hProcess)


def grant_access():
    paths.user_dir().mkdir(parents=True, exist_ok=True)
    if not Path(helper_path()).is_file():
        raise FileNotFoundError("The VPN service is not installed. Reinstall NegroBlip VPN.")
    if paths.portable() and not _service_up():
        start_portable()
        return has_access()
    elevate({"cmd": "install-access", "sid": user_sid()})
    return has_access()


def revoke_access():
    _call({"cmd": "revoke-access"}, 60)


def helper_outdated():
    return False


def read_status():
    global _status_cache
    path = paths.state_dir() / "status.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _status_cache = data
            return data
    except FileNotFoundError:
        return {"state": "disconnected", "detail": "", "profile": "", "kind": "", "iface": "", "kill_switch": False}
    except (OSError, ValueError):
        pass
    return _status_cache or {"state": "disconnected", "detail": "Status unavailable", "profile": "", "kind": "",
                             "iface": "", "kill_switch": False}


def sidecars(profile):
    files = {}
    base = Path(profile).parent
    try:
        text = Path(profile).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return files
    for line in text.splitlines():
        lexer = shlex.shlex(line, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = "#;"
        try:
            tokens = list(lexer)
        except ValueError:
            continue
        if len(tokens) > 3 and tokens[0] in ("setenv", "setenv-safe") and tokens[1] == "opt":
            tokens = tokens[2:]
        if len(tokens) < 2:
            continue
        name = tokens[0].removeprefix("--")
        value = tokens[1]
        if name in FILE_OPTIONS and value not in ("[inline]", "none"):
            target = Path(value) if Path(value).is_absolute() else base / value
            try:
                if target.is_file():
                    files[value] = _b64(target)
            except (OSError, RuntimeError):
                pass
    return files


def _split(path):
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def connect(profile, kill_switch, split_path, auth_path, wan_check=True, attempt="", isolate=False):
    profile = Path(profile)
    _call({
        "cmd": "connect", "name": profile.name, "profile": _b64(profile), "files": sidecars(profile),
        "kill_switch": bool(kill_switch), "split": _split(split_path), "split_path": str(split_path or ""),
        "auth": _b64(auth_path, 4096) if auth_path else "", "wan_check": bool(wan_check), "attempt": attempt,
        "isolate": bool(isolate),
    }, 180)


def warp_up(config, owner):
    _call({"cmd": "warp-up", "config": _b64(config, 64_000), "owner": int(owner)}, 90)


def warp_problem():
    try:
        return (paths.state_dir() / "warp-error").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def warp_down():
    _call({"cmd": "warp-down"}, 20)


def set_isolation(enabled):
    _call({"cmd": "isolate", "on": bool(enabled)}, 30)


def cancel(attempt):
    _call({"cmd": "cancel", "attempt": attempt}, 30)


def disconnect():
    _call({"cmd": "disconnect"}, 40)


def set_kill_switch(enabled):
    _call({"cmd": "killswitch", "on": bool(enabled)}, 30)


def refresh_split(split_path):
    _call({"cmd": "refresh-split", "split": _split(split_path), "split_path": str(split_path or "")}, 30)


def run_helper(args, timeout=90):
    cmd = args[0]
    simple = {"disconnect": disconnect, "warp-down": warp_down, "revoke-access": revoke_access}
    if cmd in simple:
        return simple[cmd]()
    if cmd in ("isolate", "killswitch"):
        return _call({"cmd": cmd, "on": len(args) > 1 and args[1] == "1"}, timeout)
    if cmd == "version":
        return _call({"cmd": "version"}, timeout)
    raise RuntimeError(f"Unknown command {cmd}")


def iface_bytes(iface):
    return net.counters(iface) if iface else None


def iface_addresses(iface):
    return net.addresses(iface) if iface else []


def iface_exists(iface):
    return bool(iface) and net.exists(iface)
