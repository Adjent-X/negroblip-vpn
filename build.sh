#!/usr/bin/env bash
# Build a single-file NegroBlip VPN installer in dist/.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$ROOT/negroblip/__init__.py")"
[ -n "$VERSION" ] || { echo "Could not read __version__" >&2; exit 1; }

mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/NegroBlip-VPN-$VERSION-linux.run"

{
  cat <<'EOF'
#!/usr/bin/env bash
# NegroBlip VPN installer. Usage: bash NegroBlip-VPN-*.run [--skip-deps] [--uninstall]
set -euo pipefail
SELF="$(readlink -f "${BASH_SOURCE[0]}")"
LINE="$(awk '/^__NEGROBLIP_PAYLOAD__$/ { print NR + 1; exit }' "$SELF")"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
tail -n +"$LINE" "$SELF" | tar -xz -C "$WORK"
bash "$WORK/install.sh" "$@"
exit $?
__NEGROBLIP_PAYLOAD__
EOF
  tar -C "$ROOT" --exclude=__pycache__ --exclude=negroblip/win --owner=0 --group=0 --numeric-owner -czf - \
    install.sh negroblip-launch negroblip helper data README.md
} > "$OUT"
chmod 755 "$OUT"
(cd "$ROOT/dist" && sha256sum "$(basename "$OUT")" > SHA256SUMS)
echo "$OUT"
