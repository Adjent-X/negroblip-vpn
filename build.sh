#!/usr/bin/env bash
# Build the Linux installer and portable archive in dist/.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$ROOT/negroblip/__init__.py")"
[ -n "$VERSION" ] || { echo "Could not read __version__" >&2; exit 1; }

mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/NegroBlip-VPN-$VERSION-linux.run"
PORTABLE="$ROOT/dist/NegroBlip-VPN-$VERSION-linux-portable.tar.gz"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

TAR=(tar --exclude=__pycache__ --exclude=negroblip/win --exclude='*.pyc' --owner=0 --group=0 --numeric-owner)

"${TAR[@]}" -C "$ROOT" -czf "$WORK/payload.tgz" install.sh negroblip-launch negroblip helper data linux/deps.sh README.md
SUM="$(sha256sum "$WORK/payload.tgz" | cut -d' ' -f1)"

{
  cat <<EOF
#!/usr/bin/env bash
# NegroBlip VPN installer. Usage: bash NegroBlip-VPN-*.run [--skip-deps] [--check] [--uninstall]
set -euo pipefail
fail() { echo "Error: \$*" >&2; exit 1; }
for tool in tar gzip sha256sum mktemp tail awk; do
  command -v "\$tool" >/dev/null 2>&1 || fail "\$tool is required to run this installer."
done
SELF="\$(readlink -f "\${BASH_SOURCE[0]}")"
LINE="\$(awk '/^__NEGROBLIP_PAYLOAD__\$/ { print NR + 1; exit }' "\$SELF")"
[ -n "\$LINE" ] || fail "This installer is damaged. Download it again."
WORK="\$(mktemp -d)" || fail "Could not create a temporary folder."
trap 'rm -rf "\$WORK"' EXIT
tail -n +"\$LINE" "\$SELF" > "\$WORK/payload.tgz" || fail "Could not unpack the installer. Check free disk space."
[ "\$(sha256sum "\$WORK/payload.tgz" | cut -d' ' -f1)" = "$SUM" ] || fail "This installer is damaged or incomplete. Download it again."
mkdir "\$WORK/app"
tar -xzf "\$WORK/payload.tgz" -C "\$WORK/app" || fail "Could not extract the installer."
bash "\$WORK/app/install.sh" "\$@"
exit \$?
__NEGROBLIP_PAYLOAD__
EOF
  cat "$WORK/payload.tgz"
} > "$OUT"
chmod 755 "$OUT"

NAME="NegroBlip-VPN-$VERSION-linux-portable"
mkdir "$WORK/$NAME"
tar -xzf "$WORK/payload.tgz" -C "$WORK/$NAME"
rm -f "$WORK/$NAME/install.sh"
install -m 755 "$ROOT/linux/portable.sh" "$WORK/$NAME/NegroBlip-VPN"
chmod 755 "$WORK/$NAME/negroblip-launch" "$WORK/$NAME/helper/"*
echo "$VERSION" > "$WORK/$NAME/portable"
"${TAR[@]}" -C "$WORK" -czf "$PORTABLE" "$NAME"

(cd "$ROOT/dist" && sha256sum "$(basename "$OUT")" "$(basename "$PORTABLE")" > SHA256SUMS)
echo "$OUT"
echo "$PORTABLE"
