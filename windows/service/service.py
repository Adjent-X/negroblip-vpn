"""NegroBlip VPN Windows service."""

import ctypes
import json
import os
import re
import sys
import threading
import traceback
from ctypes import wintypes as w
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import procs
from negroblip.win import ipc, net, paths
from negroblip.win.ipc import sig

k32, adv = procs.k32, procs.adv
H, P = w.HANDLE, ctypes.c_void_p
HELPER_VERSION = 11
ACCESS = paths.state_dir() / "private" / "access.json"


class SA(ctypes.Structure):
    _fields_ = [("len", w.DWORD), ("sd", P), ("inherit", w.BOOL)]


class SERVICE_STATUS(ctypes.Structure):
    _fields_ = [(n, w.DWORD) for n in ("type", "state", "accepted", "exit", "specific", "check", "hint")]


MAIN = ctypes.WINFUNCTYPE(None, w.DWORD, ctypes.POINTER(w.LPWSTR))
HANDLER = ctypes.WINFUNCTYPE(w.DWORD, w.DWORD, w.DWORD, P, P)


class TABLE(ctypes.Structure):
    _fields_ = [("name", w.LPWSTR), ("proc", MAIN)]


_sddl = sig(adv.ConvertStringSecurityDescriptorToSecurityDescriptorW, w.BOOL, w.LPCWSTR, w.DWORD,
            ctypes.POINTER(P), P)
_pipe = sig(k32.CreateNamedPipeW, H, w.LPCWSTR, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD,
            ctypes.POINTER(SA))
_connect = sig(k32.ConnectNamedPipe, w.BOOL, H, P)
_disconnect = sig(k32.DisconnectNamedPipe, w.BOOL, H)
_flush = sig(k32.FlushFileBuffers, w.BOOL, H)
_impersonate = sig(adv.ImpersonateNamedPipeClient, w.BOOL, H)
_revert = sig(adv.RevertToSelf, w.BOOL)
_thread_token = sig(adv.OpenThreadToken, w.BOOL, H, w.DWORD, w.BOOL, ctypes.POINTER(H))
_cur_thread = sig(k32.GetCurrentThread, H)
_client_pid = sig(k32.GetNamedPipeClientProcessId, w.BOOL, H, ctypes.POINTER(w.ULONG))
_dispatch = sig(adv.StartServiceCtrlDispatcherW, w.BOOL, ctypes.POINTER(TABLE))
_register = sig(adv.RegisterServiceCtrlHandlerExW, H, w.LPCWSTR, HANDLER, P)
_set_status = sig(adv.SetServiceStatus, w.BOOL, H, ctypes.POINTER(SERVICE_STATUS))


def prepare_state():
    state = paths.state_dir()
    private = state / "private"
    icacls = paths.system32("icacls.exe")
    if state.exists() and (state.is_symlink() or os.path.isjunction(state)):
        os.rmdir(state)
    state.mkdir(parents=True, exist_ok=True)
    net.run([icacls, state, "/setowner", "*S-1-5-18", "/T", "/C"])
    net.run([icacls, state, "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F",
             "*S-1-5-32-545:(OI)(CI)RX"])
    private.mkdir(exist_ok=True)
    net.run([icacls, private, "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"])


def access_users():
    try:
        return [s for s in json.loads(ACCESS.read_text()) if re.fullmatch(r"S-1-[0-9-]+", s)]
    except (OSError, ValueError, TypeError):
        return []


def save_access(users):
    ACCESS.write_text(json.dumps(sorted(set(users))))


def caller(h):
    if not _impersonate(h):
        return "", False
    token = H()
    try:
        if not _thread_token(_cur_thread(), 0x0008, True, ctypes.byref(token)):
            return "", False
        try:
            return procs.token_sid(token), procs.token_elevated(token)
        finally:
            procs.close(token)
    finally:
        _revert()


class Server:
    def __init__(self, engine):
        self.e = engine
        sd = P()
        # SYSTEM and Administrators control the pipe; interactive users may connect and are checked per request.
        sddl = f"D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;0x{ipc.CLIENT_ACCESS:x};;;IU)"
        if not _sddl(sddl, 1, ctypes.byref(sd), None):
            raise ctypes.WinError(ctypes.get_last_error())
        self.sa = SA(ctypes.sizeof(SA), sd, False)
        self.stop = threading.Event()

    def serve(self):
        first = True
        while not self.stop.is_set():
            flags = 3 | (0x00080000 if first else 0)
            h = _pipe(paths.PIPE_NAME, flags, 0x8, 255, 65536, 65536, 0, ctypes.byref(self.sa))
            if h == ipc.INVALID:
                raise ctypes.WinError(ctypes.get_last_error())
            first = False
            if _connect(h, None) or ctypes.get_last_error() == 535:
                threading.Thread(target=self.handle, args=(h,), daemon=True).start()
            else:
                ipc.close(h)

    def handle(self, h):
        import engine
        try:
            req = ipc.recv(h)
            sid, elevated = caller(h)
            pid = w.ULONG()
            _client_pid(h, ctypes.byref(pid))
            try:
                out = self.run(req, sid, elevated, pid.value)
                reply = {"code": 0, "out": out or ""}
            except engine.Failure as exc:
                reply = {"code": exc.code, "err": str(exc)}
            except Exception as exc:
                engine.log(traceback.format_exc())
                reply = {"code": 1, "err": str(exc) or exc.__class__.__name__}
            ipc.send(h, reply)
            _flush(h)
        except (OSError, ValueError):
            pass
        finally:
            _disconnect(h)
            ipc.close(h)

    def run(self, req, sid, elevated, pid):
        import engine
        import fixes
        e = self.e
        cmd = req.get("cmd")
        allowed = bool(sid) and sid in access_users()
        if cmd == "access":
            return "1" if allowed else "0"
        if cmd == "version":
            return str(HELPER_VERSION)
        if cmd == "install-access":
            if not elevated:
                raise engine.Failure("Administrator approval is required.", 126)
            target = str(req.get("sid") or "")
            if not re.fullmatch(r"S-1-[0-9-]+", target):
                raise engine.Failure("Invalid user.")
            save_access([*access_users(), target])
            return ""
        if cmd == "fix":
            if not elevated:
                raise engine.Failure("Administrator approval is required.", 126)
            return fixes.apply(req.get("keys") or [])
        if not (allowed or elevated):
            raise engine.Failure("Authorization required.", 126)
        user = sid
        if elevated and re.fullmatch(r"S-1-[0-9-]+", str(req.get("as") or "")):
            user = req["as"]
        if cmd == "revoke-access":
            save_access([s for s in access_users() if s != user])
        elif cmd == "status":
            return json.dumps(e.read_status())
        elif cmd == "cancel":
            token = str(req.get("attempt") or "")
            if re.fullmatch(r"[A-Za-z0-9]{8,64}", token):
                e.cancelled = token
        elif cmd == "connect":
            if not e.lock.acquire(blocking=False):
                raise engine.Failure("Another connection attempt is already running.")
            try:
                e.connect(req, user)
            finally:
                e.lock.release()
        elif cmd == "disconnect":
            with e.lock:
                e.disconnect()
        elif cmd == "isolate":
            with e.lock:
                st = e.read_status()
                if req.get("on"):
                    if st.get("state") == "connected":
                        e.write_status(isolate=e.enable_isolation(st.get("subnets") or []))
                else:
                    e.disable_isolation()
                    e.write_status(isolate=False)
        elif cmd == "killswitch":
            with e.lock:
                st = e.read_status()
                if req.get("on"):
                    if st.get("state") != "connected":
                        raise engine.Failure("Connect before enabling the kill switch.")
                    if st.get("wan_target"):
                        e.ensure_dns()
                    e.enable_kill_switch(st.get("endpoints") or [])
                    e.write_status(kill_switch=True)
                else:
                    e.disable_kill_switch()
                    e.write_status(kill_switch=False)
        elif cmd == "refresh-split":
            with e.lock:
                if e.read_status().get("state") == "connected":
                    try:
                        e.apply_split(req.get("split"), user)
                    except engine.Failure:
                        e.write_status(split_path="")
                        raise
                    e.refresh_kill_switch()
                    e.write_status(split_path=str(req.get("split_path") or ""))
        elif cmd == "warp-up":
            with e.warp_lock:
                e.warp_up(req, user)
        elif cmd == "warp-down":
            e.warp_down()
            engine.WARP_ERROR.unlink(missing_ok=True)
        elif cmd == "debug" and elevated:
            r = e.router
            return json.dumps({"moved": r.moved if r else 0, "relayed": r.relayed if r else 0,
                               "error": r.error if r else ""})
        else:
            raise engine.Failure(f"Unknown command {cmd}")
        return ""


def main():
    handle = [None]
    done = threading.Event()
    holder = {}

    def report(state, accepted=0, code=0, hint=0):
        st = SERVICE_STATUS(0x10, state, accepted, code, 0, 0, hint)
        _set_status(handle[0], ctypes.byref(st))

    @HANDLER
    def handler(ctrl, _ev, _data, _ctx):
        if ctrl in (1, 5):
            report(3, hint=20000)
            done.set()
        return 0

    @MAIN
    def service_main(_argc, _argv):
        handle[0] = _register(paths.SERVICE_NAME, handler, None)
        report(2, hint=30000)
        try:
            prepare_state()
            import engine
            e = engine.Engine()
            holder["e"] = e
            srv = Server(e)
            threading.Thread(target=srv.serve, daemon=True).start()
            report(4, 0x1 | 0x4)
            done.wait()
            with e.lock:
                e.disconnect()
            report(1)
        except BaseException:
            try:
                (paths.state_dir() / "service-crash.log").write_text(traceback.format_exc())
            except OSError:
                pass
            report(1, code=1064)

    table = (TABLE * 2)(TABLE(paths.SERVICE_NAME, service_main), TABLE(None, MAIN()))
    if not _dispatch(table):
        print("This program runs as the NegroBlip VPN service.", file=sys.stderr)
        return 1
    return 0


def portable(owner, sid):
    """Run the helper for one portable client session."""
    import fixes
    started = procs.started(owner)
    if not started or not re.fullmatch(r"S-1-[0-9-]+", sid):
        return 1
    prepare_state()
    import engine
    fixes.ensure_drivers()
    e = engine.Engine()
    previous = access_users()
    save_access([*previous, sid])
    srv = Server(e)
    threading.Thread(target=srv.serve, daemon=True).start()
    try:
        while procs.started(owner) == started:
            time.sleep(1)
    finally:
        with e.lock:
            e.disconnect()
        save_access(previous)
        fixes.restore()
    os._exit(0)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--portable":
        import time
        try:
            sys.exit(portable(int(sys.argv[2]), sys.argv[3]))
        except Exception:
            (paths.state_dir() / "service-crash.log").write_text(traceback.format_exc())
            sys.exit(1)
    if sys.argv[1:] == ["--setup"]:
        import nbsetup
        sys.exit(nbsetup.run())
    if sys.argv[1:] == ["--uninstall"]:
        import fixes
        fixes.restore()
        sys.exit(0)
    sys.exit(main())
