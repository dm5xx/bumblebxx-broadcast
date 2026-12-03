#!/usr/bin/env bash
# Runs C++ and Python bridge tests plus a syntax check of the web UI JavaScript.
# Requirements: g++ (C++17), python3, optional: node
set -euo pipefail
cd "$(dirname "$0")/.."

BUILD=test/build
mkdir -p "$BUILD"

echo "== build bridge host binary"
g++ -std=gnu++17 -O2 -Wall -Wextra -Werror -Wno-unused-parameter \
    -DBRIDGE_HOST_TEST -Itest/host -Isrc \
    test/host/test_main.cpp src/bridge.cpp src/config.cpp \
    -o "$BUILD/bridge_test" -lpthread

echo "== bridge tests"
python3 test/test_bridge.py "$BUILD/bridge_test"

echo "== Python server tests (incl. interop with the firmware bridge)"
BUMBLEBXX_HOST_TEST_BIN="$BUILD/bridge_test" \
    python3 -m unittest discover -s test/python -p "test_*.py"

if command -v node >/dev/null; then
    echo "== web UI JavaScript syntax"
    python3 - <<'EOF'
import re, subprocess, sys, tempfile
src = open("src/web.cpp", encoding="utf-8").read()
scripts = re.findall(r"<script>(.*?)</script>", src, re.S)
assert scripts, "no <script> blocks found in src/web.cpp"
for i, js in enumerate(scripts):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"script #{i}: {r.stderr}")
print(f"{len(scripts)} script blocks OK")
EOF
else
    echo "== node not found, skipping JavaScript syntax check"
fi

echo "== all tests passed"
