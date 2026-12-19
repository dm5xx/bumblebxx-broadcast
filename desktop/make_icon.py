"""Writes the app icon (DC3 emblem with "BBX", logo.APP_ICON_SVG) as PNG and ICO: python make_icon.py <out-dir>."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtGui import QGuiApplication  # noqa: E402

from logo import app_icon  # noqa: E402


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    _app = QGuiApplication([])
    image = app_icon(256)
    for name in ("bumblebxx-broadcast.png", "bumblebxx-broadcast.ico"):
        if not image.save(str(out / name)):
            print(f"cannot write {out / name}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
