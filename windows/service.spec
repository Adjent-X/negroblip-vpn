from pathlib import Path

ROOT = Path(SPECPATH).parent
a = Analysis(
    [str(ROOT / "windows" / "service" / "service.py")],
    pathex=[str(ROOT), str(ROOT / "windows" / "service")],
    hiddenimports=["nbsetup", "engine", "fixes", "divert", "wfp", "procs", "profiles"],
    excludes=["tkinter", "unittest", "pydoc", "gi"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [("X utf8", None, "OPTION")], exclude_binaries=True, name="negroblip-service",
          console=True, icon=str(ROOT / "windows" / "negroblip.ico"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="service", upx=False)
