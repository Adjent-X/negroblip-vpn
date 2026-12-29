# Shared Linux dependency checks for the NegroBlip VPN installer and portable launcher.

NB_PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

nb_have() { PATH="$NB_PATH:$PATH" command -v "$1" >/dev/null 2>&1; }

nb_manager() {
  local m
  for m in apt-get dnf yum pacman zypper xbps-install apk; do
    if nb_have "$m"; then echo "$m"; return 0; fi
  done
  return 1
}

# Prints one "component|description" line for each missing requirement.
nb_missing() {
  if [ ! -x /usr/bin/python3 ]; then
    echo "python|Python 3 at /usr/bin/python3"
  elif ! /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    echo "python-version|Python 3.10 or newer (found $(/usr/bin/python3 -V 2>&1))"
  else
    /usr/bin/python3 - 2>/dev/null <<'PY' || echo "python|A working Python 3 installation"
import importlib
checks = (
    ("gi", "gi", "PyGObject"),
    ("cairo", "cairo", "pycairo"),
    ("dbus", "dbus", "dbus-python"),
)
ok = {}
for key, mod, label in checks:
    try:
        importlib.import_module(mod)
        ok[key] = True
    except Exception:
        print(f"{key}|{label}")
if ok.get("dbus"):
    try:
        importlib.import_module("dbus.mainloop.glib")
        importlib.import_module("dbus.service")
    except Exception:
        print("dbus|dbus-python GLib bindings")
if ok.get("gi"):
    import gi
    try:
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Gtk, Gdk, GdkPixbuf, Pango, PangoCairo
    except Exception:
        print("gtk|GTK 3 introspection data")
    try:
        gi.require_foreign("cairo")
    except Exception:
        print("gi-cairo|PyGObject Cairo bindings")
PY
  fi
  local pair
  for pair in "ip:iproute:iproute2" "nft:nftables:nftables" "wg:wireguard:WireGuard tools" \
              "wg-quick:wireguard:WireGuard tools" "openvpn:openvpn:OpenVPN" "ping:ping:ping" \
              "pkexec:polkit:polkit (pkexec)" "pkcheck:polkit:polkit (pkcheck)" "ss:iproute:iproute2 (ss)"; do
    local tool=${pair%%:*} rest=${pair#*:}
    nb_have "$tool" || echo "${rest%%:*}|${rest#*:}"
  done | sort -u
}

nb_optional_missing() {
  nb_have notify-send || echo "notify|notify-send for desktop notifications"
  [ -d /usr/share/icons/Adwaita ] || [ -d /usr/share/icons/hicolor/scalable ] || echo "icons|An icon theme"
}

nb_package() {
  local m=$1 c=$2
  case "$m:$c" in
    apt-get:python) echo python3 ;;
    apt-get:gi) echo python3-gi ;;
    apt-get:gi-cairo) echo python3-gi-cairo ;;
    apt-get:cairo) echo python3-cairo ;;
    apt-get:dbus) echo python3-dbus ;;
    apt-get:gtk) echo gir1.2-gtk-3.0 ;;
    apt-get:iproute) echo iproute2 ;;
    apt-get:ping) echo iputils-ping ;;
    apt-get:polkit) echo pkexec ;;
    apt-get:notify) echo libnotify-bin ;;
    dnf:python|yum:python) echo python3 ;;
    dnf:gi|yum:gi|dnf:gi-cairo|yum:gi-cairo) echo python3-gobject ;;
    dnf:cairo|yum:cairo) echo python3-cairo ;;
    dnf:dbus|yum:dbus) echo python3-dbus ;;
    dnf:gtk|yum:gtk) echo gtk3 ;;
    dnf:iproute|yum:iproute) echo iproute ;;
    pacman:python) echo python ;;
    pacman:gi|pacman:gi-cairo) echo python-gobject ;;
    pacman:cairo) echo python-cairo ;;
    pacman:dbus) echo python-dbus ;;
    pacman:gtk) echo gtk3 ;;
    zypper:python) echo python3 ;;
    zypper:gi) echo python3-gobject ;;
    zypper:gi-cairo) echo python3-gobject-Gdk ;;
    zypper:cairo) echo python3-cairo ;;
    zypper:dbus) echo python3-dbus-python ;;
    zypper:gtk) echo typelib-1_0-Gtk-3_0 ;;
    zypper:notify) echo libnotify-tools ;;
    xbps-install:python) echo python3 ;;
    xbps-install:gi|xbps-install:gi-cairo) echo python3-gobject ;;
    xbps-install:cairo) echo python3-cairo ;;
    xbps-install:dbus) echo python3-dbus ;;
    xbps-install:gtk) echo gtk+3 ;;
    apk:python) echo python3 ;;
    apk:gi|apk:gi-cairo) echo py3-gobject3 ;;
    apk:cairo) echo py3-cairo ;;
    apk:dbus) echo py3-dbus ;;
    apk:gtk) echo gtk+3.0 ;;
    *:iproute) echo iproute2 ;;
    *:nftables) echo nftables ;;
    *:wireguard) echo wireguard-tools ;;
    *:openvpn) echo openvpn ;;
    *:ping) echo iputils ;;
    *:polkit) echo polkit ;;
    *:notify) echo libnotify ;;
    *:icons) echo adwaita-icon-theme ;;
  esac
}

nb_install_cmd() {
  case "$1" in
    apt-get) echo "env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends -o DPkg::Lock::Timeout=120" ;;
    dnf) echo "dnf install -y" ;;
    yum) echo "yum install -y" ;;
    pacman) echo "pacman -S --needed --noconfirm" ;;
    zypper) echo "zypper --non-interactive install" ;;
    xbps-install) echo "xbps-install -y" ;;
    apk) echo "apk add" ;;
  esac
}

nb_refresh_cmd() {
  case "$1" in
    apt-get) echo "apt-get update -o DPkg::Lock::Timeout=120" ;;
    dnf) echo "dnf makecache" ;;
    yum) echo "yum makecache" ;;
    zypper) echo "zypper --non-interactive refresh" ;;
    xbps-install) echo "xbps-install -S" ;;
    apk) echo "apk update" ;;
  esac
}

# Warnings about the running system that do not block installation.
nb_system_warnings() {
  local rel
  rel=$(uname -r)
  if [ ! -d /sys/module/wireguard ] && ! grep -qs '/wireguard\.ko' "/lib/modules/$rel/modules.dep" "/lib/modules/$rel/modules.builtin"; then
    echo "The WireGuard kernel module was not found for kernel $rel. WireGuard connections may fail."
  fi
  if [ ! -e /dev/net/tun ] && ! grep -qs '/tun\.ko' "/lib/modules/$rel/modules.dep" "/lib/modules/$rel/modules.builtin"; then
    echo "The TUN kernel module was not found. OpenVPN connections may fail."
  fi
  [ -e /sys/fs/cgroup/cgroup.controllers ] || echo "cgroup v2 is not mounted. Split tunneling will be unavailable."
  if [ -d /run/systemd/system ] && nb_have systemctl; then
    if ! systemctl is-active --quiet polkit 2>/dev/null && ! systemctl is-active --quiet dbus 2>/dev/null; then
      echo "The system D-Bus service is not running. VPN permission prompts need it."
    fi
  fi
  if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    echo "No graphical session was detected. Open NegroBlip VPN from your desktop session."
  fi
  if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ ! -S "${XDG_RUNTIME_DIR:-/nonexistent}/bus" ]; then
    echo "No desktop session bus was found. The tray icon may be unavailable."
  fi
}
