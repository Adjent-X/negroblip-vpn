"""Installed applications from Start Menu shortcuts."""

import os
import re
import struct
from pathlib import Path

SKIP = re.compile(r"uninstall|readme|help|documentation|website|release notes|license|manual|setup|repair", re.I)


def lnk_target(path):
    """Return the local target path stored in a .lnk shortcut."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return ""
    if len(data) < 0x4C or data[:4] != b"\x4c\x00\x00\x00":
        return ""
    flags = struct.unpack_from("<I", data, 0x14)[0]
    pos = 0x4C
    try:
        if flags & 0x01:
            pos += 2 + struct.unpack_from("<H", data, pos)[0]
        if flags & 0x02:
            size, header, info_flags = struct.unpack_from("<III", data, pos)
            info = data[pos:pos + size]
            if info_flags & 0x01:
                base_off = struct.unpack_from("<I", info, 16)[0]
                suffix_off = struct.unpack_from("<I", info, 24)[0]
                if header >= 0x24:
                    ubase, usuffix = struct.unpack_from("<II", info, 28)
                    base = _wstr(info, ubase)
                    suffix = _wstr(info, usuffix)
                else:
                    base = info[base_off:info.index(b"\0", base_off)].decode("mbcs", "replace")
                    suffix = info[suffix_off:info.index(b"\0", suffix_off)].decode("mbcs", "replace")
                target = base + suffix if suffix and not base.endswith(suffix) else base
                if target:
                    return target
            pos += size
        # Environment variable block used by some shortcuts.
        idx = data.find(b"\x01\x00\x00\xa0")
        if idx >= 4:
            raw = data[idx + 4 + 260: idx + 4 + 260 + 520]
            target = raw.decode("utf-16-le", "ignore").split("\0", 1)[0]
            if target:
                return os.path.expandvars(target)
    except (struct.error, ValueError):
        return ""
    return ""


def _wstr(buf, off):
    end = off
    while end + 1 < len(buf) and buf[end:end + 2] != b"\0\0":
        end += 2
    return buf[off:end].decode("utf-16-le", "replace")


def _resolve_squirrel(target):
    # Apps such as Discord launch through Update.exe; the real executable sits in app-*.
    path = Path(target)
    if path.name.lower() != "update.exe":
        return target
    versions = sorted(path.parent.glob("app-*"), reverse=True)
    for folder in versions:
        for exe in folder.glob("*.exe"):
            if exe.stem.lower() not in ("squirrel", "update", "updater"):
                return str(exe)
    return target


def list_apps():
    roots = []
    for env in ("ProgramData", "APPDATA"):
        if os.environ.get(env):
            roots.append(Path(os.environ[env]) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    seen, apps = set(), []
    windir = os.path.normcase(os.environ.get("SystemRoot", r"C:\Windows"))
    for root in roots:
        if not root.is_dir():
            continue
        for lnk in root.rglob("*.lnk"):
            name = lnk.stem
            if SKIP.search(name):
                continue
            target = lnk_target(lnk)
            if not target.lower().endswith(".exe") or not os.path.isfile(target):
                continue
            target = _resolve_squirrel(target)
            key = os.path.normcase(target)
            if key in seen or key.startswith(windir) or "negroblip" in key:
                continue
            seen.add(key)
            apps.append({"id": lnk.name, "name": name, "binary": target, "icon": ""})
    apps.sort(key=lambda item: item["name"].lower())
    return apps
