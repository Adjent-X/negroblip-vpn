#!/usr/bin/env bash
# NegroBlip VPN installer for most Linux desktops.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
TARGET="$DATA_HOME/negroblip"
BIN="$HOME/.local/bin/negroblip"
APPS="$DATA_HOME/applications"
ICONS="$DATA_HOME/icons/hicolor"
SIZES="16 22 24 32 48 64 128 256"

say() { printf '\033[1;31m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mError:\033[0m %s\n' "$*" >&2; exit 1; }

SKIP_DEPS=0
ACTION=install
for arg in "$@"; do
  case "$arg" in
    --skip-deps) SKIP_DEPS=1 ;;
    --uninstall) ACTION=uninstall ;;
    -h|--help)
      echo "Usage: ./install.sh [--skip-deps] [--uninstall]"
      exit 0 ;;
    *) die "Unknown option: $arg" ;;
  esac
done

[ "$(id -u)" -ne 0 ] || die "Run this installer as your normal user. It asks for sudo when needed."

as_root() {
  if command -v sudo >/dev/null 2>&1; then sudo "$@"
  elif command -v doas >/dev/null 2>&1; then doas "$@"
  elif command -v pkexec >/dev/null 2>&1; then pkexec "$@"
  else die "sudo, doas or pkexec is required to install dependencies."
  fi
}

if [ "$ACTION" = uninstall ]; then
  say "Removing NegroBlip VPN"
  pkill -f "$TARGET/negroblip-launch" 2>/dev/null || true
  pkill -f "$BIN" 2>/dev/null || true
  rm -rf "$TARGET"
  rm -f "$BIN" "$APPS/negroblip.desktop" "$APPS/negroblip-live.desktop" "$CONFIG_HOME/autostart/negroblip.desktop"
  for size in $SIZES 28 36; do rm -f "$ICONS/${size}x${size}/apps/negroblip.png"; done
  if [ -e /etc/negroblip/no-wan-ipv6.json ]; then
    as_root /usr/bin/python3 -c '
import json, pathlib, shutil, subprocess
saved = json.loads(pathlib.Path("/etc/negroblip/no-wan-ipv6.json").read_text())
pathlib.Path("/etc/NetworkManager/dispatcher.d/90-negroblip-ipv6").unlink(missing_ok=True)
conf = pathlib.Path("/etc/sysctl.d/90-negroblip.conf")
if conf.exists():
    keep = [l for l in conf.read_text().splitlines(True) if not ("disable_ipv6" in l and l.strip().endswith("1"))]
    conf.write_text("".join(keep))
for name in saved.get("interfaces", []):
    knob = pathlib.Path("/proc/sys/net/ipv6/conf", name, "disable_ipv6")
    if knob.exists():
        knob.write_text("0")
if shutil.which("nmcli"):
    for uuid, method in saved.get("connections", {}).items():
        subprocess.run(["nmcli", "connection", "modify", uuid, "ipv6.method", method], capture_output=True)
pathlib.Path("/etc/negroblip/no-wan-ipv6.json").unlink()
'
  fi
  if [ -e /usr/local/libexec/negroblip-helper ]; then
    as_root sh -c '/usr/local/libexec/negroblip-helper disconnect >/dev/null 2>&1 || true
      rm -f /usr/local/libexec/negroblip-helper /usr/share/polkit-1/actions/local.negroblip.policy /etc/polkit-1/rules.d/49-negroblip.rules
      rm -rf /etc/negroblip'
  fi
  say "Removed. Your configs are still in $HOME/.config/negroblip."
  exit 0
fi

install_deps() {
  if command -v apt-get >/dev/null 2>&1; then
    as_root apt-get update
    as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      python3 python3-gi python3-gi-cairo python3-cairo python3-dbus gir1.2-gtk-3.0 \
      wireguard-tools openvpn nftables iproute2 iputils-ping libnotify-bin
    if ! command -v pkexec >/dev/null 2>&1; then
      as_root apt-get install -y pkexec || as_root apt-get install -y policykit-1
    fi
  elif command -v dnf >/dev/null 2>&1; then
    as_root dnf install -y python3 python3-gobject python3-cairo python3-dbus gtk3 \
      wireguard-tools openvpn nftables iproute iputils libnotify polkit
  elif command -v pacman >/dev/null 2>&1; then
    as_root pacman -S --needed --noconfirm python python-gobject python-cairo python-dbus gtk3 \
      wireguard-tools openvpn nftables iproute2 iputils libnotify polkit
  elif command -v zypper >/dev/null 2>&1; then
    as_root zypper --non-interactive install python3 python3-gobject python3-gobject-Gdk python3-cairo \
      python3-dbus-python typelib-1_0-Gtk-3_0 wireguard-tools openvpn nftables iproute2 iputils libnotify-tools polkit
  elif command -v xbps-install >/dev/null 2>&1; then
    as_root xbps-install -Sy python3 python3-gobject python3-cairo python3-dbus gtk+3 \
      wireguard-tools openvpn nftables iproute2 iputils libnotify polkit
  else
    die "Unsupported package manager. Install the dependencies listed in README.md, then run ./install.sh --skip-deps"
  fi
}

deps_ok() {
  /usr/bin/python3 - >/dev/null 2>&1 <<'PY'
import sys
assert sys.version_info >= (3, 10)
import cairo, dbus, dbus.mainloop.glib, gi
gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gtk, PangoCairo
PY
  local tool
  for tool in ip nft wg wg-quick openvpn ping pkexec pkcheck notify-send; do
    PATH="$PATH:/usr/sbin:/sbin" command -v "$tool" >/dev/null 2>&1 || return 1
  done
}

if [ "$SKIP_DEPS" -eq 0 ]; then
  if deps_ok; then
    say "All dependencies are already installed"
  else
    say "Installing dependencies"
    install_deps
  fi
fi

[ -x /usr/bin/python3 ] || die "/usr/bin/python3 was not found."
/usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || die "Python 3.10 or newer is required."

say "Installing NegroBlip VPN to $TARGET"
mkdir -p "$DATA_HOME" "$(dirname "$BIN")" "$APPS"
STAGE="$(mktemp -d "$DATA_HOME/.negroblip.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
cp -r "$ROOT/negroblip" "$ROOT/helper" "$ROOT/data" "$ROOT/negroblip-launch" "$ROOT/install.sh" "$STAGE/"
find "$STAGE" -name __pycache__ -type d -prune -exec rm -rf {} +
chmod 755 "$STAGE" "$STAGE/negroblip-launch" "$STAGE/install.sh" "$STAGE/helper/negroblip-helper" "$STAGE/helper/negroblip-fix"
rm -rf "$TARGET"
mv "$STAGE" "$TARGET"
trap - EXIT

ln -sfn "$TARGET/negroblip-launch" "$BIN"
for size in $SIZES; do
  mkdir -p "$ICONS/${size}x${size}/apps"
  cp "$TARGET/data/icons/negroblip-${size}.png" "$ICONS/${size}x${size}/apps/negroblip.png"
done
sed -e "s|^Exec=.*|Exec=\"$BIN\"|" -e "s|^Icon=.*|Icon=$ICONS/256x256/apps/negroblip.png|" \
  "$TARGET/data/negroblip.desktop" > "$APPS/negroblip.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$ICONS" >/dev/null 2>&1 || true

say "Done. Open NegroBlip VPN from your app menu or run: negroblip"
