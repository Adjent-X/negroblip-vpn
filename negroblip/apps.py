import os
from pathlib import Path

APP_DIRS = (
    Path("/usr/share/applications"),
    Path("/usr/local/share/applications"),
    Path.home() / ".local/share/applications",
)


def _desktop_value(text, key):
    prefix = key + "="
    for line in text.splitlines():
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return ""


def _binary_from_exec(command):
    if not command:
        return ""
    parts = []
    current = ""
    quote = ""
    for char in command:
        if quote:
            if char == quote:
                quote = ""
            else:
                current += char
            continue
        if char in ("'", '"'):
            quote = char
            continue
        if char.isspace():
            if current:
                parts.append(current)
                current = ""
            continue
        current += char
    if current:
        parts.append(current)
    skip = {"env", "flatpak", "gtk-launch"}
    for part in parts:
        if part in skip or part.startswith("-") or "=" in part and not part.startswith("/"):
            continue
        if part.startswith("%"):
            continue
        path = part
        if not path.startswith("/"):
            found = shutil_which(path)
            if found:
                path = found
        if path.startswith("/") and os.path.exists(path):
            return os.path.realpath(path)
    return ""


def shutil_which(name):
    for folder in os.environ.get("PATH", "").split(":"):
        candidate = Path(folder) / name
        if candidate.exists():
            return str(candidate)
    return ""


def list_apps():
    seen = set()
    apps = []
    for folder in APP_DIRS:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.desktop")):
            try:
                text = path.read_text(errors="replace")
            except OSError:
                continue
            if _desktop_value(text, "NoDisplay").lower() == "true":
                continue
            if _desktop_value(text, "Type") not in ("", "Application"):
                continue
            name = _desktop_value(text, "Name")
            binary = _binary_from_exec(_desktop_value(text, "Exec"))
            if not name or not binary or binary in seen:
                continue
            seen.add(binary)
            apps.append({
                "id": path.name,
                "name": name,
                "binary": binary,
                "icon": _desktop_value(text, "Icon"),
            })
    apps.sort(key=lambda item: item["name"].lower())
    return apps


if os.name == "nt":
    from .win.apps import list_apps  # noqa: E402,F811
