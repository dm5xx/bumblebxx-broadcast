#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VERSION="${1:?Usage: build_deb.sh VERSION [binary-path]}"
BINARY="${2:-$ROOT/dist/bumblebxx}"
SOURCE="$ROOT/python/packaging/debian"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

if [[ ! -x "$BINARY" ]]; then
    echo "Executable not found or not executable: $BINARY" >&2
    exit 1
fi

install -Dm755 "$BINARY" "$STAGE/usr/bin/bumblebxx"
install -Dm644 "$SOURCE/bumblebxx-broadcast.service" \
    "$STAGE/usr/lib/systemd/system/bumblebxx-broadcast.service"
install -Dm644 "$SOURCE/bumblebxx-broadcast.desktop" \
    "$STAGE/usr/share/applications/bumblebxx-broadcast.desktop"
install -Dm644 "$SOURCE/config.example.json" \
    "$STAGE/usr/share/bumblebxx-broadcast/config.example.json"
install -d "$STAGE/DEBIAN"
sed "s/@VERSION@/$VERSION/" "$SOURCE/control.in" > "$STAGE/DEBIAN/control"
install -m755 "$SOURCE/postinst" "$STAGE/DEBIAN/postinst"
install -m755 "$SOURCE/postrm" "$STAGE/DEBIAN/postrm"

mkdir -p "$ROOT/dist"
dpkg-deb --build --root-owner-group "$STAGE" \
    "$ROOT/dist/bumblebxx-broadcast_${VERSION}_amd64.deb"
