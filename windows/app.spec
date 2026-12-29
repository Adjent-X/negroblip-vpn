from pathlib import Path

ROOT = Path(SPECPATH).parent
a = Analysis(
    [str(ROOT / "windows" / "app_main.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "data" / "icons"), "data/icons"), (str(ROOT / "data" / "negroblip.png"), "data"),
           (str(ROOT / "windows" / "fonts"), "fonts")],
    hiddenimports=["negroblip.ui", "negroblip.win.selftest", "negroblip.win.backend", "gi.repository.Gtk",
                   "gi.repository.Gdk", "gi.repository.GdkPixbuf", "gi.repository.Pango",
                   "gi.repository.PangoCairo", "gi.repository.GLib", "cairo"],
    hooksconfig={"gi": {"icons": ["Adwaita", "hicolor"], "themes": ["Adwaita"], "languages": ["en_US"],
                        "module-versions": {"Gtk": "3.0", "Gdk": "3.0"}}},
    excludes=["dbus", "tkinter", "unittest", "pydoc"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [("X utf8", None, "OPTION")], exclude_binaries=True, name="NegroBlipVPN",
          console=False, icon=str(ROOT / "windows" / "negroblip.ico"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="app", upx=False)
