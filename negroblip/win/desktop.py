"""Windows desktop integration: tray icon, notifications, autostart, single instance."""

import ctypes
import sys
import threading
import winreg
from ctypes import wintypes as w
from pathlib import Path

from . import paths
from .ipc import sig

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
H, P = w.HANDLE, ctypes.c_void_p
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("proc", WNDPROC), ("cls", ctypes.c_int), ("wnd", ctypes.c_int),
                ("inst", w.HINSTANCE), ("icon", w.HICON), ("cursor", H), ("brush", w.HBRUSH),
                ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
                ("uCallbackMessage", w.UINT), ("hIcon", w.HICON), ("szTip", ctypes.c_wchar * 128),
                ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", ctypes.c_wchar * 256),
                ("uVersion", w.UINT), ("szInfoTitle", ctypes.c_wchar * 64), ("dwInfoFlags", w.DWORD),
                ("guidItem", ctypes.c_ubyte * 16), ("hBalloonIcon", w.HICON)]


_register = sig(user32.RegisterClassW, w.ATOM, ctypes.POINTER(WNDCLASS))
_create = sig(user32.CreateWindowExW, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
              ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, P)
_defproc = sig(user32.DefWindowProcW, LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_getmsg = sig(user32.GetMessageW, w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
_translate = sig(user32.TranslateMessage, w.BOOL, ctypes.POINTER(w.MSG))
_dispatch = sig(user32.DispatchMessageW, LRESULT, ctypes.POINTER(w.MSG))
_post = sig(user32.PostMessageW, w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_regmsg = sig(user32.RegisterWindowMessageW, w.UINT, w.LPCWSTR)
_menu = sig(user32.CreatePopupMenu, w.HMENU)
_append = sig(user32.AppendMenuW, w.BOOL, w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR)
_track = sig(user32.TrackPopupMenu, w.BOOL, w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, P)
_destroy_menu = sig(user32.DestroyMenu, w.BOOL, w.HMENU)
_cursor = sig(user32.GetCursorPos, w.BOOL, ctypes.POINTER(w.POINT))
_foreground = sig(user32.SetForegroundWindow, w.BOOL, w.HWND)
_icon_from = sig(user32.CreateIconFromResourceEx, w.HICON, P, w.DWORD, w.BOOL, w.DWORD, ctypes.c_int,
                 ctypes.c_int, w.UINT)
_metrics = sig(user32.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
_notify = sig(shell32.Shell_NotifyIconW, w.BOOL, w.DWORD, ctypes.POINTER(NOTIFYICONDATA))
_module = sig(k32.GetModuleHandleW, w.HMODULE, w.LPCWSTR)
_mutex = sig(k32.CreateMutexW, H, P, w.BOOL, w.LPCWSTR)
_event = sig(k32.CreateEventW, H, P, w.BOOL, w.BOOL, w.LPCWSTR)
_set_event = sig(k32.SetEvent, w.BOOL, H)
_wait = sig(k32.WaitForSingleObject, w.DWORD, H, w.DWORD)
_add_font = sig(gdi32.AddFontResourceExW, ctypes.c_int, w.LPCWSTR, w.DWORD, P)

CALLBACK = 0x8001
REFRESH = 0x8002
SHOWMENU = 0x8003


def load_fonts():
    folder = paths.bundle_dir() / "fonts"
    fonts = list(folder.glob("*.ttf"))
    for font in fonts:
        _add_font(str(font), 0x10, None)
    for name in ("libfontconfig-1.dll", "fontconfig-1.dll"):
        lib_path = paths.bundle_dir() / name
        if lib_path.is_file():
            try:
                fc = ctypes.CDLL(str(lib_path))
                fc.FcConfigGetCurrent.restype = P
                fc.FcConfigAppFontAddDir.argtypes = [P, ctypes.c_char_p]
                fc.FcConfigAppFontAddDir(fc.FcConfigGetCurrent(), str(folder).encode("utf-8"))
            except (OSError, AttributeError):
                pass
            break


def set_app_id():
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID("NegroBlip.VPN")
    except (OSError, AttributeError):
        pass


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_autostart(enabled):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, "NegroBlipVPN", 0, winreg.REG_SZ, f'"{sys.executable}" --background')
        else:
            try:
                winreg.DeleteValue(key, "NegroBlipVPN")
            except FileNotFoundError:
                pass


class Instance:
    def __init__(self, mutex, event):
        self.mutex, self.event = mutex, event

    def listen(self, callback):
        def loop():
            while _wait(self.event, 0xFFFFFFFF) == 0:
                callback()
        threading.Thread(target=loop, daemon=True).start()


def single_instance(background):
    event = _event(None, False, False, "Local\\NegroBlipVPN.Show")
    mutex = _mutex(None, False, "Local\\NegroBlipVPN.Instance")
    if ctypes.get_last_error() == 183:
        if not background:
            _set_event(event)
        return None
    return Instance(mutex, event)


def _load_icon(path):
    path = Path(path)
    size = _metrics(49) or 16
    stem = path.stem.rsplit("-", 1)[0]
    for candidate in (16, 24, 32, 48, 64):
        if candidate >= size and (path.parent / f"{stem}-{candidate}.png").exists():
            path = path.parent / f"{stem}-{candidate}.png"
            break
    data = path.read_bytes()
    buf = ctypes.create_string_buffer(data, len(data))
    return _icon_from(buf, len(data), True, 0x00030000, size, size, 0)


class Tray:
    """Notification-area icon that mirrors the Linux StatusNotifier interface."""

    def __init__(self, app, icon, items, actions, idle):
        self.app, self.items, self.actions, self.idle = app, items, actions, idle
        self.icon = str(icon)
        self.icons = {}
        self.tip = "NegroBlip VPN"
        self.pending = []
        self.ready = threading.Event()
        self.ok = False
        self.hwnd = None
        threading.Thread(target=self._run, daemon=True).start()
        self.ready.wait(5)
        if not self.ok:
            raise OSError("Could not create the tray icon.")

    def _hicon(self):
        if self.icon not in self.icons:
            self.icons[self.icon] = _load_icon(self.icon)
        return self.icons[self.icon]

    def _data(self, flags):
        d = NOTIFYICONDATA()
        d.cbSize = ctypes.sizeof(d)
        d.hWnd = self.hwnd
        d.uID = 1
        d.uFlags = flags
        d.uCallbackMessage = CALLBACK
        d.hIcon = self._hicon()
        d.szTip = self.tip[:127]
        return d

    def _add(self):
        return bool(_notify(0, ctypes.byref(self._data(0x1 | 0x2 | 0x4))))

    def _run(self):
        self._proc = WNDPROC(self._wndproc)
        inst = _module(None)
        cls = WNDCLASS(proc=self._proc, inst=inst, name="NegroBlipTray")
        _register(ctypes.byref(cls))
        self.created = _regmsg("TaskbarCreated")
        self.hwnd = _create(0, "NegroBlipTray", "NegroBlip", 0, 0, 0, 0, 0, None, None, inst, None)
        self.ok = bool(self.hwnd) and self._add()
        self.ready.set()
        if not self.ok:
            return
        msg = w.MSG()
        while _getmsg(ctypes.byref(msg), None, 0, 0) > 0:
            _translate(ctypes.byref(msg))
            _dispatch(ctypes.byref(msg))

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            if msg == CALLBACK:
                event = lp & 0xFFFF
                if event == 0x0202:
                    self.idle(self.app.toggle_window)
                elif event == 0x0208:
                    self.idle(self.app.toggle_connection)
                elif event == 0x0205:
                    self.idle(self._prepare_menu)
                return 0
            if msg == REFRESH:
                _notify(1, ctypes.byref(self._data(0x2 | 0x4)))
                return 0
            if msg == SHOWMENU:
                self._show_menu()
                return 0
            if msg == self.created:
                self._add()
                return 0
        except Exception:
            pass
        return _defproc(hwnd, msg, wp, lp)

    def _prepare_menu(self):
        self.pending = self.items()
        _post(self.hwnd, SHOWMENU, 0, 0)

    def _show_menu(self):
        menu = _menu()
        for ident, props in self.pending:
            if props.get("type") == "separator":
                _append(menu, 0x800, 0, None)
            else:
                _append(menu, 0 if props.get("enabled", True) else 0x1, ident, props.get("label", ""))
        pt = w.POINT()
        _cursor(ctypes.byref(pt))
        _foreground(self.hwnd)
        choice = _track(menu, 0x100 | 0x2, pt.x, pt.y, 0, self.hwnd, None)
        _post(self.hwnd, 0, 0, 0)
        _destroy_menu(menu)
        action = self.actions.get(choice)
        if action:
            self.idle(action)

    def set_icon(self, path):
        if self.icon != str(path):
            self.icon = str(path)
            _post(self.hwnd, REFRESH, 0, 0)

    def NewToolTip(self):
        from .. import backend

        status = backend.read_status()
        tip = status.get("state", "disconnected").title()
        if getattr(self.app, "_net_state", "online") != "online":
            tip = f"{tip} · {self.app._net_title}"
        if status.get("profile"):
            tip = f"{tip} · {self.app._display_name(status['profile'])}"
        self.tip = f"NegroBlip VPN\n{tip}"
        _post(self.hwnd, REFRESH, 0, 0)

    def notify(self, body):
        d = self._data(0x10)
        d.szInfo = body[:255]
        d.szInfoTitle = "NegroBlip VPN"
        d.dwInfoFlags = 0x4 | 0x20
        d.hBalloonIcon = self._hicon()
        _notify(1, ctypes.byref(d))

    def remove(self):
        if self.hwnd:
            _notify(2, ctypes.byref(self._data(0)))
