# bumblebxx broadcast

UDP broadcast bridge over a TCP mesh. Three implementations share one wire protocol (README "TCP protocol"):

- `src/` WT32-ETH01 firmware, **pure ESP-IDF** (not Arduino), web UI embedded in `src/web.cpp`, logo in `src/logo.h`.
- `server/bumblebxx_server.py` single-file Python node (stdlib only): protocol, config, BridgeNode, console menu,
  `--service`. Must stay one file.
- `desktop/` PySide6 widget app that imports the server file as a module; mirrors the web UI look (colours/CSS of
  `src/web.cpp` translated in `STYLE`). Keep texts and status hints in sync with `src/web.cpp`.

Build everything: `./batch.sh [test firmware server exe deb]` (Git Bash; test/deb run in WSL Debian).
Tests: `bash test/run.sh` (Linux/WSL), Python only: `python -m unittest discover -s test/python`.

Gotchas:
- Logo is painted with QPainter (`desktop/logo.py`): QtSvg ignores `textLength`/`letter-spacing`.
- App icon = DC3 emblem + "BBX" (`logo.APP_ICON_SVG` frame/wreath, lettering painted, user decision 2026-12-19); Windows 11
  caption lime via DWM (`lime_title_bar`), scrollbars in the DC3 Electron colours.
- Rich-text QLabels have a 4 px document margin; `rich()` in the desktop app cancels it.
- WSL deb build needs Qt runtime libs (libGL, xcb-cursor, ...): apt line in README "Build all versions".
- Offscreen screenshots of the desktop UI: `QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts`.
- Git Bash -> WSL paths: use `MSYS_NO_PATHCONV=1` and `pwd -W`.
