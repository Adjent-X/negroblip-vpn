"""Smoke test used by the Windows build pipeline."""

import json
import os
import sys
import traceback
from pathlib import Path

import cairo
from gi.repository import GLib, Gtk, PangoCairo

from .. import apps, backend, network, preflight, store, ui


def _shot(widget, path):
    alloc = widget.get_allocation()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(alloc.width, 1), max(alloc.height, 1))
    widget.draw(cairo.Context(surface))
    surface.write_to_png(str(path))


def run(app):
    out = Path(sys.argv[sys.argv.index("--selftest") + 1])
    out.mkdir(parents=True, exist_ok=True)
    report = {"errors": []}

    def finish():
        try:
            log = store.LOG.read_text(encoding="utf-8", errors="replace") if store.LOG.exists() else ""
            report["log"] = log
            for line in log.splitlines():
                if any(k in line for k in ("unhandled error", "internal error", "background error",
                                           "startup check", "startup loader failed", "tray unavailable")):
                    report["errors"].append(line)
        finally:
            (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            if app.sni is not None:
                app.sni.remove()
            os._exit(1 if report["errors"] else 0)

    def dialog(name, opener):
        def close():
            for win in Gtk.Window.list_toplevels():
                if isinstance(win, Gtk.Dialog) and win.get_visible():
                    _shot(win, out / f"{name}.png")
                    win.response(Gtk.ResponseType.CANCEL)
                    return False
            return True
        GLib.timeout_add(1500, close)
        try:
            opener()
        except Exception:
            report["errors"].append(f"{name}: {traceback.format_exc()}")

    def step():
        if getattr(app, "splash", None) is not None:
            return True
        try:
            app.settings["access_prompted"] = True
            report["tray"] = app.tray_ok
            report["access"] = backend.has_access()
            report["network"] = network.check()
            report["apps"] = len(apps.list_apps())
            report["checks"] = [i["key"] for i in getattr(app.checks, "issues", [])]
            families = {f.get_name() for f in PangoCairo.font_map_get_default().list_families()}
            report["fonts"] = sorted(f for f in families if f in ("Quicksand", "Lato"))
            report["font_files"] = [f.name for f in (ui.APP_DIR / "fonts").glob("*")]
            report["font_map"] = type(PangoCairo.font_map_get_default()).__name__
            theme = Gtk.IconTheme.get_default()
            report["icons"] = theme.has_icon("preferences-system-symbolic")
            report["date"] = ui._date("%b %-d, %Y, %-I:%M %p", 1700000000)
            for key in ("tray", "access", "apps", "icons"):
                if not report[key]:
                    report["errors"].append(f"{key} missing")
            if len(report["fonts"]) < 2:
                report["errors"].append("fonts missing")
            _shot(app.window, out / "main.png")
            app.sni.notify("Self test")
            app.sni.NewToolTip()
            ui._set_autostart(True)
            ui._set_autostart(False)
            profile = store.PROFILES / "selftest.conf"
            profile.write_text("[Interface]\nPrivateKey = " + "A" * 43 + "=\nAddress = 10.0.0.2/32\n\n[Peer]\n"
                               "PublicKey = " + "B" * 43 + "=\nAllowedIPs = 0.0.0.0/0\nEndpoint = 192.0.2.1:51820\n")
            app.refresh_profiles()
            app.selected = str(profile)
            dialog("settings", app.open_settings)
            dialog("editor", lambda: app.open_editor(str(profile)))
            dialog("history", app.open_history)
            dialog("checks", lambda: app.open_system_check(issues=list(app.checks.issues) or
                                                            [preflight._issue("x", "tip", "Test", "Test")]))
            store.delete_profile(app.settings, profile)
        except Exception:
            report["errors"].append(traceback.format_exc())
        finish()
        return False

    app.settings["access_prompted"] = True
    app._startup = lambda background: False
    GLib.timeout_add(1000, step)
