#!/usr/bin/env bash
# Builds everything into dist/:
#   firmware  WT32-ETH01 firmware (PlatformIO)            -> dist/firmware.bin
#   server    single-file console server                  -> dist/bumblebxx_server.py
#   exe       Windows desktop app (PyInstaller, onefile)   -> dist/bumblebxx-broadcast.exe
#   deb       Debian desktop app (PyInstaller + dpkg-deb)  -> dist/bumblebxx-broadcast_<ver>_amd64.deb
#   test      host tests (C++ bridge, Python server, firmware interop)
#
# Usage: ./batch.sh [target ...]        default: test firmware server exe deb
#
# Windows (Git Bash): exe and firmware are built natively, test and deb run in WSL (distro: $WSL_DISTRO,
# default Debian). Linux: everything except exe. Needs python (3.10+), pio, and for deb/test in WSL:
# python3-venv, binutils, g++, dpkg-deb.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")" && pwd)
cd "$ROOT"
DIST=$ROOT/dist
WSL_DISTRO=${WSL_DISTRO:-Debian}
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' server/bumblebxx_server.py)
TARGETS=("$@")
[ ${#TARGETS[@]} -eq 0 ] && TARGETS=(test firmware server exe deb)

case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) HOST=windows ;;
    Linux) HOST=linux ;;
    *) HOST=other ;;
esac

step() { printf '\n\033[1;32m== %s\033[0m\n' "$*"; }
fail() { printf '\033[1;31merror: %s\033[0m\n' "$*" >&2; exit 1; }

# Runs a bash command in the repo root on Linux: natively, or in WSL from Git Bash.
linux() {
    if [ "$HOST" = linux ]; then
        bash -c "$1"
    else
        command -v wsl >/dev/null || fail "WSL is required for this target on Windows"
        wsl -d "$WSL_DISTRO" --cd "$(pwd -W)" -- bash -c "$1"
    fi
}

python_cmd() {
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
            echo "$candidate"
            return
        fi
    done
    fail "Python 3.10+ not found"
}

build_test() {
    step "test: C++ bridge, Python server, interop"
    linux "bash test/run.sh"
}

build_firmware() {
    step "firmware: pio run"
    command -v pio >/dev/null || fail "PlatformIO (pio) not found"
    pio run -s
    cp .pio/build/wt32-eth01/firmware.bin "$DIST/firmware.bin"
    echo "   dist/firmware.bin"
}

build_server() {
    step "server: bumblebxx_server.py $VERSION"
    local py
    py=$(python_cmd)
    "$py" -m py_compile server/bumblebxx_server.py
    "$py" -m unittest discover -s test/python -p "test_*.py" >/dev/null 2>&1 \
        || "$py" -m unittest discover -s test/python -p "test_*.py"
    cp server/bumblebxx_server.py "$DIST/bumblebxx_server.py"
    echo "   dist/bumblebxx_server.py"
}

build_exe() {
    [ "$HOST" = windows ] || { step "exe: skipped (Windows only)"; return; }
    step "exe: PyInstaller $VERSION"
    local venv=$ROOT/build/venv-win py work=$ROOT/build/pyi-win
    [ -x "$venv/Scripts/python.exe" ] || "$(python_cmd)" -m venv "$venv"
    py=$venv/Scripts/python.exe
    "$py" -m pip install -q --upgrade pip
    "$py" -m pip install -q -r desktop/requirements.txt
    rm -rf "$work"
    "$py" desktop/make_icon.py "$work/icon"
    "$py" -m PyInstaller --noconfirm --clean --log-level WARN --windowed --onefile \
        --name bumblebxx-broadcast --icon "$work/icon/bumblebxx-broadcast.ico" \
        --paths server --paths desktop \
        --distpath "$DIST" --workpath "$work/work" --specpath "$work" \
        desktop/bumblebxx_desktop.py
    echo "   dist/bumblebxx-broadcast.exe"
}

build_deb() {
    step "deb: Debian desktop package $VERSION"
    linux "bash desktop/packaging/build_deb.sh '$VERSION' dist"
}

[ -n "$VERSION" ] || fail "cannot read __version__ from server/bumblebxx_server.py"
mkdir -p "$DIST"
for target in "${TARGETS[@]}"; do
    case "$target" in
        test|firmware|server|exe|deb) "build_$target" ;;
        all) build_test; build_firmware; build_server; build_exe; build_deb ;;
        *) fail "unknown target '$target' (test firmware server exe deb all)" ;;
    esac
done
step "done: $(ls "$DIST" | tr '\n' ' ')"
