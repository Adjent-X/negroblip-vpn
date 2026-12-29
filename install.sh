#!/usr/bin/env bash
# NegroBlip VPN installer for most Linux desktops.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
TARGET="$DATA_HOME/negroblip"
BIN="$HOME/.local/bin/negroblip"
APPS="$DATA_HOME/applications"
ICONS="$DATA_HOME/icons/hicolor"
SIZES="16 22 24 32 48 64 128 256"
LOG="$STATE_HOME/negroblip/install.log"
STAGE=""
BACKUP=""
STEP="starting"

mkdir -p "$(dirname "$LOG")" 2>/dev/null && : >>"$LOG" 2>/dev/null || LOG=/dev/null
log() { { printf '%s %s\n' "$(date '+%F %T')" "$*" >>"$LOG"; } 2>/dev/null || true; }
say() { STEP="$*"; log "$*"; printf '\033[1;31m==>\033[0m %s\n' "$*"; }
warn() { log "warning: $*"; printf '\033[1;33mWarning:\033[0m %s\n' "$*" >&2; }
die() {
  log "error: $*"
  printf '\033[1;31mError:\033[0m %s\n' "$*" >&2
  [ "$LOG" = /dev/null ] || printf 'Details are in %s\n' "$LOG" >&2
  exit 1
}

cleanup() {
  local code=$?
  [ -n "$STAGE" ] && [ -d "$STAGE" ] && rm -rf "$STAGE"
  if [ -n "$BACKUP" ] && [ -d "$BACKUP" ]; then
    if [ "$code" -ne 0 ]; then
      rm -rf "$TARGET"
      mv "$BACKUP" "$TARGET"
      printf 'Restored the previous NegroBlip VPN installation.\n' >&2
    else
      rm -rf "$BACKUP"
    fi
  fi
}
on_error() {
  local code=$? line=$1
  log "command failed with $code at line $line during: $STEP"
  printf '\033[1;31mError:\033[0m Installation failed while %s (exit code %s).\n' "$STEP" "$code" >&2
  [ "$LOG" = /dev/null ] || printf 'Details are in %s\n' "$LOG" >&2
  exit "$code"
}
trap cleanup EXIT
trap 'on_error $LINENO' ERR
trap 'exit 130' INT TERM

SKIP_DEPS=0
ACTION=install
for arg in "$@"; do
  case "$arg" in
    --skip-deps) SKIP_DEPS=1 ;;
    --uninstall) ACTION=uninstall ;;
    --check) ACTION=check ;;
    -h|--help)
      echo "Usage: ./install.sh [--skip-deps] [--check] [--uninstall]"
      exit 0 ;;
    *) die "Unknown option: $arg" ;;
  esac
done

[ "$(uname -s)" = Linux ] || die "This installer only supports Linux."
[ "$(id -u)" -ne 0 ] || die "Run this installer as your normal user. It asks for sudo when needed."
[ -f "$ROOT/linux/deps.sh" ] || die "Installer files are incomplete. Download NegroBlip VPN again."
# shellcheck source=linux/deps.sh
. "$ROOT/linux/deps.sh"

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
  rm -rf "$STATE_HOME/negroblip"
  say "Removed. Your configs are still in $HOME/.config/negroblip."
  exit 0
fi

report_missing() {
  local line
  while IFS= read -r line; do
    [ -n "$line" ] && printf '  - %s\n' "${line#*|}" >&2
  done <<<"$1"
}

if [ "$ACTION" = check ]; then
  missing=$(nb_missing)
  nb_system_warnings | while IFS= read -r w; do warn "$w"; done
  if [ -n "$missing" ]; then
    echo "Missing requirements:" >&2
    report_missing "$missing"
    exit 1
  fi
  say "All requirements are installed"
  exit 0
fi

log "---- install started on $(uname -srm) ----"
[ -r /etc/os-release ] && log "$(. /etc/os-release; echo "${PRETTY_NAME:-unknown}")"

for item in negroblip/ui.py negroblip/__init__.py helper/negroblip-helper helper/negroblip-fix negroblip-launch \
            data/negroblip.desktop data/icons/negroblip-256.png; do
  [ -s "$ROOT/$item" ] || die "Installer files are incomplete ($item is missing). Download NegroBlip VPN again."
done

mkdir -p "$DATA_HOME" 2>/dev/null || die "Cannot create $DATA_HOME. Check the permissions of your home folder."
[ -w "$DATA_HOME" ] || die "$DATA_HOME is not writable."
free_kb=$(df -Pk "$DATA_HOME" 2>/dev/null | awk 'NR==2 {print $4}')
if [ -n "${free_kb:-}" ] && [ "$free_kb" -lt 51200 ]; then
  die "At least 50 MB of free space is needed in $DATA_HOME."
fi

run_logged() {
  log "run: $*"
  local out code=0
  out=$(mktemp)
  as_root "$@" >"$out" 2>&1 || code=$?
  cat "$out" >>"$LOG"
  if [ "$code" -ne 0 ]; then tail -n 8 "$out" >&2 || true; fi
  rm -f "$out"
  return "$code"
}

retry() {
  local attempt
  for attempt in 1 2 3; do
    if run_logged "$@"; then return 0; fi
    [ "$attempt" -lt 3 ] && { warn "Attempt $attempt failed, retrying..."; sleep $((attempt * 3)); }
  done
  return 1
}

install_deps() {
  local manager cmd refresh pkgs=() line comp pkg
  manager=$(nb_manager) || die "No supported package manager was found. Install the requirements listed in README.md, then run with --skip-deps."
  if command -v sudo >/dev/null 2>&1; then
    sudo -v || die "Administrator access is required to install dependencies."
  fi
  read -r -a cmd <<<"$(nb_install_cmd "$manager")"
  read -r -a refresh <<<"$(nb_refresh_cmd "$manager")"
  if [ "${#refresh[@]}" -gt 0 ]; then
    retry "${refresh[@]}" || warn "Could not refresh the package lists. Continuing with the cached lists."
  fi
  # Installing GTK pulls in most bindings; loop so follow-up requirements are caught.
  local round
  for round in 1 2; do
    pkgs=()
    while IFS= read -r line; do
      [ -n "$line" ] || continue
      comp=${line%%|*}
      [ "$comp" = python-version ] && continue
      pkg=$(nb_package "$manager" "$comp")
      [ -n "$pkg" ] && pkgs+=("$pkg")
    done <<<"$(nb_missing)"
    [ "${#pkgs[@]}" -gt 0 ] || break
    mapfile -t pkgs < <(printf '%s\n' "${pkgs[@]}" | sort -u)
    say "Installing ${pkgs[*]}"
    if ! retry "${cmd[@]}" "${pkgs[@]}"; then
      warn "Installing everything together failed. Trying each package on its own."
      for pkg in "${pkgs[@]}"; do
        if ! run_logged "${cmd[@]}" "$pkg"; then
          if [ "$manager" = apt-get ] && [ "$pkg" = pkexec ] && run_logged "${cmd[@]}" policykit-1; then
            continue
          fi
          warn "Could not install $pkg."
        fi
      done
    fi
  done
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    pkg=$(nb_package "$manager" "${line%%|*}")
    [ -n "$pkg" ] && { run_logged "${cmd[@]}" "$pkg" || warn "Optional package $pkg could not be installed."; }
  done <<<"$(nb_optional_missing)"
}

missing=$(nb_missing)
if [ -z "$missing" ]; then
  say "All dependencies are already installed"
elif [ "$SKIP_DEPS" -eq 1 ]; then
  echo "Missing requirements:" >&2
  report_missing "$missing"
  die "Install the missing requirements or run without --skip-deps."
else
  case "$missing" in
    *python-version*) die "Python 3.10 or newer is required. Upgrade your distribution or Python installation." ;;
  esac
  say "Installing dependencies"
  install_deps
  missing=$(nb_missing)
  if [ -n "$missing" ]; then
    echo "These requirements are still missing:" >&2
    report_missing "$missing"
    die "Dependency installation did not finish. Check your internet connection and package manager, then try again."
  fi
fi

if [ -d /run/systemd/system ] && nb_have systemctl && ! systemctl is-active --quiet polkit 2>/dev/null; then
  say "Starting the polkit service"
  run_logged systemctl start polkit || warn "polkit could not be started. VPN permission prompts may not appear."
fi

while IFS= read -r w; do [ -n "$w" ] && warn "$w"; done <<<"$(nb_system_warnings)"

say "Installing NegroBlip VPN to $TARGET"
mkdir -p "$(dirname "$BIN")" "$APPS" || die "Cannot create the launcher folders in your home directory."
STAGE="$(mktemp -d "$DATA_HOME/.negroblip.XXXXXX")"
cp -r "$ROOT/negroblip" "$ROOT/helper" "$ROOT/data" "$ROOT/linux" "$ROOT/negroblip-launch" "$ROOT/install.sh" "$STAGE/"
rm -rf "$STAGE/negroblip/win"
find "$STAGE" -name __pycache__ -type d -prune -exec rm -rf {} +
chmod 755 "$STAGE" "$STAGE/negroblip-launch" "$STAGE/install.sh" "$STAGE/helper/negroblip-helper" "$STAGE/helper/negroblip-fix"

STEP="verifying the installed files"
/usr/bin/python3 - "$STAGE" >>"$LOG" 2>&1 <<'PY' || die "The installed files failed verification."
import pathlib, sys
root = pathlib.Path(sys.argv[1])
for path in [*root.glob("negroblip/*.py"), *root.glob("helper/*"), root / "negroblip-launch"]:
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
sys.path.insert(0, str(root))
import negroblip.ui
PY
find "$STAGE" -name __pycache__ -type d -prune -exec rm -rf {} +

if pgrep -f "$TARGET/negroblip-launch" >/dev/null 2>&1; then
  say "Closing the running NegroBlip VPN"
  pkill -f "$TARGET/negroblip-launch" || true
  sleep 2
fi

if [ -e "$TARGET" ]; then
  BACKUP="$DATA_HOME/.negroblip-old.$$"
  mv "$TARGET" "$BACKUP"
fi
mv "$STAGE" "$TARGET"
STAGE=""

STEP="creating launchers"
ln -sfn "$TARGET/negroblip-launch" "$BIN"
for size in $SIZES; do
  mkdir -p "$ICONS/${size}x${size}/apps"
  cp "$TARGET/data/icons/negroblip-${size}.png" "$ICONS/${size}x${size}/apps/negroblip.png"
done
sed -e "s|^Exec=.*|Exec=\"$BIN\"|" -e "s|^Icon=.*|Icon=$ICONS/256x256/apps/negroblip.png|" \
  "$TARGET/data/negroblip.desktop" > "$APPS/negroblip.desktop"
command -v update-desktop-database >/dev/null 2>&1 && { update-desktop-database "$APPS" >/dev/null 2>&1 || true; }
command -v gtk-update-icon-cache >/dev/null 2>&1 && { gtk-update-icon-cache -f -t "$ICONS" >/dev/null 2>&1 || true; }

[ -x "$BIN" ] && [ -s "$APPS/negroblip.desktop" ] || die "Could not create the NegroBlip VPN launcher."
if [ -e /usr/local/libexec/negroblip-helper ] && ! cmp -s /usr/local/libexec/negroblip-helper "$TARGET/helper/negroblip-helper"; then
  say "The VPN helper will be updated the next time you open NegroBlip VPN"
fi
case ":$PATH:" in *":$(dirname "$BIN"):"*) ;; *) warn "$(dirname "$BIN") is not on your PATH. Open NegroBlip VPN from your app menu." ;; esac

say "Done. Open NegroBlip VPN from your app menu or run: negroblip"
