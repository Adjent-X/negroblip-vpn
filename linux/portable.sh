#!/usr/bin/env bash
# NegroBlip VPN portable launcher. Keeps profiles and settings in ./userdata.
set -uo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"

fail() {
  printf 'NegroBlip VPN: %s\n' "$1" >&2
  if [ ! -t 2 ] && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    if command -v zenity >/dev/null 2>&1; then zenity --error --no-wrap --title="NegroBlip VPN" --text="$1" 2>/dev/null
    elif command -v kdialog >/dev/null 2>&1; then kdialog --title "NegroBlip VPN" --error "$1" 2>/dev/null
    elif command -v xmessage >/dev/null 2>&1; then xmessage -center "$1" 2>/dev/null
    elif command -v notify-send >/dev/null 2>&1; then notify-send "NegroBlip VPN" "$1" 2>/dev/null
    fi
  fi
  exit 1
}

[ "$(id -u)" -ne 0 ] || fail "Run NegroBlip VPN as your normal user."
[ -f "$ROOT/linux/deps.sh" ] && [ -f "$ROOT/negroblip-launch" ] || fail "The portable folder is incomplete. Extract the archive again."
. "$ROOT/linux/deps.sh"

missing=$(nb_missing)
if [ -n "$missing" ]; then
  list=$(printf '%s\n' "$missing" | cut -d'|' -f2 | sed 's/^/  - /')
  hint=""
  if manager=$(nb_manager); then
    pkgs=$(printf '%s\n' "$missing" | cut -d'|' -f1 | while read -r c; do nb_package "$manager" "$c"; done | sort -u | tr '\n' ' ')
    [ -n "${pkgs// /}" ] && hint=$'\n\n'"Install them with:"$'\n'"  sudo $(nb_install_cmd "$manager") $pkgs"
  fi
  fail "This computer is missing requirements:"$'\n'"$list$hint"
fi

mkdir -p "$ROOT/userdata" 2>/dev/null && [ -w "$ROOT/userdata" ] || fail "The portable folder is not writable. Move it somewhere you can write to."
chmod 700 "$ROOT/userdata" 2>/dev/null || true
export PYTHONDONTWRITEBYTECODE=1
exec /usr/bin/python3 "$ROOT/negroblip-launch" "$@"
