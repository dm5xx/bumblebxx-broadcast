#!/usr/bin/env bash
# Builds the Debian desktop package (amd64) from desktop/ + server/. Runs on Debian/Ubuntu or in WSL.
# Usage: bash desktop/packaging/build_deb.sh <version> <out-dir>
# Needs: python3, python3-venv, binutils (objdump), dpkg-deb. Python packages come from desktop/requirements.txt.
set -euo pipefail
VERSION=${1:?version}
OUT=$(realpath -m "${2:?out-dir}")
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
PKG=bumblebxx-broadcast
ARCH=$(dpkg --print-architecture)
# Build on the Linux file system: PyInstaller on /mnt/c (WSL) is very slow.
WORK=${BUMBLEBXX_BUILD_DIR:-$HOME/.cache/bumblebxx-build}
VENV=$WORK/venv
MAINTAINER=${DEB_MAINTAINER:-bumblebxx broadcast <noreply@example.invalid>}

# Qt (xcb) runtime libraries; also needed at build time, PyInstaller loads Qt to analyse it.
RUNTIME_DEPS="libc6, libgl1, libegl1, libfontconfig1, libfreetype6, libdbus-1-3, libglib2.0-0, libxkbcommon0, libxkbcommon-x11-0, libx11-xcb1, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render0, libxcb-render-util0, libxcb-shape0, libxcb-shm0, libxcb-sync1, libxcb-util1, libxcb-xfixes0, libxcb-xkb1"
APT_LINE="sudo apt install python3-venv binutils $(echo "${RUNTIME_DEPS#libc6, }" | tr -d ',')"

for tool in python3 objdump dpkg-deb; do
    command -v "$tool" >/dev/null || { echo "missing: $tool. Install with:"; echo "  $APT_LINE"; exit 1; }
done
for lib in libGL.so.1 libEGL.so.1 libxkbcommon.so.0 libxcb-cursor.so.0; do
    /sbin/ldconfig -p | grep -q "$lib" || { echo "missing Qt runtime library $lib. Install with:"; echo "  $APT_LINE"; exit 1; }
done

echo "== deb: Python venv ($VENV)"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install -q --upgrade pip
"$VENV/bin/python" -m pip install -q -r "$ROOT/desktop/requirements.txt"

echo "== deb: PyInstaller"
rm -rf "$WORK/pyi" "$WORK/stage"
"$VENV/bin/python" "$ROOT/desktop/make_icon.py" "$WORK/pyi/icon"
"$VENV/bin/python" -m PyInstaller --noconfirm --clean --log-level WARN --windowed --onedir \
    --name "$PKG" --paths "$ROOT/server" --paths "$ROOT/desktop" \
    --distpath "$WORK/pyi/dist" --workpath "$WORK/pyi/work" --specpath "$WORK/pyi" \
    "$ROOT/desktop/bumblebxx_desktop.py"

echo "== deb: package"
STAGE=$WORK/stage
install -d "$STAGE/DEBIAN" "$STAGE/opt" "$STAGE/usr/bin" "$STAGE/usr/share/applications" \
    "$STAGE/usr/share/icons/hicolor/256x256/apps"
cp -a "$WORK/pyi/dist/$PKG" "$STAGE/opt/$PKG"
ln -s "/opt/$PKG/$PKG" "$STAGE/usr/bin/$PKG"
install -m 644 "$ROOT/desktop/packaging/$PKG.desktop" "$STAGE/usr/share/applications/"
install -m 644 "$WORK/pyi/icon/$PKG.png" "$STAGE/usr/share/icons/hicolor/256x256/apps/$PKG.png"
SIZE=$(du -sk "$STAGE" | cut -f1)
cat > "$STAGE/DEBIAN/control" <<CTRL
Package: $PKG
Version: $VERSION
Architecture: $ARCH
Maintainer: $MAINTAINER
Installed-Size: $SIZE
Section: net
Priority: optional
Depends: $RUNTIME_DEPS
Description: UDP broadcast bridge for routed networks (desktop app)
 Forwards UDP broadcasts between LANs over a TCP mesh, compatible with the
 WT32-ETH01 firmware nodes. Qt desktop UI with status and settings.
CTRL
mkdir -p "$OUT"
dpkg-deb --root-owner-group --build "$STAGE" "$OUT/${PKG}_${VERSION}_${ARCH}.deb" >/dev/null
echo "   $OUT/${PKG}_${VERSION}_${ARCH}.deb"
