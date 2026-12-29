import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

HELPERS = (
    "/usr/local/libexec/negroblip-helper",
)
STATUS_PATHS = (
    Path("/run/negroblip/status.json"),
)


ACCESS_ACTION = "local.negroblip.helper"
ACCESS_POLICY = Path("/usr/share/polkit-1/actions/local.negroblip.policy")
BUNDLED_HELPER = Path(__file__).resolve().parent.parent / "helper" / "negroblip-helper"


def has_access():
    if not ACCESS_POLICY.exists() or not Path(HELPERS[0]).is_file():
        return False
    try:
        result = subprocess.run(
            ["pkcheck", "--action-id", ACCESS_ACTION, "--process", str(os.getpid())],
            check=False, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def grant_access():
    helper = BUNDLED_HELPER if BUNDLED_HELPER.is_file() else Path(HELPERS[0])
    _run_privileged(["pkexec", str(helper), "install-access"], 180)
    for _ in range(10):
        if has_access():
            return True
        time.sleep(0.3)
    return False


def revoke_access():
    run_helper(["revoke-access"], timeout=60)


def helper_path():
    for candidate in HELPERS:
        if Path(candidate).is_file():
            return candidate
    return HELPERS[0]


def read_status():
    for status in STATUS_PATHS:
        if not status.exists():
            continue
        try:
            data = json.loads(status.read_text())
            if isinstance(data, dict):
                return data
            raise ValueError("bad status")
        except (OSError, ValueError):
            return {"state": "disconnected", "detail": "Status unavailable", "profile": "", "kind": "", "iface": "", "kill_switch": False}
    return {"state": "disconnected", "detail": "", "profile": "", "kind": "", "iface": "", "kill_switch": False}


def _run_privileged(command, timeout):
    # Files instead of pipes: the helper's background watcher can inherit its output streams.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        except FileNotFoundError:
            raise RuntimeError(f"{command[0]} is not installed.") from None
        except OSError as exc:
            raise RuntimeError(f"Could not start {command[0]}: {exc.strerror or exc}") from None
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
            raise TimeoutError("The VPN helper took too long to respond.") from None
        out.seek(0)
        err.seek(0)
        stdout = out.read().decode(errors="replace")
        stderr = err.read().decode(errors="replace")
    if code == 126:
        raise PermissionError("Authorization was cancelled.")
    if code == 127 and ("Not authorized" in stderr or "not authorized" in stderr or "No such file" in stderr or not stderr):
        if "No such file" in stderr or "Cannot run program" in stderr:
            raise FileNotFoundError("The VPN helper is not installed. Allow VPN access in Settings.")
        raise PermissionError((stderr or "Authorization failed").strip())
    if code != 0:
        raise RuntimeError((stderr or stdout or "Authorization failed").strip())
    return stdout


def run_helper(args, timeout=90):
    if not Path(helper_path()).is_file():
        raise FileNotFoundError("The VPN helper is not installed. Allow VPN access in Settings.")
    return _run_privileged(["pkexec", helper_path(), *args], timeout)


def helper_outdated():
    try:
        return Path(helper_path()).read_bytes() != BUNDLED_HELPER.read_bytes()
    except OSError:
        return False


def connect(profile, kill_switch, split_path, auth_path, wan_check=True, attempt="", isolate=False):
    run_helper([
        "connect",
        profile,
        "1" if kill_switch else "0",
        split_path or "-",
        auth_path or "-",
        "1" if wan_check else "0",
        attempt or "-",
        "1" if isolate else "0",
    ], timeout=180)


def warp_up(config, owner):
    run_helper(["warp-up", config, str(owner)], timeout=90)


def warp_problem():
    try:
        return Path("/run/negroblip/warp-error").read_text().strip()
    except OSError:
        return ""


def warp_down():
    run_helper(["warp-down"], timeout=20)


def set_isolation(enabled):
    run_helper(["isolate", "1" if enabled else "0"], timeout=30)


def cancel(attempt):
    run_helper(["cancel", attempt], timeout=30)


def disconnect():
    run_helper(["disconnect"], timeout=40)


def set_kill_switch(enabled):
    run_helper(["killswitch", "1" if enabled else "0"], timeout=30)


def refresh_split(split_path):
    run_helper(["refresh-split", split_path], timeout=30)


def iface_bytes(iface):
    if not iface:
        return None
    base = Path("/sys/class/net") / iface / "statistics"
    try:
        return (
            int((base / "rx_bytes").read_text().strip()),
            int((base / "tx_bytes").read_text().strip()),
        )
    except (OSError, ValueError):
        return None


def iface_addresses(iface):
    if not iface:
        return []
    try:
        text = Path("/proc/net/if_inet6").read_text()
    except OSError:
        text = ""
    found = []
    try:
        result = subprocess.run(
            ["ip", "-br", "addr", "show", "dev", iface],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return found
    parts = result.stdout.split()
    if len(parts) > 2:
        found.extend(parts[2:])
    elif text:
        pass
    return found


def iface_exists(iface):
    return bool(iface) and Path("/sys/class/net", iface).exists()


if os.name == "nt":
    from .win import backend as _win

    for _name in ("has_access", "grant_access", "revoke_access", "helper_path", "read_status", "run_helper",
                  "helper_outdated", "connect", "warp_up", "warp_problem", "warp_down", "set_isolation", "cancel",
                  "disconnect", "set_kill_switch", "refresh_split", "iface_bytes", "iface_addresses",
                  "iface_exists"):
        globals()[_name] = getattr(_win, _name)


if os.name != "nt" and (Path(__file__).resolve().parent.parent / "portable").is_file():
    import socket as _socket

    _PORTABLE_SOCK = Path(f"/run/negroblip/portable-{os.getuid()}.sock")
    _session = None

    def has_access():
        return _session is not None and _session.poll() is None and _PORTABLE_SOCK.exists()

    def grant_access():
        global _session
        if has_access():
            return True
        config = Path(__file__).resolve().parent.parent / "userdata"
        config.mkdir(mode=0o700, exist_ok=True)
        try:
            _session = subprocess.Popen(["pkexec", "/usr/bin/python3", str(BUNDLED_HELPER), "portable-session",
                                         str(config), str(os.getpid())],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as exc:
            raise RuntimeError(f"Could not start pkexec: {exc.strerror or exc}") from None
        line = _session.stdout.readline()
        if line.strip() == b"ready":
            return True
        code = _session.wait()
        err = _session.stderr.read().decode(errors="replace").strip()
        _session = None
        if code == 126:
            raise PermissionError("Authorization was cancelled.")
        raise RuntimeError(err or "Could not start the portable VPN helper.")

    def revoke_access():
        pass

    def helper_path():
        return str(BUNDLED_HELPER)

    def helper_outdated():
        return False

    def run_helper(args, timeout=90):
        if not has_access():
            grant_access()
        with _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            try:
                sock.connect(str(_PORTABLE_SOCK))
                sock.sendall(json.dumps([str(a) for a in args]).encode() + b"\n")
                data = b""
                while not data.endswith(b"\n"):
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    data += chunk
            except _socket.timeout:
                raise TimeoutError("The VPN helper took too long to respond.") from None
            except OSError as exc:
                raise RuntimeError(f"The portable VPN helper stopped responding: {exc}") from None
        try:
            reply = json.loads(data)
        except ValueError:
            raise RuntimeError("The portable VPN helper stopped responding.") from None
        if reply.get("code"):
            raise RuntimeError((reply.get("err") or reply.get("out") or "The VPN helper failed.").strip())
        return reply.get("out", "")
