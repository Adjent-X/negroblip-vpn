import ctypes
import math
import os
import signal
import secrets
import sys
import threading
import time
from collections import deque
from pathlib import Path

import cairo
WINDOWS = os.name == "nt"
if WINDOWS:
    from .win import desktop, dbus_stub as dbus
else:
    import dbus
    import dbus.mainloop.glib
    import dbus.service
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, PangoCairo

from . import apps, backend, geo, messages, network, preflight, presence, splash, store, warp

APP_DIR = Path(__file__).resolve().parent.parent
if WINDOWS:
    from .win import paths as _win_paths

    APP_DIR = _win_paths.bundle_dir()
ICON_DIR = APP_DIR / "data" / "icons"
ICON = ICON_DIR / "negroblip-64.png"
ICON_CONNECTED = ICON_DIR / "negroblip-live-64.png"
ICON_BLOCKED = ICON_DIR / "negroblip-blocked-64.png"
AUTOSTART = Path.home() / ".config" / "autostart" / "negroblip.desktop"
WINDOW_TITLE = "NegroBlip VPN Client (BetaSlop)"
WINDOW_WIDTH = 430
DOCK_CLASS = "Negroblip"
DOCK_CLASS_LIVE = "NegroblipLive"
DOCK_LIVE_DESKTOP = Path.home() / ".local/share/applications/negroblip-live.desktop"
SNI_PATH = "/StatusNotifierItem"
WATCHER = "org.kde.StatusNotifierWatcher"

CSS = b"""
window.negroblip, .negroblip-root, dialog.negroblip-dialog {
  background-color: #070707;
  color: #fff5f5;
  font-family: Quicksand, Lato, sans-serif;
}
.sidebar { background-color: #120606; }
.brand {
  font-family: Quicksand, Lato, sans-serif;
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 1px;
}
.eyebrow { color: #ff3b3b; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
.muted { color: #c9a0a0; }
.hero {
  padding: 2px 10px 10px 10px;
}
.status-off { color: #f0d0d0; font-size: 18px; font-weight: 700; }
.status-on { color: #ff3b3b; font-size: 18px; font-weight: 700; }
.status-bad { color: #ff8a8a; font-size: 18px; font-weight: 700; }
.status-wait { color: #ffb0b0; font-size: 18px; font-weight: 700; }
.connect {
  background-image: linear-gradient(90deg, #b00000, #ff2a2a);
  color: #ffffff;
  border: none;
  border-radius: 18px;
  padding: 7px 16px;
  font-weight: 700;
}
.connect:hover { background-image: linear-gradient(90deg, #d00000, #ff4d4d); }
.connect-stop {
  background-image: linear-gradient(90deg, #3a1212, #5a1c1c);
  color: #ffffff;
  border: none;
  border-radius: 18px;
  padding: 7px 16px;
  font-weight: 700;
}
.side-btn {
  background-color: #2a0c0c;
  color: #fff5f5;
  border: none;
  border-radius: 10px;
  padding: 5px 8px;
}
.side-btn:hover { background-color: #441414; }
.chip {
  background-color: #2a0c0c;
  color: #ffd6d6;
  border-radius: 999px;
  padding: 2px 8px;
}
.profile-row { padding: 5px 8px; border-radius: 10px; }
.profile-row:selected { background-color: #4a1212; }
.accent-line { background-image: linear-gradient(90deg, #ff1a1a, #ffffff); border-radius: 2px; }
.stat-card {
  background-color: #140808;
  border-radius: 12px;
  padding: 8px 10px;
}
.stat-value { font-size: 13px; font-weight: 700; }
.stat-key { color: #c9a0a0; font-size: 12px; }
.down { color: #ff4d4d; font-weight: 700; }
.up { color: #ffffff; font-weight: 700; }
list, listbox, scrolledwindow { background-color: transparent; }
.server-btn {
  background-color: #2a0c0c;
  color: #fff5f5;
  border: none;
  border-radius: 10px;
  padding: 6px 10px;
  font-weight: 700;
}
.server-btn:hover { background-color: #441414; }
.negroblip-live, .negroblip-live .negroblip-root, dialog.negroblip-live {
  background-color: #050805;
  color: #f4fff6;
}
.negroblip-live .eyebrow { color: #3dff6a; }
.negroblip-live .muted { color: #9dccab; }
.negroblip-live .status-off, .negroblip-live .status-on { color: #3dff6a; }
.negroblip-live .connect { background-image: linear-gradient(90deg, #0d6a28, #1ab048); }
.negroblip-live .connect:hover { background-image: linear-gradient(90deg, #128034, #22c858); }
.negroblip-live .connect-stop { background-image: linear-gradient(90deg, #0d3a18, #1a8a38); }
.negroblip-live .side-btn, .negroblip-live .server-btn, .negroblip-live .chip { background-color: #0c2412; color: #eaffef; }
.negroblip-live .side-btn:hover, .negroblip-live .server-btn:hover { background-color: #164a24; }
.negroblip-live .chip { color: #c8ffd4; }
.negroblip-live .profile-row:selected { background-color: #124a22; }
.negroblip-live .accent-line { background-image: linear-gradient(90deg, #1aff4a, #ffffff); }
.negroblip-live .stat-card { background-color: #08140c; }
.negroblip-live .stat-key { color: #9dccab; }
.negroblip-live .down { color: #3dff6a; }
.negroblip-live .up { color: #ffffff; }
.icon-btn {
  background-color: #2a0c0c;
  background-image: none;
  color: #fff5f5;
  border: none;
  border-radius: 999px;
  min-width: 30px;
  min-height: 30px;
  padding: 0;
  font-weight: 700;
}
.icon-btn:hover { background-color: #441414; }
.negroblip-live .icon-btn { background-color: #0c2412; color: #eaffef; }
.negroblip-live .icon-btn:hover { background-color: #164a24; }
.location-pill {
  background-color: #140808;
  background-image: none;
  border: 1px solid rgba(255, 60, 60, 0.18);
  border-radius: 12px;
  padding: 6px 10px;
  box-shadow: none;
  color: #fff5f5;
}
.location-pill:hover { background-color: #220c0c; border-color: rgba(255, 60, 60, 0.4); }
.negroblip-live .location-pill { background-color: #08140c; border-color: rgba(60, 255, 110, 0.2); color: #eaffef; }
.negroblip-live .location-pill:hover { background-color: #0c2412; border-color: rgba(60, 255, 110, 0.45); }
.history-combo button, .history-spin {
  background-color: #2a0c0c;
  background-image: none;
  color: #ffd6d6;
  border: none;
  border-radius: 10px;
  box-shadow: none;
}
.history-combo arrow, .history-spin button { color: #ffd6d6; background-image: none; background-color: transparent; border: none; box-shadow: none; }
.negroblip-live .history-combo button, .negroblip-live .history-spin { background-color: #0c2412; color: #c8ffd4; }
.negroblip-live .history-combo arrow, .negroblip-live .history-spin button { color: #c8ffd4; }
.asn-chip {
  background-color: #2a0c0c;
  color: #ffd6d6;
  border-radius: 999px;
  padding: 2px 8px;
  font-size: 11px;
}
.negroblip-live .asn-chip { background-color: #0c2412; color: #c8ffd4; }
.location-name { font-size: 13px; font-weight: 700; }
.location-sub { font-size: 11px; }
.range-btn {
  background-color: #2a0c0c;
  background-image: none;
  color: #ffd6d6;
  border: none;
  border-radius: 999px;
  padding: 3px 10px;
  box-shadow: none;
}
.range-btn:checked { background-image: linear-gradient(90deg, #b00000, #ff2a2a); color: #ffffff; }
.negroblip-live .range-btn { background-color: #0c2412; color: #c8ffd4; }
.negroblip-live .range-btn:checked { background-image: linear-gradient(90deg, #0d6a28, #1ab048); color: #ffffff; }
.history-card { margin-bottom: 6px; }
headerbar.settings-header {
  background-image: linear-gradient(90deg, #2a0808, #0c0404);
  background-color: #120404;
  color: #fff5f5;
  border: none;
  border-bottom: 2px solid #ff2a2a;
  box-shadow: none;
  min-height: 40px;
  padding: 4px 10px;
}
headerbar.settings-header .title { font-weight: 700; }
headerbar.settings-header button.titlebutton {
  background-image: none; background-color: transparent; border: none; box-shadow: none; color: #ffd6d6;
}
headerbar.settings-header button.titlebutton:hover { background-color: rgba(255, 60, 60, 0.3); }
.negroblip-live headerbar.settings-header { background-image: linear-gradient(90deg, #0c2c14, #040c06); color: #eaffef; border-bottom-color: #1aff4a; }
.negroblip-live headerbar.settings-header button.titlebutton { color: #c8ffd4; }
.settings-nav { background-color: #100505; padding: 10px 8px; border-right: 1px solid rgba(255, 60, 60, 0.15); }
.negroblip-live .settings-nav { background-color: #07110a; border-right-color: rgba(60, 255, 110, 0.15); }
.nav-btn {
  background-color: transparent; background-image: none; color: #e8c8c8; border: none; box-shadow: none;
  border-radius: 10px; padding: 8px 10px; font-weight: 600;
}
.nav-btn:hover { background-color: rgba(255, 60, 60, 0.12); }
.nav-btn:checked { background-image: linear-gradient(90deg, #b00000, #ff2a2a); color: #ffffff; }
.negroblip-live .nav-btn { color: #c8ffd4; }
.negroblip-live .nav-btn:hover { background-color: rgba(60, 255, 110, 0.12); }
.negroblip-live .nav-btn:checked { background-image: linear-gradient(90deg, #0d6a28, #1ab048); color: #ffffff; }
.page-title { font-size: 20px; font-weight: 700; }
.form-group { background-color: #140808; border: 1px solid rgba(255, 60, 60, 0.14); border-radius: 12px; padding: 4px 12px; }
.negroblip-live .form-group { background-color: #08140c; border-color: rgba(60, 255, 110, 0.15); }
.form-row { padding: 9px 0; }
.form-row:disabled label { opacity: 0.45; }
.form-sep { background-color: rgba(255, 255, 255, 0.07); min-height: 1px; }
.group-title { font-size: 11px; font-weight: 700; letter-spacing: 1px; color: #ff5a5a; margin-top: 6px; }
.negroblip-live .group-title { color: #3dff6a; }
.settings-footer { padding: 10px 16px; border-top: 1px solid rgba(255, 60, 60, 0.15); background-color: #0c0404; }
.negroblip-live .settings-footer { background-color: #050c07; border-top-color: rgba(60, 255, 110, 0.15); }
.themed-chooser, .themed-chooser treeview, .themed-chooser list, .themed-chooser placessidebar, .themed-chooser .view {
  background-color: #100505; color: #fff5f5;
}
.themed-chooser row:selected, .themed-chooser treeview:selected { background-color: #8a1414; color: #ffffff; }
.themed-chooser entry, .themed-chooser button { background-image: none; background-color: #2a0c0c; color: #ffd6d6; border-color: rgba(255, 60, 60, 0.25); box-shadow: none; }
.negroblip-live .themed-chooser, .negroblip-live .themed-chooser treeview, .negroblip-live .themed-chooser list,
.negroblip-live .themed-chooser placessidebar, .negroblip-live .themed-chooser .view { background-color: #07110a; color: #eaffef; }
.negroblip-live .themed-chooser row:selected, .negroblip-live .themed-chooser treeview:selected { background-color: #146a2c; color: #ffffff; }
.negroblip-live .themed-chooser entry, .negroblip-live .themed-chooser button { background-color: #0c2412; color: #c8ffd4; border-color: rgba(60, 255, 110, 0.25); }
dialog.negroblip-dialog decoration { border-radius: 10px 10px 0 0; }
.net-banner {
  background-color: #2a2208; border: 1px solid rgba(255, 200, 60, 0.45); border-radius: 10px; padding: 8px 10px;
}
.net-banner label { color: #ffe7a0; }
.net-banner .net-title { font-weight: 700; color: #ffd24a; }
.negroblip-live .chip.chip-bad, .chip.chip-bad { color: #ffcf5a; }
.form-switch { background: none; border: none; box-shadow: none; padding: 0; min-width: 0; min-height: 0; }
list.server-list row { background-color: transparent; border-radius: 10px; margin-bottom: 4px; color: inherit; }
list.server-list row:hover { background-color: rgba(255, 60, 60, 0.1); }
list.server-list row:selected { background-color: #4a1212; color: #ffffff; }
.negroblip-live list.server-list row:selected { background-color: #124a22; color: #ffffff; }
checkbutton.form-check check { background-image: none; background-color: #2a0c0c; border: 1px solid rgba(255, 60, 60, 0.4); border-radius: 4px; color: #ffffff; box-shadow: none; }
checkbutton.form-check check:checked { background-color: #e01e1e; }
.negroblip-live checkbutton.form-check check { background-color: #0c2412; border-color: rgba(60, 255, 110, 0.4); }
.negroblip-live checkbutton.form-check check:checked { background-color: #1ab048; }
.alias-chip {
  background-color: rgba(255, 40, 40, 0.14);
  border: 1px solid rgba(255, 60, 60, 0.35);
  color: #ffe0e0;
  border-radius: 999px;
  padding: 2px 12px;
  font-size: 12px;
  font-weight: 700;
}
.negroblip-live .alias-chip { color: #d8ffe0; background-color: rgba(40, 255, 100, 0.12); border-color: rgba(60, 255, 110, 0.35); }
.row-btn {
  background-color: transparent;
  background-image: none;
  color: #ffd6d6;
  border: none;
  border-radius: 8px;
  padding: 4px;
  min-width: 22px;
  min-height: 22px;
  box-shadow: none;
}
.row-btn:hover { background-color: rgba(255, 60, 60, 0.25); }
.negroblip-live .row-btn { color: #c8ffd4; }
.negroblip-live .row-btn:hover { background-color: rgba(60, 255, 110, 0.2); }
.editor-entry {
  background-color: #140808;
  background-image: none;
  color: #fff5f5;
  caret-color: #ff4d4d;
  border: 1px solid rgba(255, 60, 60, 0.25);
  border-radius: 8px;
  box-shadow: none;
  padding: 4px 8px;
}
.editor-view, .editor-view text {
  background-color: #100606;
  color: #f5e6e6;
  caret-color: #ff4d4d;
  font-family: "DejaVu Sans Mono", monospace;
  font-size: 12px;
}
.editor-frame { border: 1px solid rgba(255, 60, 60, 0.25); border-radius: 8px; }
.editor-view text selection, .editor-entry selection { background-color: #8a1414; color: #ffffff; }
.negroblip-live .editor-entry, .negroblip-live .editor-view, .negroblip-live .editor-view text { background-color: #08140c; color: #eaffef; caret-color: #3dff6a; border-color: rgba(60, 255, 110, 0.25); }
.negroblip-live .editor-frame { border-color: rgba(60, 255, 110, 0.25); }
.negroblip-live .editor-view text selection, .negroblip-live .editor-entry selection { background-color: #146a2c; color: #ffffff; }
.connect:disabled, .side-btn:disabled { opacity: 0.45; }
.editor-error { color: #ff8a8a; }
.editor-ok { color: #6ee08a; }
.history-chips flowboxchild { padding: 0; background: none; }
"""
if WINDOWS:
    CSS = CSS.replace(b'"DejaVu Sans Mono"', b'Consolas')


def apply_theme():
    Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
    if WINDOWS:
        font_map = PangoCairo.font_map_get_default()
        if hasattr(font_map, "add_font_file"):
            for font in (APP_DIR / "fonts").glob("*.ttf"):
                try:
                    font_map.add_font_file(str(font))
                except Exception as exc:
                    store.log_event(f"could not load font {font.name}: {exc}")
        Gtk.Settings.get_default().set_property("gtk-theme-name", "Adwaita")
        Gtk.Settings.get_default().set_property("gtk-icon-theme-name", "Adwaita")


def _date(fmt, stamp):
    if WINDOWS:
        fmt = fmt.replace("%-d", "%#d").replace("%-I", "%#I")
    return time.strftime(fmt, time.localtime(stamp))


def set_autostart(enabled):
    try:
        _set_autostart(enabled)
    except OSError as exc:
        store.log_event(f"could not update autostart: {exc}")


def _set_autostart(enabled):
    if WINDOWS:
        desktop.set_autostart(enabled)
        return
    AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
    old = Path.home() / ".config" / "autostart" / "umbren-vpn.desktop"
    if old.exists():
        old.unlink()
    if not enabled:
        if AUTOSTART.exists():
            AUTOSTART.unlink()
        return
    launcher = Path.home() / ".local/bin/negroblip"
    if store.PORTABLE:
        launcher = APP_DIR / "NegroBlip-VPN"
    elif not launcher.exists():
        launcher = Path(__file__).resolve().parent.parent / "negroblip-launch"
    AUTOSTART.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Negroblip\n"
        f'Exec="{launcher}" --background\n'
        "Icon=negroblip\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def ensure_live_dock_entry():
    if WINDOWS or store.PORTABLE:
        return
    launcher = Path.home() / ".local/bin/negroblip"
    if not launcher.exists():
        launcher = APP_DIR / "negroblip-launch"
    entry = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=NegroBlip VPN Client\n"
        f'Exec="{launcher}"\n'
        f"Icon={ICON_DIR / 'negroblip-live-64.png'}\n"
        f"StartupWMClass={DOCK_CLASS_LIVE}\n"
        "NoDisplay=true\n"
        "Terminal=false\n"
    )
    try:
        if DOCK_LIVE_DESKTOP.exists() and DOCK_LIVE_DESKTOP.read_text() == entry:
            return
        DOCK_LIVE_DESKTOP.parent.mkdir(parents=True, exist_ok=True)
        DOCK_LIVE_DESKTOP.write_text(entry)
    except OSError:
        pass


def set_window_class(window, name):
    gdk_window = window.get_window()
    if gdk_window is None or not hasattr(gdk_window, "get_xid"):
        return
    gdk_window.get_display().sync()
    try:
        x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        display = ctypes.c_void_p(x11.XOpenDisplay(None))
        if not display.value:
            return
        xid = ctypes.c_ulong(gdk_window.get_xid())
        hint = _XClassHint(name.lower().encode(), name.encode())
        x11.XSetClassHint(display, xid, ctypes.byref(hint))
        x11.XFlush(display)
        x11.XCloseDisplay(display)
    except OSError:
        pass


class _XClassHint(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]


MENU_PATH = "/MenuBar"


class TrayMenu(dbus.service.Object):
    def __init__(self, bus, app):
        super().__init__(bus, MENU_PATH)
        self.app = app
        self.revision = 1

    def _items(self):
        state = backend.read_status().get("state")
        connected = state in ("connected", "connecting", "blocked")
        warp_on = backend.iface_exists("nwarp0")
        offline = getattr(self.app, "_net_state", "online") != "online" and not connected
        busy = getattr(self.app, "_warp_busy", False)
        warp_label = "starting" if busy else ("on" if warp_on else "off")
        return [
            (1, {"label": "Show NegroBlip", "enabled": True, "visible": True}),
            (2, {"label": "Disconnect" if connected else ("Connect (offline)" if offline else "Connect"),
                 "enabled": not offline, "visible": True}),
            (3, {"label": f"WARP routing: {warp_label}" if state == "connected" else "WARP routing: connect first",
                 "enabled": state == "connected", "visible": True}),
            (4, {"type": "separator", "visible": True}),
            (5, {"label": "Quit NegroBlip", "enabled": True, "visible": True}),
        ]

    def _props(self, props):
        return dbus.Dictionary(props, signature="sv")

    @dbus.service.method("com.canonical.dbusmenu", in_signature="iias", out_signature="u(ia{sv}av)")
    def GetLayout(self, parent, _depth, _names):
        children = dbus.Array(
            [dbus.Struct((dbus.Int32(i), self._props(p), dbus.Array([], signature="v")), signature="ia{sv}av")
             for i, p in self._items()],
            signature="v",
        )
        if parent != 0:
            props = dict(self._items()).get(int(parent), {})
            return dbus.UInt32(self.revision), (dbus.Int32(parent), self._props(props), dbus.Array([], signature="v"))
        return dbus.UInt32(self.revision), (dbus.Int32(0), self._props({"children-display": "submenu"}), children)

    @dbus.service.method("com.canonical.dbusmenu", in_signature="aias", out_signature="a(ia{sv})")
    def GetGroupProperties(self, ids, _names):
        items = dict(self._items())
        return [(dbus.Int32(i), self._props(items[int(i)])) for i in (ids or items) if int(i) in items]

    @dbus.service.method("com.canonical.dbusmenu", in_signature="is", out_signature="v")
    def GetProperty(self, item, name):
        return dict(self._items()).get(int(item), {}).get(name, "")

    @dbus.service.method("com.canonical.dbusmenu", in_signature="isvu", out_signature="")
    def Event(self, item, event, _data, _stamp):
        if event != "clicked":
            return
        action = {1: self.app.show_window, 2: self.app.toggle_connection, 3: self.app.toggle_warp, 5: self.app.quit}.get(int(item))
        if action:
            GLib.idle_add(lambda: (action(), False)[1])

    @dbus.service.method("com.canonical.dbusmenu", in_signature="a(isvu)", out_signature="ai")
    def EventGroup(self, events):
        for item, event, data, stamp in events:
            self.Event(item, event, data, stamp)
        return []

    @dbus.service.method("com.canonical.dbusmenu", in_signature="i", out_signature="b")
    def AboutToShow(self, _item):
        self.revision += 1
        self.LayoutUpdated(self.revision, 0)
        return True

    @dbus.service.method("com.canonical.dbusmenu", in_signature="ai", out_signature="aiai")
    def AboutToShowGroup(self, ids):
        self.revision += 1
        return list(ids), []

    @dbus.service.signal("com.canonical.dbusmenu", signature="ui")
    def LayoutUpdated(self, revision, parent):
        pass

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v")
    def Get(self, iface, name):
        return self.GetAll(iface)[name]

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="s", out_signature="a{sv}")
    def GetAll(self, _iface):
        return {"Version": dbus.UInt32(3), "TextDirection": "ltr", "Status": "normal",
                "IconThemePath": dbus.Array([], signature="s")}


class StatusNotifier(dbus.service.Object):
    def __init__(self, bus, app):
        super().__init__(bus, SNI_PATH)
        self.app = app
        self.icon = str(ICON)

    def set_icon(self, path):
        if self.icon != str(path):
            self.icon = str(path)
            self.NewIcon()

    @dbus.service.method("org.kde.StatusNotifierItem", in_signature="ii", out_signature="")
    def Activate(self, _x, _y):
        GLib.idle_add(self.app.toggle_window)

    @dbus.service.method("org.kde.StatusNotifierItem", in_signature="ii", out_signature="")
    def SecondaryActivate(self, _x, _y):
        GLib.idle_add(self.app.toggle_connection)

    @dbus.service.method("org.kde.StatusNotifierItem", in_signature="ii", out_signature="")
    def ContextMenu(self, _x, _y):
        GLib.idle_add(self.app.show_window)

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v")
    def Get(self, _iface, name):
        return self.GetAll(_iface)[name]

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="s", out_signature="a{sv}")
    def GetAll(self, _iface):
        status = backend.read_status()
        title = "Negroblip"
        tip = status.get("state", "disconnected").title()
        if getattr(self.app, "_net_state", "online") != "online":
            tip = f"{tip} · {self.app._net_title}"
        if status.get("profile"):
            tip = f"{tip} · {self.app._display_name(status['profile'])}"
        return {
            "Category": "SystemServices",
            "Id": "negroblip",
            "Title": title,
            "Status": "Active",
            "WindowId": dbus.Int32(0),
            "IconName": self.icon,
            "ItemIsMenu": False,
            "Menu": dbus.ObjectPath(MENU_PATH),
            "ToolTip": dbus.Struct(("", dbus.Array([], signature="(iiay)"), title, tip), signature="sa(iiay)ss"),
        }

    @dbus.service.signal("org.kde.StatusNotifierItem", signature="")
    def NewIcon(self):
        pass

    @dbus.service.signal("org.kde.StatusNotifierItem", signature="")
    def NewToolTip(self):
        pass

    @dbus.service.signal("org.kde.StatusNotifierItem", signature="")
    def NewStatus(self, _status=None):
        pass


class BlurLabel(Gtk.Label):
    """A label that can smear its text so it can't be read."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.blurred = False
        self._cache = None

    def set_blurred(self, blurred):
        blurred = bool(blurred)
        if blurred != self.blurred:
            self.blurred = blurred
            self.queue_draw()

    def do_draw(self, cr):
        if not self.blurred:
            return Gtk.Label.do_draw(self, cr)
        width, height = self.get_allocated_width(), self.get_allocated_height()
        layout = self.get_layout()
        ox, oy = self.get_layout_offsets()
        alloc = self.get_allocation()
        ox, oy = ox - alloc.x, oy - alloc.y
        color = self.get_style_context().get_color(self.get_state_flags())
        key = (self.get_text(), width, height, ox, oy, layout.get_pixel_size(), color.to_string())
        if self._cache is None or self._cache[0] != key:
            self._cache = (key, self._render(layout, ox, oy, width, height, color))
        cr.set_source_surface(self._cache[1], -4, -4)
        cr.paint()
        return False

    def _render(self, layout, ox, oy, width, height, color):
        pad = 4
        w, h = max(1, width) + 2 * pad, max(1, height) + 2 * pad
        source = cairo.ImageSurface(cairo.FORMAT_A8, w, h)
        sc = cairo.Context(source)
        options = cairo.FontOptions()
        options.set_antialias(cairo.ANTIALIAS_GRAY)
        sc.set_font_options(options)
        sc.set_source_rgba(0, 0, 0, 1)
        sc.move_to(ox + pad, oy + pad)
        PangoCairo.show_layout(sc, layout)
        # Downscale and scale back up with smoothing for a cheap blur.
        for factor in (4, 2):
            small = cairo.ImageSurface(cairo.FORMAT_A8, max(1, w // factor), max(1, h // factor))
            sc = cairo.Context(small)
            sc.scale(small.get_width() / w, small.get_height() / h)
            sc.set_source_surface(source, 0, 0)
            sc.get_source().set_filter(cairo.FILTER_GOOD)
            sc.paint()
            target = cairo.ImageSurface(cairo.FORMAT_A8, w, h)
            tc = cairo.Context(target)
            tc.scale(w / small.get_width(), h / small.get_height())
            tc.set_source_surface(small, 0, 0)
            tc.get_source().set_filter(cairo.FILTER_BILINEAR)
            tc.paint()
            source = target
        full = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        fc = cairo.Context(full)
        Gdk.cairo_set_source_rgba(fc, color)
        for _ in range(3):
            fc.mask_surface(source, 0, 0)
        return full


class FlagBadge(Gtk.DrawingArea):
    _pixbufs = {}

    def __init__(self, width=24, height=16, code=""):
        super().__init__()
        self.code = code
        self.set_size_request(width, height)
        self.set_valign(Gtk.Align.CENTER)
        self.set_halign(Gtk.Align.CENTER)
        self.connect("draw", self._draw)

    def set_code(self, code):
        self.code = code or ""
        self.set_tooltip_text(self.code or None)
        self.queue_draw()

    def _pixbuf(self, width, height):
        path = geo.flag_path(self.code)
        if path is None or not path.exists():
            return None
        key = (self.code, width, height)
        if key not in self._pixbufs:
            try:
                self._pixbufs[key] = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), width, height, False)
            except GLib.Error:
                return None
        return self._pixbufs[key]

    def _draw(self, widget, cr):
        width, height = widget.get_allocated_width(), widget.get_allocated_height()
        radius = 3
        cr.new_sub_path()
        cr.arc(width - radius, radius, radius, -math.pi / 2, 0)
        cr.arc(width - radius, height - radius, radius, 0, math.pi / 2)
        cr.arc(radius, height - radius, radius, math.pi / 2, math.pi)
        cr.arc(radius, radius, radius, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.save()
        cr.clip_preserve()
        pixbuf = self._pixbuf(width, height) if self.code else None
        if pixbuf is not None:
            Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0, 0)
            cr.paint()
        else:
            cr.set_source_rgba(0.5, 0.5, 0.5, 0.35)
            cr.paint()
            text = self.code or "--"
            cr.select_font_face("Sans", 0, 1)
            cr.set_font_size(height * 0.5)
            extents = cr.text_extents(text)
            cr.set_source_rgba(1, 1, 1, 0.85)
            cr.move_to((width - extents.width) / 2 - extents.x_bearing, (height - extents.height) / 2 - extents.y_bearing)
            cr.show_text(text)
        cr.restore()
        cr.set_source_rgba(1, 1, 1, 0.18)
        cr.set_line_width(1)
        cr.stroke()
        return False


class FormSwitch(Gtk.ToggleButton):
    def __init__(self, active=False, accent=(0.88, 0.12, 0.12), off=(0.3, 0.14, 0.14)):
        super().__init__()
        self.accent, self.off = accent, off
        self.set_active(bool(active))
        self.set_relief(Gtk.ReliefStyle.NONE)
        self.get_style_context().add_class("form-switch")
        area = Gtk.DrawingArea()
        area.set_size_request(42, 24)
        area.connect("draw", self._draw)
        self.add(area)
        self.connect("toggled", lambda *_: area.queue_draw())

    def _draw(self, widget, cr):
        w, h = widget.get_allocated_width(), widget.get_allocated_height()
        on = self.get_active()
        if not self.is_sensitive():
            cr.push_group()
        r = h / 2
        cr.new_sub_path()
        cr.arc(r, r, r, math.pi / 2, 3 * math.pi / 2)
        cr.arc(w - r, r, r, -math.pi / 2, math.pi / 2)
        cr.close_path()
        cr.set_source_rgb(*(self.accent if on else self.off))
        cr.fill()
        cr.arc(w - r if on else r, r, r - 3, 0, math.tau)
        cr.set_source_rgb(1, 1, 1)
        cr.fill()
        if not self.is_sensitive():
            cr.pop_group_to_source()
            cr.paint_with_alpha(0.35)
        return False


class NegroblipApp:
    def __init__(self, background=False):
        self.settings = store.load_settings()
        self.split = store.load_split()
        apply_theme()
        self.profiles = []
        self.selected = None
        self.busy = False
        self.phase = 0.0
        self._draw_state = "disconnected"
        self.rates = deque(maxlen=60)
        self._last_counters = None
        self._connected_seen = 0
        self._net_state = "online"
        self._net_title = ""
        self._net_detail = ""
        self._net_busy = False
        self._net_next = 0
        self._net_misses = 0
        self._warp_lock = threading.Lock()
        self._warp_busy = False
        self._warp_error = ""
        self._warp_retry_at = 0
        self._warp_failures = 0
        self._warp_seen = False
        ensure_live_dock_entry()
        self._build_window()
        self._start_tray()
        self.refresh_profiles()
        GLib.timeout_add_seconds(1, self._tick)
        GLib.timeout_add_seconds(120, lambda: (self._guard(self._retry_servers), True)[1])
        self._check_network()
        GLib.timeout_add(40, self._pulse)
        if self.settings.get("launch_at_startup"):
            set_autostart(True)
        if background and getattr(self, "tray_ok", True):
            self.window.hide()
            GLib.timeout_add(500, lambda: self._startup(background))
        else:
            self.refresh_status()
            try:
                self.checks = preflight.Preflight(self.settings).start()
                self.splash = splash.Splash(self._after_splash, self._logo_pixbuf(32), checks=self.checks)
            except Exception as exc:
                store.log_event(f"startup loader failed: {exc}")
                self._after_splash()

    def _guard(self, func, *args):
        try:
            return func(*args)
        except Exception as exc:
            key = f"{getattr(func, '__name__', 'task')}: {exc!r}"
            if key != getattr(self, "_last_guard", None):
                self._last_guard = key
                store.log_event(f"internal error in {key}")
            return None

    def _tick(self):
        self._guard(self.refresh_status)
        return True

    def _check_network(self, force=False):
        now = time.time()
        if self._net_busy or (not force and now < self._net_next):
            return
        status = backend.read_status()
        active = self.busy or status.get("state") in ("connected", "connecting", "blocked")
        server = ""
        path = self.selected or self.settings.get("last_profile") or ""
        if path:
            server = (geo.server_info(path) or {}).get("ip", "")
        self._net_busy = True

        def work():
            try:
                result = network.check(active, server)
            except Exception as exc:
                store.log_event(f"network check failed: {exc}")
                result = ("online", "", "")
            GLib.idle_add(lambda: (self._guard(self._network_checked, result, force), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def _network_checked(self, result, forced=False):
        self._net_busy = False
        state, title, detail = result
        if state == "offline" and self._net_state == "online" and not forced and self._net_misses < 1:
            self._net_misses += 1
            self._net_next = time.time() + 2
            return
        self._net_misses = 0
        previous = self._net_state
        self._net_state, self._net_title, self._net_detail = state, title, detail
        self._net_next = time.time() + (20 if state == "online" else 4)
        if state != previous:
            store.log_event("network back online" if state == "online" else f"network unavailable: {title}")
            if state == "online":
                self._resolve_servers()
                if getattr(self, "_pending_auto", False):
                    self._pending_auto = False
                    GLib.timeout_add(1500, self._connect_last)
        self.refresh_status()

    def _apply_network(self, state):
        self._check_network()
        # Notice a pulled cable or dropped Wi-Fi right away.
        links = network.link_signature()
        if links != getattr(self, "_links", links):
            self._net_next = 0
            self._check_network()
        self._links = links
        offline = self._net_state != "online"
        live = state in ("connected", "connecting", "blocked") or self.busy
        stall = self._watch_tunnel(state)
        show = offline or stall
        if offline:
            self.net_title.set_text(self._net_title)
            self.net_detail.set_text(messages.LINK_LOST if live else self._net_detail)
        elif stall:
            self.net_title.set_text(messages.TUNNEL_STALL_TITLE)
            self.net_detail.set_text(messages.TUNNEL_STALL)
        checking = getattr(self, "_tunnel_busy", False) if stall and not offline else self._net_busy
        self.net_retry.set_visible((offline and not live) or (stall and not offline))
        self.net_retry.set_sensitive(not checking)
        self.net_retry.set_label("Checking" if checking else "Recheck")
        dim = offline and not live
        if show != self.net_banner.get_visible():
            self.net_banner.set_visible(show)
            self._layout_mode = None
        if dim != getattr(self, "_dimmed", None):
            self._dimmed = dim
            for widget in self._dim_widgets:
                widget.set_opacity(0.4 if dim else 1.0)
            self.gate.queue_draw()
        if not self.busy:
            self.connect_btn.set_sensitive(not dim)
            self.connect_btn.set_tooltip_text(self._net_detail if dim else None)
        if dim:
            self.status_label.set_text("Offline")
            self.detail_label.set_text("Waiting for your internet connection.")

    def _watch_tunnel(self, state):
        """Keep checking that the internet is reachable through a connected full tunnel."""
        status = getattr(self, "_status", {}) or {}
        iface = status.get("iface") or ""
        session = None
        if state == "connected" and iface and status.get("wan_target") and not self.busy:
            session = (iface, status.get("connected_at"))
        if session != getattr(self, "_tunnel_session", None):
            self._tunnel_session = session
            self._tunnel_misses = 0
            self._tunnel_poor = False
            self._tunnel_warned = False
            self._tunnel_next = time.time() + 2
        if session is None:
            return False
        if self._net_state != "online":
            self._tunnel_misses = 0
            self._tunnel_poor = False
            self._tunnel_next = time.time() + 3
            return False
        if not getattr(self, "_tunnel_busy", False) and time.time() >= self._tunnel_next:
            self._check_tunnel()
        return self._tunnel_poor

    def _check_tunnel(self):
        session = getattr(self, "_tunnel_session", None)
        if session is None or getattr(self, "_tunnel_busy", False):
            return
        self._tunnel_busy = True

        def work():
            try:
                result = network.tunnel_reaches_internet(session[0])
            except Exception as exc:
                store.log_event(f"tunnel check failed: {exc}")
                result = None
            GLib.idle_add(lambda: (self._guard(self._tunnel_checked, session, result), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def _tunnel_checked(self, session, result):
        self._tunnel_busy = False
        if session != getattr(self, "_tunnel_session", None):
            return
        if result is False:
            self._tunnel_misses += 1
        elif result:
            self._tunnel_misses = 0
        poor = self._tunnel_misses >= 2
        if poor != self._tunnel_poor:
            self._tunnel_poor = poor
            name = self._profile_name(self._active_profile_path())
            if poor:
                store.log_event(f"{name}: {messages.TUNNEL_STALL}")
                if not self._tunnel_warned:
                    self._tunnel_warned = True
                    self._toast(messages.TUNNEL_STALL)
                    GLib.idle_add(self._warn_tunnel, session)
            else:
                store.log_event(f"{name}: internet through the tunnel recovered")
        self._tunnel_next = time.time() + (4 if self._tunnel_misses else 15)
        self.refresh_status()

    def _warn_tunnel(self, session):
        if session == getattr(self, "_tunnel_session", None) and self._tunnel_poor and self.window.get_visible():
            self._error(messages.TUNNEL_STALL_BODY, messages.TUNNEL_STALL_TITLE)
        return False

    def _recheck_network(self):
        if getattr(self, "_tunnel_poor", False) and self._net_state == "online":
            self._check_tunnel()
            self.refresh_status()
        else:
            self._check_network(force=True)

    def _after_splash(self):
        self.splash = None
        self._layout_mode = None
        self.window.show_all()
        self.stats.hide()
        self.refresh_status()
        self.window.present()
        GLib.timeout_add(300, lambda: self._startup(False))

    def _startup(self, background):
        auto_connect = bool(self.settings.get("connect_on_launch") and self.settings.get("last_profile"))
        if (not background or auto_connect) and not self.settings.get("access_prompted") and not backend.has_access():
            self._ask_access()
        checks = getattr(self, "checks", None)
        if checks is not None and not background:
            self._report_checks(checks)
        if auto_connect:
            if self._net_busy or self._net_state != "online":
                self._pending_auto = True
                if self._net_busy and self._net_state == "online":
                    GLib.timeout_add(500, self._await_network)
            else:
                self._connect_last()
        return False

    def _await_network(self):
        if self._net_busy:
            return True
        if getattr(self, "_pending_auto", False) and self._net_state == "online":
            self._pending_auto = False
            self._connect_last()
        return False

    def _warp_wanted(self):
        return (bool(self.settings.get("warp_routing", True)) and not getattr(self, "_quitting", False)
                and backend.read_status().get("state") == "connected")

    def _start_warp(self):
        if self._warp_busy or not self._warp_wanted():
            return
        if not backend.has_access() or backend.helper_outdated():
            store.log_event("WARP routing waiting for an up-to-date helper")
            self._warp_error = "Update the VPN helper to use WARP routing."
            self._warp_retry_at = 0
            return
        self._warp_busy = True
        self._warp_error = ""
        self._warp_retry_at = 0
        session = backend.read_status().get("connected_at")

        skipped = []

        def current():
            ok = self._warp_wanted() and backend.read_status().get("connected_at") == session
            if not ok:
                skipped.append(True)
            return ok

        def work():
            error = ""
            with self._warp_lock:
                try:
                    if current():
                        reused = warp.CONFIG.exists()
                        config = warp.ensure_config()
                        try:
                            if current():
                                backend.warp_up(str(config), os.getpid())
                        except RuntimeError as exc:
                            text = str(exc)
                            if not (reused and current() and ("handshake" in text or "invalid" in text or "no traffic" in text)):
                                raise
                            store.log_event(f"WARP config rejected, registering a new one: {text}")
                            config = warp.ensure_config(fresh=True)
                            if current():
                                backend.warp_up(str(config), os.getpid())
                        if not current():
                            backend.warp_down()
                        else:
                            store.log_event("WARP routing enabled")
                except Exception as exc:
                    error = str(exc) or "WARP routing failed."
                    store.log_event(f"WARP routing failed: {error}")
                    if backend.iface_exists("nwarp0"):
                        try:
                            backend.warp_down()
                        except Exception:
                            pass
            GLib.idle_add(lambda: (self._guard(self._warp_done, error, session, bool(skipped)), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def _warp_done(self, error, session, skipped=False):
        self._warp_busy = False
        status = backend.read_status()
        if status.get("state") == "connected" and (skipped or status.get("connected_at") != session):
            self._start_warp()
            return
        if error and self._warp_wanted():
            self._warp_failed(error, messages.WARP_FAILED)
        elif not error:
            self._warp_seen = backend.iface_exists("nwarp0")
            if self._warp_seen:
                self._warp_failures = 0
            elif self._warp_wanted():
                self._warp_failed(backend.warp_problem() or "WARP stopped right after starting.", messages.WARP_FAILED)

    def _warp_failed(self, error, note):
        self._warp_error = error
        self._warp_seen = False
        self._warp_failures += 1
        if self._warp_failures == 1:
            self._toast(note)
        if "only run when" in error or "wireguard-tools" in error or self._warp_failures > 4:
            self._warp_retry_at = 0
        else:
            self._warp_retry_at = time.time() + min(300, 20 * 2 ** (self._warp_failures - 1))

    def _set_server_ip_hidden(self, hidden):
        if hidden != getattr(self, "_hide_server_ip", False):
            self._hide_server_ip = hidden
            self._refresh_location()

    def _watch_warp(self, state):
        if state != "connected":
            self.warp_badge.hide()
            self._set_server_ip_hidden(False)
            return
        up = backend.iface_exists("nwarp0")
        wanted = bool(self.settings.get("warp_routing", True))
        if wanted and not self._warp_busy and not self.busy:
            if self._warp_seen and not up:
                problem = backend.warp_problem() or "WARP stopped."
                store.log_event(f"WARP routing dropped: {problem}")
                self._warp_failed(problem, messages.WARP_DROPPED)
            elif not up and self._warp_retry_at and time.time() >= self._warp_retry_at:
                self._start_warp()
        style = self.warp_badge.get_style_context()
        style.remove_class("chip-bad")
        tip = ""
        if not wanted:
            text = "WARP off"
        elif self._warp_busy:
            text = "WARP starting"
        elif up:
            text = "WARP on"
            tip = f"TCP/UDP {warp.PORTS} go through WARP."
        elif self._warp_error:
            text = "WARP retrying" if self._warp_retry_at else "WARP unavailable"
            tip = f"{self._warp_error}\nTraffic is staying on your VPN server."
            style.add_class("chip-bad")
        else:
            text = "WARP off"
        self._set_server_ip_hidden(text == "WARP on")
        self.warp_badge.set_text(text)
        self.warp_badge.set_tooltip_text(tip or None)
        self.warp_badge.show()

    def _stop_warp(self, wait=False):
        self._warp_retry_at = 0
        self._warp_error = ""
        self._warp_seen = False
        self._warp_failures = 0
        if not backend.iface_exists("nwarp0"):
            return

        def work():
            try:
                backend.warp_down()
                store.log_event("WARP routing disabled")
            except Exception as exc:
                store.log_event(f"WARP routing cleanup failed: {exc}")

        if wait:
            work()
        else:
            threading.Thread(target=work, daemon=True).start()

    def toggle_warp(self):
        if backend.read_status().get("state") != "connected":
            return
        enabled = not (backend.iface_exists("nwarp0") or self._warp_busy)
        self.settings["warp_routing"] = enabled
        store.save_settings(self.settings)
        self._warp_failures = 0
        if enabled:
            self._start_warp()
        else:
            self._stop_warp()

    def quit(self, *_args):
        if getattr(self, "_quitting", False):
            return
        self._quitting = True
        self.window.hide()
        if WINDOWS and getattr(self, "sni", None) is not None:
            self.sni.remove()
        if getattr(self, "_attempt_active", False) and getattr(self, "_attempt_id", ""):
            self._cancel_event.set()
            try:
                backend.cancel(self._attempt_id)
            except Exception:
                pass
        if getattr(self, "_presence", None) is not None:
            self._presence.stop()
        self._stop_warp(wait=True)
        store.clear_auth()
        for window in Gtk.Window.list_toplevels():
            if isinstance(window, Gtk.Dialog):
                window.response(Gtk.ResponseType.CANCEL)
        GLib.idle_add(lambda: (Gtk.main_quit(), False)[1])
        threading.Timer(2, os._exit, (0,)).start()

    def _report_checks(self, checks):
        if not checks.done.is_set():
            GLib.timeout_add(300, lambda: (self._report_checks(checks), False)[1])
            return
        ignored = set(self.settings.get("ignored_checks") or [])
        offered = set(self.settings.get("offered_optimizations") or [])
        issues = [i for i in checks.issues if i["key"] not in ignored]
        if self._net_state != "online":
            issues = [i for i in issues if i["key"] not in ("offline", "dns", "mtu-unknown")]
        if self.settings.get("access_prompted"):
            issues = [i for i in issues if i["key"] != "helper"]
        problems = [i for i in issues if i["level"] != "tip"]
        fresh = [i for i in issues if i["level"] == "tip" and i["fix"] and i["fix"] != "helper" and i["key"] not in offered]
        for issue in problems:
            store.log_event(f"startup check: {issue['title']}")
        if problems or fresh:
            if fresh:
                self.settings["offered_optimizations"] = sorted(offered | {i["key"] for i in fresh})
                store.save_settings(self.settings)
            self.open_system_check(issues, startup=True, mtu=checks.mtu)

    def open_system_check(self, issues=None, startup=False, parent=None, mtu=None, force=False):
        if issues is None:
            self._run_check_wait(parent, force=force, title="System check", text="Checking this computer...")
            return
        dialog, box = self._themed_dialog("System check", 460)
        if parent is not None:
            dialog.set_transient_for(parent)
        heading = Gtk.Label(xalign=0)
        title = messages.CHECK_HEADING if any(i["level"] != "tip" for i in issues) else "System check"
        heading.set_markup(f'<span font_family="Quicksand" weight="bold" size="large">{GLib.markup_escape_text(title)}</span>')
        box.pack_start(heading, False, False, 0)
        intro = Gtk.Label(
            label="NegroBlip checked this computer and found the following." if issues
            else "Everything NegroBlip needs is installed and working.",
            xalign=0,
        )
        intro.set_line_wrap(True)
        intro.get_style_context().add_class("muted")
        box.pack_start(intro, False, False, 0)

        mtu_card = Gtk.Box(spacing=10)
        mtu_card.get_style_context().add_class("stat-card")
        mtu_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        if mtu:
            wan = mtu["mtu"]
            mtu_title = f"Tested WAN MTU: {wan}"
            mtu_detail = (f"Suggested tunnel MTU: WireGuard {preflight.tunnel_mtu('WireGuard', wan)} · "
                          f"OpenVPN {preflight.tunnel_mtu('OpenVPN', wan)}")
        else:
            mtu_title = "Tested WAN MTU: --"
            mtu_detail = "The WAN MTU could not be measured."
        title_label = Gtk.Label(label=mtu_title, xalign=0)
        title_label.get_style_context().add_class("stat-value")
        detail_label = Gtk.Label(label=mtu_detail, xalign=0)
        detail_label.set_line_wrap(True)
        detail_label.get_style_context().add_class("stat-key")
        mtu_text.pack_start(title_label, False, False, 0)
        mtu_text.pack_start(detail_label, False, False, 0)
        mtu_card.pack_start(mtu_text, True, True, 0)
        retest = self._dialog_button("Retest", lambda: dialog.response(1))
        retest.set_valign(Gtk.Align.CENTER)
        mtu_card.pack_end(retest, False, False, 0)
        box.pack_start(mtu_card, False, False, 0)

        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        picks = []
        for issue in issues:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            card.get_style_context().add_class("stat-card")
            tag = {"error": "Required", "warning": "Recommended", "tip": "Optional"}[issue["level"]]
            text = f"{issue['title']}  ·  {tag}"
            if issue["fix"]:
                pick = Gtk.CheckButton(label=text)
                pick.get_style_context().add_class("form-check")
                pick.set_active(issue["level"] != "tip")
                picks.append((pick, issue))
                card.pack_start(pick, False, False, 0)
                label = pick.get_child()
            else:
                label = Gtk.Label(label=text, xalign=0)
                card.pack_start(label, False, False, 0)
            label.set_line_wrap(True)
            label.set_xalign(0)
            label.get_style_context().add_class("stat-value")
            detail = Gtk.Label(label=issue["detail"], xalign=0)
            detail.set_line_wrap(True)
            detail.set_max_width_chars(52)
            detail.get_style_context().add_class("stat-key")
            card.pack_start(detail, False, False, 0)
            listing.pack_start(card, False, False, 0)
        if issues:
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_propagate_natural_height(True)
            scroll.set_max_content_height(380)
            scroll.add(listing)
            box.pack_start(scroll, True, True, 0)
        optimizations = [i["fix"] for p, i in picks if i["fix"].startswith(("sysctl:", "mtu:"))]
        if optimizations:
            auto_btn = self._dialog_button(
                f"Auto-apply all optimizations ({len(optimizations)})", lambda: dialog.response(2), True
            )
            box.pack_start(auto_btn, False, False, 0)
        if picks:
            note = Gtk.Label(label=("System-wide changes ask for administrator approval." if WINDOWS else "System-wide changes ask for your system password.") + " MTU changes are saved to your configs.", xalign=0)
            note.set_line_wrap(True)
            note.set_max_width_chars(56)
            note.get_style_context().add_class("muted")
            box.pack_start(note, False, False, 0)
        ignore = None
        if startup:
            ignore = Gtk.CheckButton(label="Don't remind me about these again")
            ignore.get_style_context().add_class("form-check")
            box.pack_start(ignore, False, False, 0)

        buttons = Gtk.Box(spacing=8)
        buttons.pack_start(self._dialog_button("Close", lambda: dialog.response(Gtk.ResponseType.CLOSE)), True, True, 0)
        if picks:
            apply_btn = self._dialog_button("Apply selected", lambda: dialog.response(Gtk.ResponseType.OK), True)
            buttons.pack_start(apply_btn, True, True, 0)

            def sync(*_):
                apply_btn.set_sensitive(any(p.get_active() for p, _i in picks))

            for pick, _issue in picks:
                pick.connect("toggled", sync)
            sync()
        box.pack_start(buttons, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        if response == 2:
            actions = list(optimizations)
        elif response == Gtk.ResponseType.OK:
            actions = [i["fix"] for p, i in picks if p.get_active()]
        else:
            actions = []
        if ignore is not None and ignore.get_active():
            ignored = set(self.settings.get("ignored_checks") or [])
            ignored.update(i["key"] for i in issues)
            self.settings["ignored_checks"] = sorted(ignored)
            store.save_settings(self.settings)
        dialog.destroy()
        if response == 1:
            self._run_check_wait(parent)
            return
        if not actions:
            return
        if "helper" in actions:
            self.settings["access_prompted"] = True
            store.save_settings(self.settings)
            self._grant_access()
        rest = [a for a in actions if a != "helper"]
        if rest:
            self._apply_fixes(rest)

    def _run_check_wait(self, parent=None, force=True, title="Testing WAN MTU", text="Testing WAN MTU..."):
        dialog, box = self._themed_dialog(title, 360)
        if parent is not None:
            dialog.set_transient_for(parent)
        row = Gtk.Box(spacing=10)
        spinner = Gtk.Spinner()
        spinner.start()
        row.pack_start(spinner, False, False, 0)
        row.pack_start(Gtk.Label(label=text, xalign=0), True, True, 0)
        box.pack_start(row, False, False, 0)
        dialog.connect("delete-event", lambda *_: True)
        dialog.get_titlebar().set_show_close_button(False)
        dialog.show_all()
        checks = preflight.Preflight(self.settings, force=force).start()

        def wait():
            if not checks.done.is_set():
                return True
            dialog.destroy()
            self.open_system_check(checks.issues, parent=parent, mtu=checks.mtu)
            return False

        GLib.timeout_add(100, wait)

    def _apply_fixes(self, actions):
        dialog, box = self._themed_dialog("Applying fixes", 360)
        row = Gtk.Box(spacing=10)
        spinner = Gtk.Spinner()
        spinner.start()
        row.pack_start(spinner, False, False, 0)
        row.pack_start(Gtk.Label(label="Applying system fixes...", xalign=0), True, True, 0)
        box.pack_start(row, False, False, 0)
        dialog.connect("delete-event", lambda *_: True)
        dialog.get_titlebar().set_show_close_button(False)
        dialog.show_all()

        def finish(error):
            dialog.destroy()
            self.refresh_profiles()
            if error:
                store.log_event(f"system fixes failed: {error}")
                self._error(error)
            else:
                store.log_event(f"system fixes applied: {', '.join(actions)}")
                self.open_system_check()
            return False

        def work():
            error = ""
            try:
                preflight.apply_fixes(actions)
            except Exception as exc:
                error = str(exc) or "Could not apply the fixes."
            GLib.idle_add(finish, error)

        threading.Thread(target=work, daemon=True).start()

    def _ask_access(self):
        if not self.window.get_visible():
            self.show_window()
        dialog = self._new_dialog("NegroBlip permission", self.window)
        dialog.set_default_size(400, -1)
        dialog.get_style_context().add_class("negroblip-dialog")
        self._dialog_actions(dialog, "Not now", "Allow access")
        box = dialog.get_content_area()
        box.set_border_width(16)
        box.set_spacing(10)
        row = Gtk.Box(spacing=12)
        row.pack_start(Gtk.Image.new_from_pixbuf(self._logo_pixbuf(56)), False, False, 0)
        heading = Gtk.Label(xalign=0)
        heading.set_markup(f'<span font_family="Quicksand" weight="bold" size="large">{GLib.markup_escape_text(messages.ACCESS_HEADING)}</span>')
        row.pack_start(heading, True, True, 0)
        box.pack_start(row, False, False, 0)
        body = Gtk.Label(label=messages.ACCESS_BODY, xalign=0)
        body.set_line_wrap(True)
        body.set_max_width_chars(44)
        box.pack_start(body, False, False, 0)
        note = Gtk.Label(label=messages.ACCESS_NOTE, xalign=0)
        note.get_style_context().add_class("muted")
        box.pack_start(note, False, False, 0)
        dialog.show_all()
        accepted = dialog.run() == Gtk.ResponseType.OK
        dialog.destroy()
        self.settings["access_prompted"] = True
        store.save_settings(self.settings)
        if accepted:
            self._grant_access()

    def _grant_access(self):
        try:
            granted = backend.grant_access()
        except Exception as exc:
            self._error(messages.ACCESS_DENIED.replace("{error}", str(exc)))
            return False
        if not granted:
            self._error(messages.ACCESS_PARTIAL)
        else:
            self._start_warp()
        return granted

    def _connect_last(self):
        path = self.settings.get("last_profile")
        if path and Path(path).exists() and backend.read_status().get("state") in ("disconnected", "error"):
            self.selected = path
            self.connect_selected(confirm=False)
        return False

    def _build_window(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.window = Gtk.Window(title=WINDOW_TITLE)
        self.window.set_default_size(WINDOW_WIDTH, 500)
        self.window.set_size_request(390, 440)
        self.window.set_icon_list(self._icon_pixbufs())
        self.window.connect("delete-event", self._hide_instead_of_quit)
        self.window.connect("realize", lambda *_: self._apply_window_icon(getattr(self, "_live", False)))
        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.root.get_style_context().add_class("negroblip-root")
        self.root.set_border_width(12)
        self.window.add(self.root)
        self.window.get_style_context().add_class("negroblip")

        brand_row = Gtk.Box(spacing=8)
        self.mark = Gtk.Image.new_from_file(str(ICON_DIR / "negroblip-48.png"))
        self.mark.set_pixel_size(34)
        brand_row.pack_start(self.mark, False, False, 0)
        brand_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        eyebrow = Gtk.Label(label="NEON TUNNEL", xalign=0)
        eyebrow.get_style_context().add_class("eyebrow")
        brand = Gtk.Label(xalign=0)
        brand.set_markup('<span font_family="Quicksand" weight="bold" size="medium" letter_spacing="400">NEGROBLIP</span>')
        brand.get_style_context().add_class("brand")
        brand_text.pack_start(eyebrow, False, False, 0)
        brand_text.pack_start(brand, False, False, 0)
        brand_row.pack_start(brand_text, True, True, 0)
        self.info_btn = Gtk.Button()
        info_icon = Gtk.Image.new_from_icon_name("dialog-information-symbolic", Gtk.IconSize.BUTTON)
        self.info_btn.add(info_icon)
        self.info_btn.set_tooltip_text("IP history")
        self.info_btn.set_valign(Gtk.Align.CENTER)
        self.info_btn.get_style_context().add_class("icon-btn")
        self.info_btn.connect("clicked", self.open_history)
        brand_row.pack_end(self.info_btn, False, False, 0)
        self.root.pack_start(brand_row, False, False, 0)

        accent = Gtk.Box()
        accent.set_size_request(-1, 2)
        accent.get_style_context().add_class("accent-line")
        self.root.pack_start(accent, False, False, 0)

        self.net_banner = Gtk.Box(spacing=8)
        self.net_banner.get_style_context().add_class("net-banner")
        net_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.net_title = Gtk.Label(xalign=0)
        self.net_title.get_style_context().add_class("net-title")
        self.net_detail = Gtk.Label(xalign=0)
        self.net_detail.set_line_wrap(True)
        self.net_detail.set_max_width_chars(36)
        net_text.pack_start(self.net_title, False, False, 0)
        net_text.pack_start(self.net_detail, False, False, 0)
        self.net_banner.pack_start(net_text, True, True, 0)
        self.net_retry = self._dialog_button("Recheck", self._recheck_network)
        self.net_retry.set_valign(Gtk.Align.CENTER)
        self.net_banner.pack_end(self.net_retry, False, False, 0)
        self.net_banner.show_all()
        self.net_banner.hide()
        self.net_banner.set_no_show_all(True)
        self.root.pack_start(self.net_banner, False, False, 0)

        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        hero.get_style_context().add_class("hero")
        self.hero = hero
        hero.connect("draw", self._draw_hero)
        self.gate = Gtk.DrawingArea()
        self.gate.set_size_request(112, 108)
        self.gate.connect("draw", self._draw_gate)
        hero.pack_start(self.gate, False, False, 0)
        self.status_label = Gtk.Label(label="Disconnected")
        self.status_label.get_style_context().add_class("status-off")
        self.detail_label = Gtk.Label(label="Traffic is using the normal connection.")
        self.detail_label.set_line_wrap(True)
        self.detail_label.set_justify(Gtk.Justification.CENTER)
        self.detail_label.set_max_width_chars(42)
        self.detail_label.get_style_context().add_class("muted")
        self.connect_btn = Gtk.Button(label="Connect")
        self.connect_btn.get_style_context().add_class("connect")
        self.connect_btn.connect("clicked", lambda *_: self.toggle_connection())
        hero.pack_start(self.status_label, False, False, 0)
        hero.pack_start(self.detail_label, False, False, 0)
        self.alias_label = Gtk.Label(label="")
        self.alias_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.alias_label.set_max_width_chars(36)
        self.alias_label.set_halign(Gtk.Align.CENTER)
        self.alias_label.get_style_context().add_class("alias-chip")
        self.alias_label.set_no_show_all(True)
        hero.pack_start(self.alias_label, False, False, 2)
        hero.pack_start(self.connect_btn, False, False, 4)
        self.root.pack_start(hero, False, False, 0)

        flags = Gtk.Box(spacing=6)
        flags.set_halign(Gtk.Align.CENTER)
        self.kill_badge = Gtk.Label(label="Kill switch on", xalign=0)
        self.split_badge = Gtk.Label(label="Split tunnel off", xalign=0)
        self.kill_badge.get_style_context().add_class("chip")
        self.split_badge.get_style_context().add_class("chip")
        flags.pack_start(self.kill_badge, False, False, 0)
        flags.pack_start(self.split_badge, False, False, 0)
        self.warp_badge = Gtk.Label(label="WARP off", xalign=0)
        self.warp_badge.get_style_context().add_class("chip")
        self.warp_badge.set_no_show_all(True)
        flags.pack_start(self.warp_badge, False, False, 0)
        self.root.pack_start(flags, False, False, 0)

        self.last_connected_label = Gtk.Label(label="Last connected: never")
        self.last_connected_label.get_style_context().add_class("muted")
        self.root.pack_start(self.last_connected_label, False, False, 0)
        self.latency_label = Gtk.Label(label="")
        self.latency_label.get_style_context().add_class("muted")
        self.root.pack_start(self.latency_label, False, False, 0)

        self.location_btn = Gtk.Button()
        self.location_btn.set_relief(Gtk.ReliefStyle.NONE)
        self.location_btn.get_style_context().add_class("location-pill")
        self.location_btn.connect("clicked", self.open_history)
        location = Gtk.Box(spacing=10)
        location.set_halign(Gtk.Align.CENTER)
        self.location_flag = FlagBadge(30, 20)
        location.pack_start(self.location_flag, False, False, 0)
        location_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        location_text.set_valign(Gtk.Align.CENTER)
        self.location_name = Gtk.Label(label="--", xalign=0)
        self.location_name.set_ellipsize(Pango.EllipsizeMode.END)
        self.location_name.set_max_width_chars(40)
        self.location_name.get_style_context().add_class("location-name")
        self.location_ip = BlurLabel(label="", xalign=0)
        self.location_sub = Gtk.Label(label="--", xalign=0)
        self.location_sub.set_ellipsize(Pango.EllipsizeMode.END)
        self.location_sub.set_max_width_chars(40)
        sub_row = Gtk.Box(spacing=0)
        for label in (self.location_ip, self.location_sub):
            label.get_style_context().add_class("muted")
            label.get_style_context().add_class("location-sub")
            sub_row.pack_start(label, False, False, 0)
        location_text.pack_start(self.location_name, False, False, 0)
        location_text.pack_start(sub_row, False, False, 0)
        location.pack_start(location_text, False, False, 0)
        self.location_btn.add(location)
        self.root.pack_start(self.location_btn, False, False, 0)

        self.stats = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rate_row = Gtk.Box(spacing=6)
        self.down_label = Gtk.Label(label="↓ 0 B/s", xalign=0)
        self.up_label = Gtk.Label(label="↑ 0 B/s", xalign=1)
        self.down_label.get_style_context().add_class("down")
        self.up_label.get_style_context().add_class("up")
        rate_row.pack_start(self.down_label, True, True, 0)
        rate_row.pack_start(self.up_label, True, True, 0)
        self.stats.pack_start(rate_row, False, False, 0)
        self.graph = Gtk.DrawingArea()
        self.graph.set_size_request(-1, 52)
        self.graph.connect("draw", self._draw_graph)
        self.stats.pack_start(self.graph, False, False, 0)

        info = Gtk.Grid()
        info.set_column_spacing(10)
        info.set_row_spacing(2)
        info.get_style_context().add_class("stat-card")
        self.info_values = {}
        for row, key in enumerate((
            "Protocol",
            "Interface",
            "Address",
            "Endpoint",
            "Connected",
            "Handshake",
            "Transfer",
            "Gateway",
            "WAN",
        )):
            label = Gtk.Label(label=key, xalign=0)
            label.get_style_context().add_class("stat-key")
            value = (BlurLabel if key == "Endpoint" else Gtk.Label)(label="—", xalign=0)
            value.set_line_wrap(True)
            value.set_max_width_chars(28)
            value.get_style_context().add_class("stat-value")
            info.attach(label, 0, row, 1, 1)
            info.attach(value, 1, row, 1, 1)
            self.info_values[key] = value
            if key == "Handshake":
                self._handshake_row = (label, value)
                for widget in self._handshake_row:
                    widget.set_no_show_all(True)
        self.stats.pack_start(info, False, False, 0)
        self.root.pack_start(self.stats, False, False, 0)

        settings_btn = Gtk.Button(label="Settings")
        settings_btn.get_style_context().add_class("side-btn")
        settings_btn.connect("clicked", self.open_settings)
        self.root.pack_end(settings_btn, False, False, 0)
        self._dim_widgets = (brand_row, accent, hero, flags, self.last_connected_label, self.latency_label, self.location_btn)

    def _pulse(self):
        if self.window.get_visible() and self._draw_state in ("connected", "connecting"):
            self.phase += 0.12
            self.gate.queue_draw()
        return True

    def _logo_pixbuf(self, size, live=False):
        cached = getattr(self, "_logo_cache", {})
        key = (size, live)
        if key not in cached:
            name = "negroblip-live-256.png" if live else "negroblip-256.png"
            cached[key] = GdkPixbuf.Pixbuf.new_from_file_at_size(str(ICON_DIR / name), size, size)
            self._logo_cache = cached
        return cached[key]

    def _draw_hero(self, widget, cr):
        # Painted here because GTK3 misrenders CSS gradients on partial redraws.
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        live = getattr(self, "_live", False)
        start, end = ((0x0c, 0x2c, 0x14), (0x04, 0x0c, 0x06)) if live else ((0x2a, 0x08, 0x08), (0x0c, 0x04, 0x04))
        angle = math.radians(160)
        dx, dy = math.sin(angle), -math.cos(angle)
        half = (abs(width * dx) + abs(height * dy)) / 2
        cx, cy = width / 2, height / 2
        gradient = cairo.LinearGradient(cx - dx * half, cy - dy * half, cx + dx * half, cy + dy * half)
        gradient.add_color_stop_rgb(0, *(c / 255 for c in start))
        gradient.add_color_stop_rgb(0.62, *(c / 255 for c in end))
        r = 14
        cr.new_sub_path()
        cr.arc(width - r, r, r, -math.pi / 2, 0)
        cr.arc(width - r, height - r, r, 0, math.pi / 2)
        cr.arc(r, height - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 1.5 * math.pi)
        cr.close_path()
        cr.set_source(gradient)
        cr.fill()
        return False

    def _draw_gate(self, widget, cr):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        cx, cy = width / 2, height / 2
        state = self._draw_state
        glow = 0.28
        if state in ("connected", "connecting"):
            glow = 0.28 + 0.22 * (0.5 + 0.5 * math.sin(self.phase))
        elif state == "blocked":
            glow = 0.42
        dimmed = getattr(self, "_dimmed", False)
        if dimmed:
            color, glow = (0.5, 0.5, 0.5), 0.2
        elif state == "connected":
            color = (0.12, 0.92, 0.32)
        else:
            color = (1.0, 0.12, 0.12)
        size = max(48, int(min(width, height) * 0.8))
        pixbuf = self._logo_pixbuf(size, live=state == "connected")
        x, y = round(cx - pixbuf.get_width() / 2), round(cy - pixbuf.get_height() / 2)

        # A soft halo that follows the logo's rounded outline.
        k = pixbuf.get_width() / 256
        left, top, w, h, r = x + 9 * k, y + 7 * k, 238 * k, 240 * k, 50 * k
        cr.new_sub_path()
        cr.arc(left + w - r, top + r, r, -math.pi / 2, 0)
        cr.arc(left + w - r, top + h - r, r, 0, math.pi / 2)
        cr.arc(left + r, top + h - r, r, math.pi / 2, math.pi)
        cr.arc(left + r, top + r, r, math.pi, 1.5 * math.pi)
        cr.close_path()
        spread = max(4, min(top, height - top - h))
        steps = 10
        cr.set_source_rgba(*color, glow * 0.16)
        for i in range(steps, 0, -1):
            cr.set_line_width(2 * spread * i / steps)
            cr.stroke_preserve()
        cr.new_path()

        if dimmed:
            pixbuf = pixbuf.copy()
            pixbuf.saturate_and_pixelate(pixbuf, 0.0, False)
        Gdk.cairo_set_source_pixbuf(cr, pixbuf, x, y)
        cr.paint()
        return False

    def _start_tray(self):
        self.tray_ok = False
        self.sni = None
        if WINDOWS:
            try:
                self.tray_menu = TrayMenu(None, self)
                actions = {1: self.show_window, 2: self.toggle_connection, 3: self.toggle_warp, 5: self.quit}
                self.sni = desktop.Tray(self, ICON, self.tray_menu._items, actions,
                                        lambda fn: GLib.idle_add(lambda: (fn(), False)[1]))
                self.tray_ok = True
            except Exception as exc:
                store.log_event(f"tray unavailable: {exc}")
            return
        try:
            dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
            self.bus = dbus.SessionBus()
            self.tray_menu = TrayMenu(self.bus, self)
            self.sni = StatusNotifier(self.bus, self)
            if self.bus.name_has_owner(WATCHER):
                self._register_tray(WATCHER)
            self.bus.watch_name_owner(WATCHER, lambda owner: self._register_tray(owner) if not (owner and self.tray_ok) else None)
        except Exception as exc:
            store.log_event(f"tray unavailable: {exc}")

    def _register_tray(self, owner):
        self.tray_ok = False
        if not owner:
            return
        try:
            watcher = self.bus.get_object(WATCHER, "/StatusNotifierWatcher")
            dbus.Interface(watcher, WATCHER).RegisterStatusNotifierItem(SNI_PATH)
            self.tray_ok = True
        except dbus.DBusException:
            pass

    def _hide_instead_of_quit(self, *_args):
        if not getattr(self, "tray_ok", False):
            self.quit()
            return True
        self.window.hide()
        return True

    def _fit_window(self, connected):
        if connected:
            self.stats.show_all()
        else:
            self.stats.hide()
        _minimum, natural = self.root.get_preferred_height()
        self.window.resize(WINDOW_WIDTH, natural)

    def show_window(self):
        self.window.show_all()
        connected = backend.read_status().get("state") in ("connected", "blocked")
        self._fit_window(connected)
        self.window.present()

    def toggle_window(self):
        if getattr(self, "splash", None) is not None:
            self.splash.finish()
            return
        if self.window.get_visible():
            self.window.hide()
        else:
            self.show_window()

    def _select_profile(self, path):
        self.selected = path
        if path:
            self.settings["last_profile"] = path
            store.save_settings(self.settings)
        self._refresh_last_connected()

    def _refresh_last_connected(self):
        path = self.selected or self.settings.get("last_profile") or ""
        self.latency_label.set_text(self._latency_summary(path))
        self._refresh_location()
        stamp = (self.settings.get("last_connected") or {}).get(path)
        if not stamp:
            self.last_connected_label.set_text("Last connected: never")
            return
        when = _date("%b %-d, %Y, %-I:%M %p", int(stamp))
        self.last_connected_label.set_text(f"Last connected: {when}")

    def _location_path(self):
        if getattr(self, "_draw_state", "") in ("connected", "blocked"):
            return self._active_profile_path()
        return self.selected or self.settings.get("last_profile") or ""

    def _refresh_location(self):
        path = self._location_path()
        known = next((item for item in self.profiles if item["path"] == path), None)
        if known:
            self.alias_label.set_text(known["name"])
            self.alias_label.set_tooltip_text(f"{known['kind']} · {known['file']}")
        self.alias_label.set_visible(known is not None)
        info = geo.location_info(path) if path else None
        self.location_flag.set_code((info or {}).get("code", ""))
        self.location_name.set_text(geo.location_text(info))
        hidden = getattr(self, "_hide_server_ip", False)
        self.location_ip.set_blurred(hidden)
        self.info_values["Endpoint"].set_blurred(hidden)
        if info:
            self.location_ip.set_text(info.get("ip", "--"))
            self.location_sub.set_text(f" · {geo.network_text(info)}")
            server = geo.server_info(path)
            shown = "Hidden while WARP is on" if hidden else info.get("ip", "--")
            tip = f"{geo.location_text(info)}\n{shown} · {geo.network_text(info)}"
            if server and server.get("ip") != info.get("ip"):
                server_ip = "Hidden while WARP is on" if hidden else server.get("ip")
                tip += f"\nServer: {server_ip} · {geo.location_text(server)} · {geo.network_text(server)}"
            self.location_btn.set_tooltip_text(tip + "\nClick to see IP history")
        else:
            self.location_ip.set_text("")
            self.location_sub.set_text("--")
            self.location_btn.set_tooltip_text("Click to see IP history")
        return False

    def _resolve_servers(self):
        if getattr(self, "_net_state", "online") != "online":
            return
        pending = self.__dict__.setdefault("_resolving", set())
        for item in self.profiles:
            path = item["path"]
            if path in pending:
                continue
            pending.add(path)

            def work(path=path):
                try:
                    geo.resolve_server(path)
                except Exception:
                    pass
                GLib.idle_add(self._server_resolved, path)

            threading.Thread(target=work, daemon=True).start()

    def _retry_servers(self):
        if any(not geo.server_info(item["path"]) and geo.server_host(item["path"]) for item in self.profiles):
            self._resolve_servers()
        return True

    def _server_resolved(self, path):
        self._resolving.discard(path)
        again = self.__dict__.setdefault("_resolve_again", set())
        if path in again:
            again.discard(path)
            self._resolve_servers()
        self._refresh_location()
        self._refresh_server_rows()
        return False

    def _refresh_server_rows(self):
        settings_list = getattr(self, "_settings_list", None)
        if settings_list is None:
            return
        for row in settings_list.get_children():
            if hasattr(row, "flag"):
                info = geo.location_info(row.profile["path"])
                row.flag.set_code((info or {}).get("code", ""))
                row.location.set_text(geo.location_text(info))

    def _track_ip(self, status):
        now = time.time()
        session = status.get("connected_at") or self._connected_seen
        if getattr(self, "_ip_busy", False):
            return
        if session == getattr(self, "_ip_session", None) and now < getattr(self, "_ip_next", 0):
            return
        path = self._active_profile_path()
        iface = status.get("iface") or ""
        if not path or not iface:
            return
        self._ip_busy = True
        self._ip_session = session
        self._ip_next = now + 120
        addresses = status.get("addresses") or backend.iface_addresses(iface)
        private = ", ".join(a.split("/")[0] for a in addresses if not a.startswith("fe80"))
        endpoint = geo.endpoint_ip(status.get("endpoint") or ((status.get("endpoints") or [""])[0]))
        started = status.get("connected_at")

        def work():
            try:
                public = geo.public_ip(iface)
                current = backend.read_status()
                if current.get("state") == "connected" and current.get("connected_at") == started:
                    geo.record(path, public, private, endpoint, session)
                if not public:
                    self._ip_next = time.time() + 20
            except Exception:
                self._ip_next = time.time() + 30
            finally:
                self._ip_busy = False
                GLib.idle_add(self._ip_recorded)

        threading.Thread(target=work, daemon=True).start()

    def _ip_recorded(self):
        self._refresh_location()
        self._refresh_server_rows()
        render = getattr(self, "_history_render", None)
        if render is not None:
            render()
        return False

    def open_history(self, *_args):
        dialog = self._new_dialog("IP history", self.window)
        dialog.set_default_size(WINDOW_WIDTH, 540)
        dialog.get_style_context().add_class("negroblip-dialog")
        if getattr(self, "_live", False):
            dialog.get_style_context().add_class("negroblip-live")
        box = dialog.get_content_area()
        box.set_border_width(14)
        box.set_spacing(10)

        heading = Gtk.Label(xalign=0)
        heading.set_markup('<span font_family="Quicksand" weight="bold" size="large">IP history</span>')
        box.pack_start(heading, False, False, 0)

        picker = Gtk.ComboBoxText()
        picker.get_style_context().add_class("history-combo")
        for item in self.profiles:
            picker.append(item["path"], item["name"])
        current = self._location_path()
        if current:
            picker.set_active_id(current)
        box.pack_start(picker, False, False, 0)

        state = {"hours": getattr(self, "_history_hours", 24), "syncing": False, "closed": False}
        ranges = Gtk.Box(spacing=4)
        buttons = {}
        for hours, label in ((1, "1h"), (3, "3h"), (6, "6h"), (12, "12h"), (24, "24h"), (168, "7d")):
            button = Gtk.ToggleButton(label=label)
            button.get_style_context().add_class("range-btn")
            button.connect("toggled", lambda b, h=hours: choose(h))
            buttons[hours] = button
            ranges.pack_start(button, True, True, 0)
        box.pack_start(ranges, False, False, 0)

        custom = Gtk.Box(spacing=8)
        custom_label = Gtk.Label(label="Show the last", xalign=0)
        custom_label.get_style_context().add_class("muted")
        spin = Gtk.SpinButton.new_with_range(1, 24 * 90, 1)
        spin.get_style_context().add_class("history-spin")
        spin.set_width_chars(5)
        spin.set_value(state["hours"])
        spin.connect("value-changed", lambda s: choose(s.get_value_as_int()))
        unit = Gtk.Label(label="hours", xalign=0)
        unit.get_style_context().add_class("muted")
        custom.pack_start(custom_label, False, False, 0)
        custom.pack_start(spin, False, False, 0)
        custom.pack_start(unit, False, False, 0)
        box.pack_start(custom, False, False, 0)

        summary = Gtk.Label(xalign=0)
        summary.set_line_wrap(True)
        summary.set_max_width_chars(50)
        summary.get_style_context().add_class("muted")
        box.pack_start(summary, False, False, 0)

        chips = Gtk.FlowBox()
        chips.get_style_context().add_class("history-chips")
        chips.set_selection_mode(Gtk.SelectionMode.NONE)
        chips.set_max_children_per_line(6)
        chips.set_column_spacing(4)
        chips.set_row_spacing(4)
        chips.set_homogeneous(False)
        box.pack_start(chips, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scroll.add(listing)
        box.pack_start(scroll, True, True, 0)

        def render(*_ignored):
            if state["closed"]:
                return False
            for container in (listing, chips):
                for child in container.get_children():
                    container.remove(child)
            path = picker.get_active_id() or ""
            records = geo.history(path, state["hours"]) if path else []
            publics = {r.get("public") for r in records if r.get("public")}
            privates = {r.get("private") for r in records if r.get("private")}
            asns = {}
            for record in records:
                if record.get("asn"):
                    asns.setdefault(record["asn"], record.get("org", ""))
            if records:
                summary.set_text(f"Public IPs: {len(publics)} · Private IPs: {len(privates)} · WAN ASNs: {len(asns)}")
            elif path:
                summary.set_text("No IP history for this server in this time range. History is recorded while connected.")
            else:
                summary.set_text("Import a server in Settings to start tracking IP history.")
            for asn, org in asns.items():
                chip = Gtk.Label(label=f"{asn} {org}".strip())
                chip.set_ellipsize(Pango.EllipsizeMode.END)
                chip.set_max_width_chars(28)
                chip.set_tooltip_text(f"{asn} {org}".strip())
                chip.get_style_context().add_class("asn-chip")
                chips.add(chip)
                chip.get_parent().set_can_focus(False)
            chips.set_visible(bool(asns))
            for record in records:
                listing.pack_start(self._history_card(record), False, False, 0)
            listing.show_all()
            for child in chips.get_children():
                child.show_all()
            return False

        def load(*_ignored):
            render()
            path = picker.get_active_id() or ""
            hours = state["hours"]
            if not path:
                return

            def work():
                try:
                    if geo.backfill(path, hours):
                        GLib.idle_add(render)
                except Exception:
                    pass

            threading.Thread(target=work, daemon=True).start()

        def choose(hours):
            if state["syncing"]:
                return
            state["syncing"] = True
            state["hours"] = hours
            self._history_hours = hours
            for value, button in buttons.items():
                button.set_active(value == hours)
            spin.set_value(hours)
            unit.set_text("hour" if hours == 1 else "hours")
            state["syncing"] = False
            load()

        picker.connect("changed", load)
        close = Gtk.Button(label="Close")
        close.get_style_context().add_class("side-btn")
        close.connect("clicked", lambda *_: dialog.response(Gtk.ResponseType.CLOSE))
        box.pack_start(close, False, False, 0)
        dialog.show_all()
        self._history_render = render
        choose(state["hours"])
        close.grab_focus()
        dialog.run()
        state["closed"] = True
        self._history_render = None
        dialog.destroy()

    def _history_card(self, record):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        card.get_style_context().add_class("stat-card")
        card.get_style_context().add_class("history-card")
        top = Gtk.Box(spacing=8)
        top.pack_start(FlagBadge(24, 16, record.get("code", "")), False, False, 0)
        public = Gtk.Label(label=record.get("public") or "--", xalign=0)
        public.get_style_context().add_class("stat-value")
        public.set_ellipsize(Pango.EllipsizeMode.END)
        public.set_selectable(True)
        public.set_can_focus(False)
        top.pack_start(public, True, True, 0)
        first = _date("%b %-d, %-I:%M %p", record.get("first", 0))
        span = max(0, record.get("last", 0) - record.get("first", 0))
        when = Gtk.Label(label=first if span < 60 else f"{first} · {self._format_duration(span)}", xalign=1)
        when.get_style_context().add_class("stat-key")
        top.pack_end(when, False, False, 0)
        card.pack_start(top, False, False, 0)
        network = " ".join(p for p in (record.get("asn"), record.get("org")) if p) or "--"
        server = " · ".join(p for p in (record.get("endpoint"), record.get("server_asn")) if p) or "--"
        for key, value in (
            ("Private", record.get("private") or "--"),
            ("ASN", network),
            ("Location", record.get("location") or "--"),
            ("Server", server),
        ):
            line = Gtk.Box(spacing=8)
            label = Gtk.Label(label=key, xalign=0)
            label.set_width_chars(8)
            label.get_style_context().add_class("stat-key")
            text = Gtk.Label(label=value, xalign=0)
            text.set_ellipsize(Pango.EllipsizeMode.END)
            tip = value
            if key == "Server" and record.get("server_location"):
                tip = f"{value} · {record['server_location']}"
            text.set_tooltip_text(tip)
            line.pack_start(label, False, False, 0)
            line.pack_start(text, True, True, 0)
            card.pack_start(line, False, False, 0)
        return card

    def _format_ms(self, value):
        return "—" if value is None else f"{value:.0f} ms"

    def _ping_color(self, value):
        low, mid, high = (255, 255, 255), (255, 214, 64), (255, 72, 72)
        if value is None:
            return "#%02x%02x%02x" % high
        start, middle, end = 40.0, 120.0, 250.0
        if value <= start:
            rgb = low
        elif value <= middle:
            k = (value - start) / (middle - start)
            rgb = tuple(a + (b - a) * k for a, b in zip(low, mid))
        else:
            k = min(1.0, (value - middle) / (end - middle))
            rgb = tuple(a + (b - a) * k for a, b in zip(mid, high))
        return "#%02x%02x%02x" % tuple(int(round(c)) for c in rgb)

    def _ping_markup(self, value):
        return f'<span foreground="{self._ping_color(value)}">{self._format_ms(value)}</span>'

    def _latency_summary(self, path):
        gateway = store.average_latency(self.settings, path, "gateway")
        wan = store.average_latency(self.settings, path, "wan")
        if gateway is None and wan is None:
            return "Avg latency: no data yet"
        return f"Avg latency: gateway {self._format_ms(gateway)} · WAN {self._format_ms(wan)}"

    def _track_latency(self, status):
        path = self._active_profile_path()
        latency = status.get("latency") or {}
        if store.record_latency(self.settings, path, status.get("connected_at"), latency):
            store.save_settings(self.settings)
            self._refresh_last_connected()
        for key, name in (("Gateway", "gateway"), ("WAN", "wan")):
            current = latency.get(name)
            average = store.average_latency(self.settings, path, name)
            if current is None and average is None:
                self.info_values[key].set_text("—")
                continue
            avg = self._ping_markup(average) if average is not None else "—"
            now = self._ping_markup(current) if current is not None or latency.get("sampled_at") else "—"
            self.info_values[key].set_markup(f'{now}<span alpha="60%"> · avg </span>{avg}')

    def _remember_connection(self, status):
        path = self._active_profile_path() or self.selected
        if not path:
            return
        stamp = int(status.get("connected_at") or time.time())
        history = self.settings.setdefault("last_connected", {})
        if history.get(path) == stamp:
            return
        history[path] = stamp
        store.save_settings(self.settings)
        self._refresh_last_connected()

    def _fill_profile_list(self, profile_list):
        for child in profile_list.get_children():
            profile_list.remove(child)
        selected_row = None
        for item in self.profiles:
            row = Gtk.ListBoxRow()
            row.profile = item
            outer = Gtk.Box(spacing=10)
            outer.get_style_context().add_class("profile-row")
            info = geo.location_info(item["path"])
            row.flag = FlagBadge(24, 16, (info or {}).get("code", ""))
            outer.pack_start(row.flag, False, False, 0)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            name = Gtk.Label(label=item["name"], xalign=0)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_tooltip_text(item["file"])
            row.location = Gtk.Label(label=geo.location_text(info), xalign=0)
            row.location.set_ellipsize(Pango.EllipsizeMode.END)
            row.location.get_style_context().add_class("location-sub")
            row.location.get_style_context().add_class("stat-key")
            kind = Gtk.Label(label=f"{item['kind']} · {self._latency_summary(item['path'])}", xalign=0)
            kind.set_ellipsize(Pango.EllipsizeMode.END)
            kind.get_style_context().add_class("muted")
            kind.get_style_context().add_class("location-sub")
            box.pack_start(name, False, False, 0)
            box.pack_start(row.location, False, False, 0)
            box.pack_start(kind, False, False, 0)
            outer.pack_start(box, True, True, 0)
            for icon, tip, handler in (
                ("user-trash-symbolic", "Delete config", self.delete_profile),
                ("document-edit-symbolic", "Edit config", self.open_editor),
                ("tag-symbolic", "Rename", self.rename_profile),
            ):
                if not Gtk.IconTheme.get_default().has_icon(icon):
                    icon = "insert-text-symbolic"
                button = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.MENU)
                button.set_tooltip_text(tip)
                button.set_valign(Gtk.Align.CENTER)
                button.get_style_context().add_class("row-btn")
                button.connect("clicked", lambda _b, h=handler, p=item["path"]: h(p))
                outer.pack_end(button, False, False, 0)
            row.add(outer)
            profile_list.add(row)
            if self.selected and item["path"] == self.selected:
                selected_row = row
        profile_list.show_all()
        if selected_row is not None:
            profile_list.select_row(selected_row)

    def refresh_profiles(self):
        self.profiles = store.list_profiles(self.settings)
        for path, label in getattr(self, "_settings_names", {}).items():
            label.set_text(f"OPTIONS FOR {self._profile_name(path).upper()}")
        paths = {item["path"] for item in self.profiles}
        chosen = self.selected or self.settings.get("last_profile")
        if chosen not in paths:
            chosen = self.profiles[0]["path"] if self.profiles else None
        self.selected = chosen
        if chosen and self.settings.get("last_profile") != chosen:
            self.settings["last_profile"] = chosen
            store.save_settings(self.settings)
        self._refresh_last_connected()
        settings_list = getattr(self, "_settings_list", None)
        if settings_list is not None:
            self._fill_profile_list(settings_list)
        self._resolve_servers()

    def _on_profile(self, _list, row):
        if row is None:
            return
        self._select_profile(row.profile["path"])

    def import_profile(self, *_args, parent=None):
        dialog = self._new_dialog("Import a NegroBlip profile", parent or self.window)
        dialog.set_default_size(760, 500)
        chooser = Gtk.FileChooserWidget(action=Gtk.FileChooserAction.OPEN)
        chooser.get_style_context().add_class("themed-chooser")
        filt = Gtk.FileFilter()
        filt.set_name("VPN profiles")
        filt.add_pattern("*.ovpn")
        filt.add_pattern("*.conf")
        chooser.add_filter(filt)
        chooser.connect("file-activated", lambda *_: dialog.response(Gtk.ResponseType.OK))
        dialog.get_content_area().pack_start(chooser, True, True, 0)
        self._dialog_actions(dialog, "Cancel", "Import")
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK and chooser.get_filename():
            try:
                imported = store.import_profile(chooser.get_filename())
                self._select_profile(str(imported))
                self.refresh_profiles()
            except Exception as exc:
                self._error(str(exc))
        dialog.destroy()

    def _new_dialog(self, title, parent):
        dialog = Gtk.Dialog(title=title, parent=parent, modal=True)
        live = getattr(self, "_live", False)
        style = dialog.get_style_context()
        style.add_class("negroblip-dialog")
        if live:
            style.add_class("negroblip-live")
        dialog.set_icon_list(self.window.get_icon_list())
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_decoration_layout(":close")
        header.set_title(title)
        header.get_style_context().add_class("settings-header")
        header.pack_start(Gtk.Image.new_from_pixbuf(self._logo_pixbuf(22, live=live)))
        dialog.set_titlebar(header)
        actions = dialog.get_action_area()
        actions.set_no_show_all(True)
        actions.hide()
        dialog.get_content_area().set_spacing(0)
        return dialog

    def _dialog_actions(self, dialog, cancel, accept):
        footer = Gtk.Box(spacing=8)
        footer.get_style_context().add_class("settings-footer")
        footer.pack_end(self._dialog_button(accept, lambda: dialog.response(Gtk.ResponseType.OK), True), False, False, 0)
        footer.pack_end(self._dialog_button(cancel, lambda: dialog.response(Gtk.ResponseType.CANCEL)), False, False, 0)
        area = dialog.get_content_area()
        area.pack_end(footer, False, False, 0)
        footer.show_all()

        def settle(*_):
            pad = area.get_border_width()
            if not pad:
                return
            area.set_border_width(0)
            kids = [k for k in area.get_children() if k is not footer and k.get_visible()]
            for i, kid in enumerate(kids):
                kid.set_margin_start(pad)
                kid.set_margin_end(pad)
                if i == 0:
                    kid.set_margin_top(pad)
                if i == len(kids) - 1:
                    kid.set_margin_bottom(pad)
        dialog.connect("map", settle)
        dialog.footer = footer
        return footer

    def _themed_dialog(self, title, width, height=-1):
        parent = self.window
        settings_list = getattr(self, "_settings_list", None)
        if settings_list is not None and isinstance(settings_list.get_toplevel(), Gtk.Window):
            parent = settings_list.get_toplevel()
        dialog = self._new_dialog(title, parent)
        dialog.set_default_size(width, height)
        dialog.set_icon_list(self.window.get_icon_list())
        style = dialog.get_style_context()
        style.add_class("negroblip-dialog")
        if getattr(self, "_live", False):
            style.add_class("negroblip-live")
        box = dialog.get_content_area()
        box.set_border_width(14)
        box.set_spacing(10)
        return dialog, box

    def _dialog_button(self, label, handler, primary=False):
        button = Gtk.Button(label=label)
        button.get_style_context().add_class("connect" if primary else "side-btn")
        button.connect("clicked", lambda *_: handler())
        return button

    def _alias_entry(self, path):
        entry = Gtk.Entry()
        entry.get_style_context().add_class("editor-entry")
        entry.set_max_length(60)
        entry.set_placeholder_text(Path(path).stem)
        entry.set_text(self._profile_name(path))
        return entry

    def _save_alias(self, path, alias):
        store.set_alias(self.settings, path, alias)
        store.save_settings(self.settings)

    def rename_profile(self, path):
        dialog, box = self._themed_dialog("Rename config", 380)
        heading = Gtk.Label(xalign=0)
        heading.set_markup(
            f'<span font_family="Quicksand" weight="bold" size="large">{GLib.markup_escape_text(messages.RENAME_HEADING)}</span>'
        )
        box.pack_start(heading, False, False, 0)
        entry = self._alias_entry(path)
        entry.set_activates_default(False)
        entry.connect("activate", lambda *_: dialog.response(Gtk.ResponseType.OK))
        box.pack_start(entry, False, False, 0)
        note = Gtk.Label(
            label=f"This name is shown in the app. The file stays {Path(path).name}. Leave it blank to reset.",
            xalign=0,
        )
        note.set_line_wrap(True)
        note.set_max_width_chars(44)
        note.get_style_context().add_class("muted")
        box.pack_start(note, False, False, 0)
        buttons = Gtk.Box(spacing=8)
        buttons.pack_start(self._dialog_button("Cancel", lambda: dialog.response(Gtk.ResponseType.CANCEL)), True, True, 0)
        buttons.pack_start(self._dialog_button("Save", lambda: dialog.response(Gtk.ResponseType.OK), True), True, True, 0)
        box.pack_start(buttons, False, False, 0)
        dialog.show_all()
        entry.grab_focus()
        accepted = dialog.run() == Gtk.ResponseType.OK
        alias = entry.get_text()
        dialog.destroy()
        if accepted:
            self._save_alias(path, alias)
            self.refresh_profiles()

    def _profile_in_use(self, path):
        status = backend.read_status()
        if self.busy:
            return path == self.selected or status.get("profile") == Path(path).name
        return status.get("state") in ("connected", "connecting", "blocked") and self._active_profile_path() == path

    def delete_profile(self, path):
        name = self._profile_name(path)
        if self._profile_in_use(path):
            self._error(messages.DELETE_IN_USE.replace("{name}", name))
            return
        dialog, box = self._themed_dialog("Delete config", 380)
        heading = Gtk.Label(xalign=0)
        heading.set_markup(
            f'<span font_family="Quicksand" weight="bold" size="large">{GLib.markup_escape_text(messages.DELETE_HEADING)}</span>'
        )
        box.pack_start(heading, False, False, 0)
        body = Gtk.Label(label=messages.DELETE_BODY.replace("{name}", name), xalign=0)
        body.set_line_wrap(True)
        body.set_max_width_chars(44)
        body.get_style_context().add_class("muted")
        box.pack_start(body, False, False, 0)
        buttons = Gtk.Box(spacing=8)
        cancel = self._dialog_button("Cancel", lambda: dialog.response(Gtk.ResponseType.CANCEL))
        buttons.pack_start(cancel, True, True, 0)
        buttons.pack_start(self._dialog_button("Delete", lambda: dialog.response(Gtk.ResponseType.OK), True), True, True, 0)
        box.pack_start(buttons, False, False, 0)
        dialog.show_all()
        cancel.grab_focus()
        accepted = dialog.run() == Gtk.ResponseType.OK
        dialog.destroy()
        if not accepted:
            return
        if self._profile_in_use(path):
            self._error(messages.DELETE_IN_USE.replace("{name}", name))
            return
        try:
            store.delete_profile(self.settings, path)
        except (OSError, ValueError) as exc:
            self._error(f"Could not delete {name}: {exc}")
            return
        geo.drop_profile(path)
        store.log_event(f"{name}: config deleted")
        if self.selected == path:
            self.selected = None
        self.refresh_profiles()
        sync = getattr(self, "_sync_servers", None)
        if sync is not None:
            sync()

    def open_editor(self, path):
        try:
            original = store.read_profile(path)
        except OSError as exc:
            self._error(str(exc))
            return
        dialog, box = self._themed_dialog(f"Edit {self._profile_name(path)}", 620, 600)
        dialog.set_resizable(True)
        state = {"text": original, "name": self._profile_name(path)}

        heading = Gtk.Label(xalign=0)
        heading.set_markup('<span font_family="Quicksand" weight="bold" size="large">Edit config</span>')
        box.pack_start(heading, False, False, 0)

        name_row = Gtk.Box(spacing=8)
        name_row.pack_start(Gtk.Label(label="Name", xalign=0), False, False, 0)
        entry = self._alias_entry(path)
        name_row.pack_start(entry, True, True, 0)
        file_label = Gtk.Label(label=Path(path).name, xalign=1)
        file_label.get_style_context().add_class("muted")
        name_row.pack_start(file_label, False, False, 0)
        box.pack_start(name_row, False, False, 0)

        view = Gtk.TextView()
        view.set_monospace(True)
        view.set_wrap_mode(Gtk.WrapMode.NONE)
        view.set_left_margin(10)
        view.set_right_margin(10)
        view.set_top_margin(8)
        view.set_bottom_margin(8)
        view.get_style_context().add_class("editor-view")
        buffer = view.get_buffer()
        buffer.set_text(original)
        buffer.place_cursor(buffer.get_start_iter())
        scroll = Gtk.ScrolledWindow()
        scroll.get_style_context().add_class("editor-frame")
        scroll.add(view)
        box.pack_start(scroll, True, True, 0)

        status = Gtk.Label(xalign=0)
        status.set_line_wrap(True)
        status.set_max_width_chars(70)
        box.pack_start(status, False, False, 0)

        def current():
            return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True)

        def dirty():
            return current() != state["text"] or entry.get_text() != state["name"]

        def show(text, kind="muted"):
            style = status.get_style_context()
            for name in ("muted", "editor-error", "editor-ok"):
                style.remove_class(name)
            style.add_class(kind)
            status.set_text(text)

        def idle_note():
            live = backend.read_status()
            if live.get("state") in ("connected", "connecting", "blocked") and live.get("profile") == Path(path).name:
                return "This config is in use. Saved changes apply the next time you connect."
            return "Ctrl+S saves your changes."

        def changed(*_args):
            is_dirty = dirty()
            save.set_sensitive(is_dirty)
            revert.set_sensitive(is_dirty)
            error = store.validate_profile(path, current()) if current() != state["text"] else ""
            if error:
                show(error, "editor-error")
            elif is_dirty:
                show("Unsaved changes. Ctrl+S saves them.")
            else:
                show(idle_note())

        def do_save():
            text = current()
            if text != state["text"]:
                before = geo.server_host(path)
                try:
                    store.write_profile(path, text)
                except (OSError, ValueError) as exc:
                    show(str(exc), "editor-error")
                    return
                state["text"] = store.read_profile(path)
                if state["text"] != text:
                    buffer.set_text(state["text"])
                if geo.server_host(path) != before:
                    geo.forget_server(path)
                    if path in getattr(self, "_resolving", set()):
                        self.__dict__.setdefault("_resolve_again", set()).add(path)
                store.log_event(f"{Path(path).name}: config edited")
            self._save_alias(path, entry.get_text())
            self.refresh_profiles()
            state["name"] = self._profile_name(path)
            entry.set_text(state["name"])
            dialog.set_title(f"Edit {state['name']}")
            changed()
            show(("Saved. " + idle_note().replace("Ctrl+S saves your changes.", "")).strip(), "editor-ok")

        def do_revert():
            buffer.set_text(state["text"])
            entry.set_text(state["name"])
            changed()

        def confirm_close():
            if not dirty():
                return True
            ask = self._new_dialog("Unsaved changes", dialog)
            for name in dialog.get_style_context().list_classes():
                ask.get_style_context().add_class(name)
            area = ask.get_content_area()
            area.set_border_width(14)
            area.set_spacing(12)
            label = Gtk.Label(label=messages.DISCARD_EDITS, xalign=0)
            label.set_line_wrap(True)
            label.set_max_width_chars(42)
            area.pack_start(label, False, False, 0)
            self._dialog_actions(ask, "Keep editing", "Discard")
            ask.show_all()
            discard = ask.run() == Gtk.ResponseType.OK
            ask.destroy()
            return discard

        def on_key(_widget, event):
            if event.state & Gdk.ModifierType.CONTROL_MASK and Gdk.keyval_to_lower(event.keyval) == Gdk.KEY_s:
                if dirty():
                    do_save()
                return True
            return False

        buttons = Gtk.Box(spacing=8)
        revert = self._dialog_button("Revert", do_revert)
        close = self._dialog_button("Close", lambda: dialog.response(Gtk.ResponseType.CLOSE))
        save = self._dialog_button("Save", do_save, True)
        buttons.pack_start(revert, True, True, 0)
        buttons.pack_start(close, True, True, 0)
        buttons.pack_start(save, True, True, 0)
        box.pack_start(buttons, False, False, 0)

        buffer.connect("changed", changed)
        entry.connect("changed", changed)
        dialog.connect("key-press-event", on_key)
        changed()
        dialog.show_all()
        view.grab_focus()
        entry.select_region(0, 0)
        while True:
            dialog.run()
            if confirm_close():
                break
        dialog.destroy()

    def toggle_connection(self):
        if self.busy:
            if getattr(self, "_attempt_active", False):
                self.cancel_connection()
            return
        state = backend.read_status().get("state")
        if state in ("connected", "connecting", "blocked"):
            self.disconnect()
        else:
            self.connect_selected()

    def _profile_name(self, path):
        for item in self.profiles:
            if item["path"] == path:
                return item["name"]
        return Path(path).stem if path else "this server"

    def _display_name(self, filename):
        for item in self.profiles:
            if item["file"] == filename:
                return item["name"]
        return filename

    def _active_profile_path(self):
        status = backend.read_status()
        name = status.get("profile") or ""
        for item in self.profiles:
            if name and (item["file"] == name or Path(item["path"]).stem == name):
                return item["path"]
        return self.selected or self.settings.get("last_profile") or ""

    def _confirm_action(self, path, kind, message, action_label):
        if not store.asks_prompt(self.settings, path, kind):
            return True
        if not self.window.get_visible():
            self.show_window()
        dialog = self._new_dialog("Negroblip", self.window)
        dialog.get_style_context().add_class("negroblip-dialog")
        if getattr(self, "_live", False):
            dialog.get_style_context().add_class("negroblip-live")
        self._dialog_actions(dialog, "Cancel", action_label)
        box = dialog.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)
        label = Gtk.Label(label=message, xalign=0)
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        box.pack_start(label, False, False, 0)
        dont = Gtk.CheckButton(label="Don't ask again")
        dont.get_style_context().add_class("form-check")
        box.pack_start(dont, False, False, 0)
        dialog.show_all()
        accepted = dialog.run() == Gtk.ResponseType.OK
        if accepted and dont.get_active() and path:
            store.set_prompt(self.settings, path, kind, False)
            store.save_settings(self.settings)
        dialog.destroy()
        return accepted

    def connect_selected(self, confirm=True):
        if self.busy:
            return
        if not self.selected:
            self._error(messages.NO_PROFILE)
            return
        if self._net_state != "online":
            self._check_network(force=True)
            if confirm:
                self._error(messages.OFFLINE_BODY.replace("{detail}", self._net_detail), messages.OFFLINE_HEADING)
            else:
                self._pending_auto = True
            return
        if not Path(self.selected).is_file():
            self.refresh_profiles()
            self._error("That config file is missing. Import it again in Settings.")
            return
        if confirm:
            name = self._profile_name(self.selected)
            reconnect = bool((self.settings.get("last_connected") or {}).get(self.selected))
            verb = "Reconnect" if reconnect else "Connect"
            if not self._confirm_action(self.selected, "reconnect", messages.CONNECT_CONFIRM.replace("{verb}", verb).replace("{name}", name), verb):
                return
        if self.busy or self._net_state != "online":
            return
        if not Path(backend.helper_path()).is_file():
            self._ask_access()
            if not Path(backend.helper_path()).is_file():
                return
        elif backend.helper_outdated() and not getattr(self, "_skip_helper_update", False):
            self._offer_helper_update()
        auth = "-"
        try:
            if store.needs_auth(self.selected):
                creds = self._ask_auth()
                if not creds:
                    return
                auth = str(store.write_auth(*creds))
            self.settings["last_profile"] = self.selected
            store.save_settings(self.settings)
            self.split["enabled"] = bool(self.settings.get("split_enabled"))
            store.save_split(self.split)
        except OSError as exc:
            store.clear_auth()
            self._error(f"Could not prepare the connection: {exc.strerror or exc}")
            return
        profile = self.selected
        kill_switch = bool(self.settings.get("kill_switch"))
        isolate = bool(self.settings.get("isolate_subnet"))
        split_path = str(store.SPLIT) if self.split.get("enabled") else ""
        auth_path = "" if auth == "-" else auth
        wan_check = store.wan_check_enabled(self.settings, profile)
        retries = max(0, min(10, int(self.settings.get("retries", 3))))
        self._cancel_event = threading.Event()
        self._attempt_id = ""
        self._attempt_active = True
        self._attempt_note = ""
        self._failure = None
        name = self._profile_name(profile)

        def attempt_loop():
            total = retries + 1
            for number in range(1, total + 1):
                if self._cancel_event.is_set():
                    break
                attempt = secrets.token_hex(8)
                self._attempt_id = attempt
                self._attempt_note = "" if number == 1 else f"Retry {number - 1} of {retries}"
                store.log_event(f"{name}: attempt {number}/{total} started")
                try:
                    backend.connect(profile, kill_switch, split_path, auth_path, wan_check, attempt, isolate)
                except Exception as exc:
                    status = backend.read_status()
                    if isinstance(exc, TimeoutError):
                        try:
                            backend.cancel(attempt)
                            time.sleep(1)
                            backend.disconnect()
                        except Exception:
                            pass
                        self._failure = (str(exc), number)
                        raise RuntimeError(str(exc)) from None
                    if isinstance(exc, (PermissionError, FileNotFoundError)):
                        self._failure = (str(exc), number)
                        raise RuntimeError(str(exc)) from None
                    if self._cancel_event.is_set() or status.get("reason") == "cancelled":
                        break
                    if not network.uplink()[0]:
                        text = "Your network connection dropped while connecting."
                        store.log_event(f"{name}: {text}")
                        self._failure = (text, number)
                        GLib.idle_add(lambda: (self._check_network(force=True), False)[1])
                        raise RuntimeError(text) from None
                    reason = status.get("reason") or ""
                    text = messages.failure_text(reason, status.get("reason_value"), str(exc))
                    store.log_event(f"{name}: attempt {number}/{total} failed: {text}")
                    if reason in messages.NO_RETRY or number == total:
                        self._failure = (text, number)
                        raise RuntimeError(text) from None
                    self._attempt_note = f"Retrying in a moment ({number} of {retries})"
                    if self._cancel_event.wait(1.5):
                        break
                    continue
                if self._cancel_event.is_set():
                    break
                store.log_event(f"{name}: connected on attempt {number}/{total}")
                return
            state = backend.read_status().get("state")
            if state in ("connected", "connecting", "blocked"):
                backend.disconnect()
            store.log_event(f"{name}: connection attempt cancelled and cleaned up")

        self._run_in_background("Connecting", attempt_loop, store.clear_auth)

    def cancel_connection(self):
        if not getattr(self, "_attempt_active", False) or self._cancel_event.is_set():
            return
        self._cancel_event.set()
        store.log_event(f"{self._profile_name(self.selected)}: cancel requested")
        self._busy_label = "Cancelling"
        self.status_label.set_text("Cancelling")
        self.connect_btn.set_sensitive(False)
        attempt = self._attempt_id

        def send():
            try:
                backend.cancel(attempt)
            except Exception as exc:
                store.log_event(f"cancel request failed: {exc}")

        if attempt:
            threading.Thread(target=send, daemon=True).start()

    def _offer_helper_update(self):
        dialog = self._new_dialog("Update NegroBlip helper", self.window)
        dialog.get_style_context().add_class("negroblip-dialog")
        self._dialog_actions(dialog, "Later", "Update")
        box = dialog.get_content_area()
        box.set_border_width(14)
        label = Gtk.Label(label=messages.UPDATE_BODY, xalign=0)
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        box.pack_start(label, False, False, 0)
        dialog.show_all()
        accepted = dialog.run() == Gtk.ResponseType.OK
        dialog.destroy()
        if not accepted or not self._grant_access():
            self._skip_helper_update = True

    def _run_in_background(self, label, action, cleanup=None):
        self.busy = True
        self._busy_label = label
        self.status_label.set_text(label)
        if label == "Connecting":
            self.connect_btn.set_label("Cancel")
            self._set_connect_style(True)
            self.connect_btn.set_sensitive(True)
            self.detail_label.set_text("Preparing the connection.")
        else:
            self.connect_btn.set_sensitive(False)

        def finish(error):
            if cleanup:
                self._guard(cleanup)
            self.busy = False
            self._attempt_active = False
            self._attempt_note = ""
            self.connect_btn.set_sensitive(True)
            self.refresh_status()
            if error:
                failure = getattr(self, "_failure", None)
                if label == "Connecting" and failure:
                    text, attempts = failure
                    body = messages.ERROR_DIALOG_BODY.replace("{message}", text).replace("{attempts}", str(attempts))
                    self._error(body, messages.ERROR_DIALOG_HEADING)
                else:
                    self._error(error)
            return False

        def worker():
            error = ""
            try:
                action()
            except Exception as exc:
                error = str(exc) or messages.HELPER_FAILED
            GLib.idle_add(finish, error)

        threading.Thread(target=worker, daemon=True).start()

    def disconnect(self, confirm=True):
        if self.busy:
            return
        path = self._active_profile_path()
        if confirm:
            name = self._profile_name(path)
            if not self._confirm_action(path, "disconnect", messages.DISCONNECT_CONFIRM.replace("{name}", name), "Disconnect"):
                return
        if self.busy:
            return
        self._warp_retry_at = 0
        self._run_in_background("Disconnecting", backend.disconnect)

    def _icon_pixbufs(self, live=False):
        pixbufs = []
        prefix = "negroblip-live" if live else "negroblip"
        for size in (16, 22, 24, 32, 48, 64, 128):
            path = ICON_DIR / f"{prefix}-{size}.png"
            if path.exists():
                pixbufs.append(GdkPixbuf.Pixbuf.new_from_file(str(path)))
        return pixbufs

    def _format_rate(self, value):
        units = ("B/s", "KB/s", "MB/s", "GB/s")
        size = float(max(0, value))
        for unit in units:
            if size < 1024 or unit == units[-1]:
                if unit == "B/s":
                    return f"{int(size)} {unit}"
                return f"{size:.1f} {unit}"
            size /= 1024

    def _format_bytes(self, value):
        units = ("B", "KB", "MB", "GB", "TB")
        size = float(max(0, value))
        for unit in units:
            if size < 1024 or unit == units[-1]:
                if unit == "B":
                    return f"{int(size)} {unit}"
                return f"{size:.1f} {unit}"
            size /= 1024

    def _format_duration(self, seconds):
        seconds = max(0, int(seconds))
        hours, rem = divmod(seconds, 3600)
        minutes, secs = divmod(rem, 60)
        if hours:
            return f"{hours}h {minutes:02d}m {secs:02d}s"
        if minutes:
            return f"{minutes}m {secs:02d}s"
        return f"{secs}s"

    def _format_handshake(self, stamp):
        if not stamp:
            return "No handshake yet"
        age = max(0, int(time.time()) - int(stamp))
        if age < 2:
            return "Just now"
        return f"{self._format_duration(age)} ago"

    def _draw_graph(self, widget, cr):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        if getattr(self, "_live", False):
            cr.set_source_rgb(0.03, 0.08, 0.04)
        else:
            cr.set_source_rgb(0.08, 0.03, 0.03)
        cr.rectangle(0, 0, width, height)
        cr.fill()
        samples = list(self.rates)
        if len(samples) < 2:
            return False
        peak = max(max(rx, tx) for rx, tx in samples) or 1
        def point(index, value):
            x = index * (width - 8) / (len(samples) - 1) + 4
            y = height - 6 - (value / peak) * (height - 14)
            return x, y
        down = (0.18, 0.92, 0.38) if getattr(self, "_live", False) else (1.0, 0.22, 0.22)
        for series, color in ((0, down), (1, (1.0, 1.0, 1.0))):
            cr.set_source_rgba(color[0], color[1], color[2], 0.18)
            cr.move_to(4, height - 4)
            for index, sample in enumerate(samples):
                cr.line_to(*point(index, sample[series]))
            cr.line_to(width - 4, height - 4)
            cr.close_path()
            cr.fill()
            cr.set_source_rgb(*color)
            cr.set_line_width(2)
            for index, sample in enumerate(samples):
                x, y = point(index, sample[series])
                if index == 0:
                    cr.move_to(x, y)
                else:
                    cr.line_to(x, y)
            cr.stroke()
        return False

    def _update_stats(self, status, state):
        visible = state in ("connected", "blocked")
        if visible:
            for widget in self._handshake_row:
                widget.set_visible(status.get("kind") == "wireguard")
            self.gate.set_size_request(100, 92)
            self.stats.show()
            self.stats.show_all()
        else:
            self.gate.set_size_request(112, 108)
            self.stats.hide()
        mode = f"connected-{status.get('kind')}" if visible else "idle"
        if mode != getattr(self, "_layout_mode", None):
            self._layout_mode = mode
            if self.window.get_visible():
                self._fit_window(visible)
        if not visible:
            self.rates.clear()
            self._last_counters = None
            self._connected_seen = 0
            return
        iface = status.get("iface") or ""
        counters = backend.iface_bytes(iface)
        if counters is None:
            counters = (int(status.get("rx_bytes") or 0), int(status.get("tx_bytes") or 0))
        now = time.time()
        rx_rate = tx_rate = 0
        if self._last_counters:
            prev_rx, prev_tx, prev_t = self._last_counters
            elapsed = max(0.2, now - prev_t)
            rx_rate = max(0, counters[0] - prev_rx) / elapsed
            tx_rate = max(0, counters[1] - prev_tx) / elapsed
        self._last_counters = (counters[0], counters[1], now)
        self.rates.append((rx_rate, tx_rate))
        self.down_label.set_text("↓ " + self._format_rate(rx_rate))
        self.up_label.set_text("↑ " + self._format_rate(tx_rate))
        self.graph.queue_draw()

        started = int(status.get("connected_at") or 0)
        if not started:
            if not self._connected_seen:
                self._connected_seen = int(now)
            started = self._connected_seen
        addresses = status.get("addresses") or backend.iface_addresses(iface)
        endpoint = status.get("endpoint") or ""
        if not endpoint and status.get("endpoints"):
            endpoint = status["endpoints"][0]
        kind = status.get("kind") or ""
        self.info_values["Protocol"].set_text({"wireguard": "WireGuard", "openvpn": "OpenVPN"}.get(kind, kind or "—"))
        self.info_values["Interface"].set_text(iface or "—")
        self.info_values["Address"].set_text(", ".join(addresses) if addresses else "—")
        self.info_values["Endpoint"].set_text(endpoint or "—")
        self.info_values["Connected"].set_text(self._format_duration(now - started))
        if kind == "wireguard":
            self.info_values["Handshake"].set_text(self._format_handshake(status.get("handshake")))
        if state == "connected":
            self._track_latency(status)
            self._track_ip(status)
        self.info_values["Transfer"].set_text(
            f"↓ {self._format_bytes(counters[0])}    ↑ {self._format_bytes(counters[1])}"
        )

    def _set_connect_style(self, stop):
        style = self.connect_btn.get_style_context()
        if stop:
            style.remove_class("connect")
            style.add_class("connect-stop")
        else:
            style.remove_class("connect-stop")
            style.add_class("connect")

    def _idle_detail(self, status):
        reason = status.get("reason") or ""
        if reason == "cancelled":
            return messages.CANCELLED_TEXT
        detail = status.get("detail") or ""
        if status.get("state") == "error" and detail:
            text = messages.failure_text(reason, status.get("reason_value"), detail)
            override = messages.WINDOW_FAILURES.get(reason)
            if override:
                text = override.replace("{value}", status.get("reason_value") or "")
            return messages.WINDOW_FAILURE_TEXT.replace("{message}", text)
        return detail or "Traffic is using the normal connection."

    def refresh_status(self):
        status = backend.read_status()
        self._status = status
        state = status.get("state", "disconnected")
        if (state == "connected" and status.get("iface") and not backend.iface_exists(status["iface"])
                and time.time() - (status.get("updated") or time.time()) > 30):
            self._missing = getattr(self, "_missing", 0) + 1
            if self._missing == 8 and not self.busy and backend.has_access():
                store.log_event("stale connected status; cleaning up")
                self._run_in_background("Disconnecting", backend.disconnect)
        else:
            self._missing = 0
        for name in ("status-off", "status-on", "status-bad", "status-wait"):
            self.status_label.get_style_context().remove_class(name)
        if state == "connected":
            self._remember_connection(status)
            self.status_label.set_text("Connected")
            self.status_label.get_style_context().add_class("status-on")
            self.detail_label.set_text(f"{status.get('kind', 'VPN')} · {status.get('iface', '')}")
            self.connect_btn.set_label("Disconnect")
            self._set_connect_style(True)
            icon = ICON_CONNECTED
        elif state == "blocked":
            self.status_label.set_text("Blocked")
            self.status_label.get_style_context().add_class("status-bad")
            self.detail_label.set_text(status.get("detail") or "Kill switch is blocking WAN traffic.")
            self.connect_btn.set_label("Disconnect")
            self._set_connect_style(True)
            icon = ICON_BLOCKED
        elif state == "connecting":
            self.status_label.set_text("Connecting")
            self.status_label.get_style_context().add_class("status-wait")
            self.detail_label.set_text(status.get("detail") or "Opening the gate.")
            self.connect_btn.set_label("Disconnect")
            self._set_connect_style(True)
            icon = ICON
        else:
            self.status_label.set_text("Disconnected")
            self.status_label.get_style_context().add_class("status-off")
            self.detail_label.set_text(self._idle_detail(status))
            self.connect_btn.set_label("Connect")
            self._set_connect_style(False)
            icon = ICON
        if self.busy:
            busy_label = getattr(self, "_busy_label", "Working")
            if busy_label == "Connecting" and state == "connecting" and status.get("detail"):
                busy_label = "Verifying" if "Checking internet" in status["detail"] or "handshake" in status["detail"] else busy_label
            self.status_label.set_text(busy_label)
            if getattr(self, "_attempt_active", False):
                self.connect_btn.set_label("Cancel")
                self._set_connect_style(True)
                detail = status.get("detail") if state == "connecting" else "Preparing the connection."
                if busy_label == "Cancelling":
                    detail = "Stopping the attempt and cleaning up."
                elif self._attempt_note:
                    detail = f"{self._attempt_note} · {detail}"
                self.detail_label.set_text(detail or "Preparing the connection.")
        self._apply_network(state)
        self._draw_state = state if state in ("connected", "blocked", "connecting") else "disconnected"
        self._set_live(state == "connected")
        self.gate.queue_draw()
        self._update_stats(status, state)
        self.kill_badge.set_text("Kill switch on" if self.settings.get("kill_switch") else "Kill switch off")
        self.split_badge.set_text("Split tunnel on" if self.settings.get("split_enabled") else "Split tunnel off")
        previous = getattr(self, "_last_state", None)
        if previous != state:
            self._refresh_location()
            if state == "connected":
                self._start_warp()
            elif previous == "connected":
                self._stop_warp()
        self._watch_warp(state)
        self._guard(self._update_presence, status, state)
        if state == "connected":
            self._live_profile = self._active_profile_path()
        elif previous == "connected" and getattr(self, "_live_profile", None):
            self.settings.setdefault("last_connected", {})[self._live_profile] = int(time.time())
            store.save_settings(self.settings)
            self._live_profile = None
            self._refresh_last_connected()
        if previous and previous != state and self.settings.get("notifications"):
            self._notify(state, status)
        self._last_state = state
        try:
            self.sni.set_icon(icon)
            tip = (state, status.get("profile"), self._net_state)
            if tip != getattr(self, "_tip", None):
                self._tip = tip
                self.sni.NewToolTip()
        except Exception:
            pass
        return True

    def _update_presence(self, status, state):
        rpc = getattr(self, "_presence", None)
        if not self.settings.get("discord_presence", True):
            if rpc is not None:
                rpc.update(None)
            return
        if rpc is None:
            rpc = self._presence = presence.Presence()
        if getattr(self, "_attempt_active", False) and state != "connected":
            state = "connecting"
        path = self._active_profile_path() if state in ("connected", "blocked") else (self.selected or "")
        server = self._profile_name(path) if path else ""
        info = geo.location_info(path) if path and state == "connected" else None
        location = geo.location_text(info) if info else ""
        kind = {"wireguard": "WireGuard", "openvpn": "OpenVPN"}.get(status.get("kind") or "", "")
        activity = presence.build(state, server, "" if location == "--" else location, kind,
                                  status.get("connected_at") or 0, backend.iface_exists("nwarp0") and not self._warp_busy,
                                  self._net_state != "online")
        rpc.update(activity, self.settings.get("discord_app_id", ""))

    def _set_live(self, live):
        live = bool(live)
        if getattr(self, "_live", None) == live and getattr(self, "_live_applied", False):
            return
        self._live = live
        self._live_applied = True
        for widget in (self.window, self.root):
            style = widget.get_style_context()
            if live:
                style.add_class("negroblip-live")
            else:
                style.remove_class("negroblip-live")
        self.mark.set_from_pixbuf(self._logo_pixbuf(34, live=live))
        self._apply_window_icon(live)
        self.hero.queue_draw()
        self.gate.queue_draw()
        self.graph.queue_draw()

    def _apply_window_icon(self, live):
        pixbufs = self._icon_pixbufs(live)
        self.window.set_icon_list(pixbufs)
        gdk_window = self.window.get_window()
        if gdk_window is not None:
            gdk_window.set_icon_list(pixbufs)
            set_window_class(self.window, DOCK_CLASS_LIVE if live else DOCK_CLASS)

    def _form_group(self, page, title=None):
        if title:
            label = Gtk.Label(label=title.upper(), xalign=0)
            label.get_style_context().add_class("group-title")
            page.pack_start(label, False, False, 0)
        group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        group.get_style_context().add_class("form-group")
        page.pack_start(group, False, False, 0)
        return group

    def _form_row(self, group, title, control, hint=""):
        if group.get_children():
            sep = Gtk.Box()
            sep.get_style_context().add_class("form-sep")
            group.pack_start(sep, False, False, 0)
        row = Gtk.Box(spacing=12)
        row.get_style_context().add_class("form-row")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_valign(Gtk.Align.CENTER)
        label = Gtk.Label(label=title, xalign=0)
        label.set_line_wrap(True)
        label.get_style_context().add_class("stat-value")
        text.pack_start(label, False, False, 0)
        if hint:
            sub = Gtk.Label(label=hint, xalign=0)
            sub.set_line_wrap(True)
            sub.set_max_width_chars(44)
            sub.get_style_context().add_class("stat-key")
            text.pack_start(sub, False, False, 0)
        row.pack_start(text, True, True, 0)
        control.set_valign(Gtk.Align.CENTER)
        row.pack_end(control, False, False, 0)
        group.pack_start(row, False, False, 0)
        return control

    def _form_switch(self, group, title, active, hint=""):
        live = getattr(self, "_live", False)
        accent = (0.1, 0.69, 0.28) if live else (0.88, 0.12, 0.12)
        off = (0.12, 0.25, 0.15) if live else (0.28, 0.12, 0.12)
        switch = FormSwitch(active, accent, off)
        return self._form_row(group, title, switch, hint)

    def _sync_isolation(self, enabled):
        if backend.read_status().get("state") != "connected" or backend.helper_outdated():
            return

        def work():
            try:
                backend.set_isolation(enabled)
                store.log_event(f"subnet isolation {'enabled' if enabled else 'disabled'}")
            except Exception as exc:
                GLib.idle_add(lambda e=str(exc): (self._error(e), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def _sync_live(self, label, action):
        if backend.read_status().get("state") != "connected" or backend.helper_outdated():
            return

        def work():
            try:
                action()
                store.log_event(f"{label} updated")
            except Exception as exc:
                GLib.idle_add(lambda e=str(exc): (self._error(e), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def open_settings(self, *_args):
        if getattr(self, "_settings_open", False):
            return
        self._settings_open = True
        try:
            self._open_settings()
        finally:
            self._settings_open = False

    def _open_settings(self):
        dialog = Gtk.Dialog(title="NegroBlip settings", parent=self.window, modal=True)
        dialog.get_action_area().set_no_show_all(True)
        dialog.get_action_area().hide()
        dialog.set_default_size(720, 580)
        dialog.set_size_request(620, 460)
        dialog.set_icon_list(self.window.get_icon_list())
        style = dialog.get_style_context()
        style.add_class("negroblip-dialog")
        live = getattr(self, "_live", False)
        if live:
            style.add_class("negroblip-live")

        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_decoration_layout(":close")
        header.set_title("NegroBlip Settings")
        header.get_style_context().add_class("settings-header")
        header.pack_start(Gtk.Image.new_from_pixbuf(self._logo_pixbuf(26, live=live)))
        dialog.set_titlebar(header)

        area = dialog.get_content_area()
        area.set_spacing(0)
        body = Gtk.Box()
        area.pack_start(body, True, True, 0)

        nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        nav.set_size_request(170, -1)
        nav.get_style_context().add_class("settings-nav")
        body.pack_start(nav, False, False, 0)

        stack = Gtk.Stack()
        stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        stack.set_transition_duration(120)
        body.pack_start(stack, True, True, 0)

        nav_buttons = {}

        def show_page(key):
            self._settings_page = key
            stack.set_visible_child_name(key)
            for name, button in nav_buttons.items():
                button.handler_block_by_func(on_nav)
                button.set_active(name == key)
                button.handler_unblock_by_func(on_nav)

        def on_nav(button):
            show_page(button.key)

        def add_page(key, title, icon, caption, scroll=True):
            button = Gtk.ToggleButton()
            button.key = key
            button.get_style_context().add_class("nav-btn")
            inner = Gtk.Box(spacing=10)
            inner.pack_start(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU), False, False, 0)
            inner.pack_start(Gtk.Label(label=title, xalign=0), True, True, 0)
            button.add(inner)
            button.connect("toggled", on_nav)
            nav_buttons[key] = button
            nav.pack_start(button, False, False, 0)

            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            page.set_border_width(18)
            heading = Gtk.Label(label=title, xalign=0)
            heading.get_style_context().add_class("page-title")
            page.pack_start(heading, False, False, 0)
            sub = Gtk.Label(label=caption, xalign=0)
            sub.set_line_wrap(True)
            sub.get_style_context().add_class("muted")
            page.pack_start(sub, False, False, 0)
            if scroll:
                holder = Gtk.ScrolledWindow()
                holder.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
                holder.add(page)
                stack.add_named(holder, key)
            else:
                stack.add_named(page, key)
            return page

        # Servers
        servers = add_page("servers", "Servers", "network-server-symbolic", "Choose the server Connect uses, or edit, rename and delete your configs.")
        group = self._form_group(servers, "Your servers")
        self._settings_list = Gtk.ListBox()
        self._settings_list.get_style_context().add_class("server-list")
        self._settings_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._settings_list.connect("row-selected", self._on_profile)
        server_scroll = self._settings_list
        server_scroll.set_margin_top(6)
        server_scroll.set_margin_bottom(2)
        group.pack_start(server_scroll, False, False, 0)
        empty = Gtk.Label(label="No servers yet", xalign=0)
        empty.get_style_context().add_class("muted")
        empty.set_no_show_all(True)
        group.pack_start(empty, False, False, 0)
        self._fill_profile_list(self._settings_list)

        import_btn = Gtk.Button(label="Import profile")
        import_btn.get_style_context().add_class("side-btn")
        import_btn.set_halign(Gtk.Align.START)
        servers.pack_start(import_btn, False, False, 0)

        options_title = Gtk.Label(label="OPTIONS FOR SELECTED SERVER", xalign=0)
        options_title.get_style_context().add_class("group-title")
        options_title.set_no_show_all(True)
        servers.pack_start(options_title, False, False, 0)
        options = Gtk.Stack()
        options.set_homogeneous(False)
        servers.pack_start(options, False, False, 0)
        prompt_checks = {}
        self._settings_names = {}

        def sync_servers(*_):
            if getattr(self, "_settings_list", None) is None:
                return
            current = {item["path"] for item in self.profiles}
            for path in [p for p in prompt_checks if p not in current]:
                prompt_checks.pop(path)
                holder = options.get_child_by_name(path)
                if holder is not None:
                    holder.destroy()
            for item in self.profiles:
                path = item["path"]
                if path in prompt_checks:
                    continue
                holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
                opts = self._form_group(holder)
                wan = self._form_switch(opts, "Verify internet access", store.wan_check_enabled(self.settings, path),
                                        "Check that traffic reaches the internet before routing through this server.")
                again = self._form_switch(opts, "Ask before reconnecting", store.asks_prompt(self.settings, path, "reconnect"))
                stop = self._form_switch(opts, "Ask before disconnecting", store.asks_prompt(self.settings, path, "disconnect"))
                prompt_checks[path] = (again, stop, wan)
                holder.show_all()
                options.add_named(holder, path)
            has = bool(self.profiles)
            empty.set_visible(not has)
            server_scroll.set_visible(has)
            options_title.set_visible(has)
            options.set_visible(has)
            if not has:
                self._settings_names = {}
            if self.selected in prompt_checks:
                options.set_visible_child_name(self.selected)
                options_title.set_text(f"OPTIONS FOR {self._profile_name(self.selected).upper()}")
                self._settings_names = {self.selected: options_title}

        def do_import(*_):
            self.import_profile(parent=dialog)
            sync_servers()

        import_btn.connect("clicked", do_import)
        self._sync_servers = sync_servers
        self._settings_list.connect("row-selected", lambda *_: GLib.idle_add(lambda: (sync_servers(), False)[1]))

        # Connection
        connection = add_page("connection", "Connection", "network-vpn-symbolic", "How NegroBlip connects and protects your traffic.")
        group = self._form_group(connection, "Protection")
        kill = self._form_switch(group, "Kill switch", self.settings.get("kill_switch"),
                                 "Block WAN traffic if the tunnel drops. Local network access stays available.")
        isolate = self._form_switch(group, "Isolate private subnet", self.settings.get("isolate_subnet"),
                                    "Drop all traffic from the VPN's private subnet that doesn't come from the gateway.")
        group = self._form_group(connection, "Connecting")
        retries = Gtk.SpinButton.new_with_range(0, 10, 1)
        retries.set_value(int(self.settings.get("retries", 3)))
        retries.get_style_context().add_class("history-spin")
        self._form_row(group, "Retries", retries, "How many times to retry after a failed connection.")
        relaunch = self._form_switch(group, "Connect on launch", self.settings.get("connect_on_launch"),
                                     "Connect the last server when NegroBlip starts.")
        group = self._form_group(connection, "Cloudflare WARP")
        warp_ready = backend.read_status().get("state") == "connected"
        warp_hint = (f"Split TCP/UDP ports {warp.PORTS} through WARP while connected." if warp_ready
                     else "Connect to a server first to split traffic through WARP.")
        warp_switch = self._form_switch(group, "WARP port routing", warp_ready and self.settings.get("warp_routing", True),
                                        warp_hint)
        warp_switch.get_parent().set_sensitive(warp_ready)
        if warp_ready and self._warp_error:
            warp_switch.set_tooltip_text(self._warp_error)

        # Split tunnel
        tunnel = add_page("split", "Split tunnel", "call-split-symbolic" if Gtk.IconTheme.get_default().has_icon("call-split-symbolic")
                          else "network-workgroup-symbolic", "Let chosen apps use your normal connection.", scroll=False)
        group = self._form_group(tunnel)
        split = self._form_switch(group, "Enable split tunnel", self.settings.get("split_enabled"),
                                  "Selected apps bypass the VPN.")
        search = Gtk.SearchEntry()
        search.set_placeholder_text("Search apps")
        search.get_style_context().add_class("editor-entry")
        tunnel.pack_start(search, False, False, 0)
        app_list = Gtk.ListBox()
        app_list.set_selection_mode(Gtk.SelectionMode.NONE)
        app_list.get_style_context().add_class("server-list")
        bypass = set(self.split.get("bypass", []))
        checks = []
        for item in sorted(apps.list_apps(), key=lambda i: (i["binary"] not in bypass, i["name"].lower())):
            check = Gtk.CheckButton(label=item["name"])
            check.get_style_context().add_class("form-check")
            check.binary = item["binary"]
            check.set_active(item["binary"] in bypass)
            check.set_margin_top(3)
            check.set_margin_bottom(3)
            checks.append(check)
            row = Gtk.ListBoxRow()
            row.add(check)
            row.search = item["name"].lower()
            app_list.add(row)
        app_list.set_filter_func(lambda row: search.get_text().strip().lower() in row.search)
        search.connect("search-changed", lambda *_: app_list.invalidate_filter())
        app_scroll = Gtk.ScrolledWindow()
        app_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        app_scroll.add(app_list)
        app_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        app_frame.get_style_context().add_class("form-group")
        app_frame.pack_start(app_scroll, True, True, 4)
        tunnel.pack_start(app_frame, True, True, 0)
        app_frame.set_sensitive(split.get_active())
        split.connect("notify::active", lambda sw, _p: app_frame.set_sensitive(sw.get_active()))

        # General
        general = add_page("general", "General", "preferences-system-symbolic", "Startup, notifications, and Discord.")
        group = self._form_group(general, "Behavior")
        start = self._form_switch(group, "Start with Windows" if WINDOWS else "Start with desktop", self.settings.get("launch_at_startup"),
                                  "Launch NegroBlip when you log in.")
        notes = self._form_switch(group, "Desktop notifications", self.settings.get("notifications"),
                                  "Show a notification when the connection changes.")
        group = self._form_group(general, "Discord")
        rpc = getattr(self, "_presence", None)
        discord = self._form_switch(group, "Rich presence", self.settings.get("discord_presence", True),
                                    f"Show your VPN status in Discord or Vesktop. {rpc.status if rpc else ''}".strip())
        app_id = Gtk.Entry()
        app_id.set_text(self.settings.get("discord_app_id", ""))
        app_id.set_placeholder_text("Default")
        app_id.set_width_chars(20)
        app_id.get_style_context().add_class("editor-entry")
        self._form_row(group, "Application ID", app_id, "Optional. Leave empty to use the default.")

        # System
        system = add_page("system", "System", "computer-symbolic", "Permissions and system health.")
        group = self._form_group(system, "Permissions")
        had_access = backend.has_access()
        access = self._form_switch(group, "Approval-free connections" if WINDOWS else "Password-free connections", had_access,
                                   "Manage VPN connections without asking for administrator approval." if WINDOWS
                                   else "Manage VPN connections without asking for your password.")
        group = self._form_group(system, "Health")
        check_btn = Gtk.Button(label="Run check")
        check_btn.get_style_context().add_class("side-btn")
        check_btn.connect("clicked", lambda *_: self.open_system_check(parent=dialog))
        self._form_row(group, "System check", check_btn, "Check dependencies, test your WAN MTU, and apply optimizations.")

        footer = Gtk.Box(spacing=8)
        footer.get_style_context().add_class("settings-footer")
        hint = Gtk.Label(label="Options apply when you save. Server changes apply right away.", xalign=0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("stat-key")
        footer.pack_start(hint, True, True, 0)
        footer.pack_start(self._dialog_button("Cancel", lambda: dialog.response(Gtk.ResponseType.CANCEL)), False, False, 0)
        save = self._dialog_button("Save", lambda: dialog.response(Gtk.ResponseType.OK), True)
        save.set_size_request(110, -1)
        footer.pack_start(save, False, False, 0)
        area.pack_start(footer, False, False, 0)

        dialog.show_all()
        sync_servers()
        page = getattr(self, "_settings_page", "servers")
        show_page(page if page in nav_buttons else "servers")
        nav_buttons[self._settings_page].grab_focus()
        saved = dialog.run() == Gtk.ResponseType.OK

        want_access = access.get_active() if saved else had_access
        if saved:
            old_kill = bool(self.settings.get("kill_switch"))
            old_split = (bool(self.settings.get("split_enabled")), sorted(self.split.get("bypass", [])))
            self.settings["retries"] = retries.get_value_as_int()
            self.settings["kill_switch"] = kill.get_active()
            if warp_ready and warp_switch.get_active() != bool(self.settings.get("warp_routing", True)):
                self.settings["warp_routing"] = warp_switch.get_active()
                self._warp_failures = 0
                if warp_switch.get_active():
                    self._start_warp()
                else:
                    self._stop_warp()
            elif warp_ready and warp_switch.get_active() and self._warp_error:
                self._warp_failures = 0
                self._start_warp()
            if isolate.get_active() != bool(self.settings.get("isolate_subnet")):
                self.settings["isolate_subnet"] = isolate.get_active()
                self._sync_isolation(isolate.get_active())
            self.settings["launch_at_startup"] = start.get_active()
            self.settings["connect_on_launch"] = relaunch.get_active()
            self.settings["split_enabled"] = split.get_active()
            self.settings["notifications"] = notes.get_active()
            self.settings["discord_presence"] = discord.get_active()
            entered = app_id.get_text().strip()
            if not entered or entered.isdigit():
                self.settings["discord_app_id"] = entered
            else:
                self._error("The Discord application ID must contain only numbers.")
            for path, (again, stop, wan) in prompt_checks.items():
                store.set_wan_check(self.settings, path, wan.get_active())
                store.set_prompt(self.settings, path, "reconnect", again.get_active())
                store.set_prompt(self.settings, path, "disconnect", stop.get_active())
            store.save_settings(self.settings)
            set_autostart(self.settings["launch_at_startup"])
            self.split = {
                "enabled": self.settings["split_enabled"],
                "bypass": [check.binary for check in checks if check.get_active()],
            }
            try:
                store.save_split(self.split)
            except OSError as exc:
                self._error(f"Could not save split tunnel settings: {exc.strerror or exc}")
            if old_kill != self.settings["kill_switch"]:
                enabled = self.settings["kill_switch"]
                self._sync_live("kill switch", lambda: backend.set_kill_switch(enabled))
            if old_split != (self.settings["split_enabled"], sorted(self.split["bypass"])):
                split_path = str(store.SPLIT) if self.settings["split_enabled"] else ""
                self._sync_live("split tunnel", lambda: backend.refresh_split(split_path))
        self._settings_list = None
        self._sync_servers = None
        self._settings_names = {}
        dialog.destroy()
        if want_access and not had_access:
            self.settings["access_prompted"] = True
            store.save_settings(self.settings)
            self._grant_access()
        elif had_access and not want_access:
            try:
                backend.revoke_access()
            except Exception as exc:
                self._error(str(exc))
        self.window.show_all()
        self._layout_mode = None
        self.refresh_status()
        self._refresh_last_connected()

    def _ask_auth(self):
        dialog = self._new_dialog("OpenVPN sign in", self.window)
        dialog.get_style_context().add_class("negroblip-dialog")
        self._dialog_actions(dialog, "Cancel", "Connect")
        box = dialog.get_content_area()
        box.set_border_width(12)
        prompt = Gtk.Label(label=messages.AUTH_PROMPT, xalign=0)
        prompt.set_line_wrap(True)
        prompt.set_max_width_chars(42)
        box.pack_start(prompt, False, False, 4)
        user = Gtk.Entry()
        user.set_placeholder_text("Username")
        user.get_style_context().add_class("editor-entry")
        password = Gtk.Entry()
        password.get_style_context().add_class("editor-entry")
        password.connect("activate", lambda *_: dialog.response(Gtk.ResponseType.OK))
        password.set_placeholder_text("Password")
        password.set_visibility(False)
        box.pack_start(user, False, False, 4)
        box.pack_start(password, False, False, 4)
        dialog.show_all()
        result = None
        while dialog.run() == Gtk.ResponseType.OK:
            if user.get_text() and password.get_text():
                result = (user.get_text(), password.get_text())
                break
            prompt.set_text("Enter both a username and a password.")
        dialog.destroy()
        return result

    def _notify(self, state, status):
        titles = messages.NOTIFICATIONS
        if state not in titles:
            return
        body = titles[state] if not status.get("profile") else f"{titles[state]} · {self._display_name(status.get('profile'))}"
        self._toast(body)

    def _toast(self, body):
        if not self.settings.get("notifications", True):
            return
        if WINDOWS:
            try:
                if self.sni is not None:
                    self.sni.notify(body)
            except Exception:
                pass
            return
        try:
            import subprocess
            subprocess.Popen(
                ["notify-send", "-i", "negroblip", "Negroblip", body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass

    def _error(self, message, heading=None):
        if getattr(self, "_quitting", False):
            return
        if not self.window.get_visible():
            self.show_window()
        message = str(message or messages.HELPER_FAILED)
        if len(message) > 900:
            message = message[:900] + "…"
        live = getattr(self, "_live", False)
        dialog = self._new_dialog(messages.ERROR_DIALOG_TITLE, self.window)
        dialog.set_default_size(400, -1)
        dialog.set_resizable(False)
        dialog.get_style_context().add_class("negroblip-dialog")
        if live:
            dialog.get_style_context().add_class("negroblip-live")
        box = dialog.get_content_area()
        box.set_border_width(16)
        box.set_spacing(12)
        row = Gtk.Box(spacing=12)
        row.pack_start(Gtk.Image.new_from_pixbuf(self._logo_pixbuf(48, live=live)), False, False, 0)
        title = Gtk.Label(label=heading or messages.GENERIC_ERROR_HEADING, xalign=0)
        title.set_line_wrap(True)
        title.set_max_width_chars(30)
        title.get_style_context().add_class("status-bad")
        row.pack_start(title, True, True, 0)
        box.pack_start(row, False, False, 0)
        accent = Gtk.Box()
        accent.set_size_request(-1, 2)
        accent.get_style_context().add_class("accent-line")
        box.pack_start(accent, False, False, 0)
        body = Gtk.Label(label=message, xalign=0)
        body.set_line_wrap(True)
        body.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        body.set_max_width_chars(46)
        body.set_selectable(True)
        body.set_can_focus(False)
        box.pack_start(body, False, False, 0)
        close = Gtk.Button(label=messages.ERROR_DIALOG_BUTTON)
        close.get_style_context().add_class("connect")
        close.connect("clicked", lambda *_: dialog.response(Gtk.ResponseType.CLOSE))
        box.pack_start(close, False, False, 0)
        dialog.show_all()
        close.grab_focus()
        dialog.run()
        dialog.destroy()


def _single_instance(background):
    """Return a held lock, or signal the running client and return None."""
    if WINDOWS:
        return desktop.single_instance(background)
    import fcntl
    lock_path = store.CONFIG / "app.lock"
    handle = open(lock_path, "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.seek(0)
        pid = handle.read().strip()
        if pid.isdigit() and not background:
            try:
                os.kill(int(pid), signal.SIGUSR1)
            except OSError:
                pass
        handle.close()
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


def main():
    background = "--background" in sys.argv
    GLib.set_prgname(DOCK_CLASS.lower())
    Gdk.set_program_class(DOCK_CLASS)
    store.ensure_dirs()
    lock = _single_instance(background)
    if lock is None:
        return
    store.clear_auth()
    default_hook = sys.excepthook

    def hook(kind, value, tb):
        store.log_event(f"unhandled error: {kind.__name__}: {value}")
        default_hook(kind, value, tb)

    sys.excepthook = hook
    threading.excepthook = lambda args: store.log_event(f"background error: {args.exc_type.__name__}: {args.exc_value}")
    app = NegroblipApp(background=background)
    if WINDOWS:
        lock.listen(lambda: GLib.idle_add(lambda: (app.show_window(), False)[1]))
        if "--selftest" in sys.argv:
            from .win import selftest

            selftest.run(app)
    else:
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: (app.quit(), False)[1])
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: (app.show_window(), True)[1])
    Gtk.main()
