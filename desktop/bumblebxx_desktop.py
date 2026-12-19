"""bumblebxx broadcast desktop app (Windows .exe / Debian .deb), PySide6 widgets.

Looks and behaves like the WT32-ETH01 web UI (src/web.cpp): same header, tabs, cards, pills, colours and
texts. The bridge itself is server/bumblebxx_server.py, imported as a module.
PC-specific: no network/DHCP settings and no firmware upload; 'Restart' restarts the bridge, not the device.
"""
from __future__ import annotations

import html
import platform
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

import PySide6  # noqa: E402
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QFont, QIcon, QIntValidator, QLinearGradient, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QLayoutItem, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

import bumblebxx_server as bx  # noqa: E402
from logo import LogoWidget, app_icon  # noqa: E402

LIME, ORANGE, RED, STEEL = "#8be022", "#f5a01e", "#e5322d", "#4682b4"
TXT, MUT, CARD, LINE, INPUT_BG = "#fff", "#9aa7b4", "#252a31", "#3a414b", "#1b2026"
LEVEL = {"ok": "", "warn": "o", "bad": "r"}  # web UI css classes

# CSS of src/web.cpp translated to Qt style sheets (px = CSS px at 16 px base font)
STYLE = f"""
QWidget {{ color: {TXT}; }}
#header {{ background: #000; border-bottom: 3px solid {LIME}; }}
QScrollArea, #page, #content {{ background: transparent; border: 0; }}
QPushButton[cls="tab"] {{ background: none; border: 0; border-bottom: 3px solid transparent; border-radius: 8px;
    font-weight: 700; font-size: 17px; padding: 8px 16px; }}
QPushButton[cls="tab"][on="true"] {{ background: #4a5059; border-bottom-color: {ORANGE}; }}
QLabel[cls="pill"] {{ border: 2px solid {LIME}; color: {LIME}; border-radius: 13px; padding: 3px 12px;
    font-weight: 700; font-size: 14px; }}
QLabel[cls="pill"][lv="o"] {{ border-color: {ORANGE}; color: {ORANGE}; }}
QLabel[cls="pill"][lv="r"] {{ border-color: {RED}; color: {RED}; }}
QLabel[cls="pill"][lv="s"] {{ border-color: {STEEL}; color: #8fb6da; }}
QFrame[cls="card"] {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame[cls="card"] QLabel, QFrame[cls="card"] QCheckBox {{ background: transparent; border: 0; }}
QLabel[cls="ttl"] {{ font-weight: 800; font-size: 16px; }}
QLabel[cls="k"] {{ color: {MUT}; font-weight: 700; font-size: 14px; }}
QLabel[cls="err"] {{ color: {RED}; font-weight: 700; }}
QLabel[cls="ip"] {{ font-size: 20px; font-weight: 800; }}
QLabel[cls="box"] {{ border: 2px solid {LIME}; color: {LIME}; border-radius: 6px; padding: 4px 12px;
    font-weight: 800; font-size: 20px; }}
QFrame[cls="card"] QLabel[cls="pill"] {{ border: 2px solid {LIME}; border-radius: 13px; }}
QFrame[cls="card"] QLabel[cls="pill"][lv="o"] {{ border-color: {ORANGE}; }}
QFrame[cls="card"] QLabel[cls="pill"][lv="r"] {{ border-color: {RED}; }}
QFrame[cls="card"] QLabel[cls="box"] {{ border: 2px solid {LIME}; border-radius: 6px; }}
QFrame[cls="card"] QLabel[cls="box"][lv="o"] {{ border-color: {ORANGE}; color: {ORANGE}; }}
QLabel[cls="st"] {{ font-size: 15px; }}
QLabel[cls="st"][mut="true"] {{ color: {MUT}; }}
QLabel[cls="td"] {{ padding: 6px 4px; border: 0; border-bottom: 1px solid {LINE}; }}
QFrame[cls="card"] QLabel[cls="td"] {{ border-bottom: 1px solid {LINE}; }}
QLabel[cls="td"][th="true"] {{ color: {MUT}; font-weight: 700; }}
QLabel[cls="label"] {{ color: {MUT}; font-weight: 700; padding-top: 12px; }}
QLineEdit, QPlainTextEdit {{ padding: 9px; background: {INPUT_BG}; color: {TXT}; border: 1px solid {LINE};
    border-radius: 6px; font-size: 16px; selection-background-color: {LIME}; selection-color: #15191e; }}
QPlainTextEdit {{ padding: 5px; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {LIME}; }}
QCheckBox {{ color: {MUT}; font-weight: 700; spacing: 6px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {LINE}; border-radius: 3px; background: #fff; }}
QCheckBox::indicator:checked {{ background: {LIME}; border-color: {LIME}; }}
QPushButton[cls="btn"] {{ padding: 9px 20px; border-radius: 8px; font-weight: 800; font-size: 16px;
    background: none; border: 2px solid {LIME}; color: {LIME}; }}
QPushButton[cls="btn"]:hover {{ background: {LIME}; color: #15191e; }}
QPushButton[cls="btn"][lv="o"] {{ border-color: {ORANGE}; color: {ORANGE}; }}
QPushButton[cls="btn"][lv="o"]:hover {{ background: {ORANGE}; color: #15191e; }}
QPushButton[cls="btn"][lv="r"] {{ border-color: {RED}; color: {RED}; }}
QPushButton[cls="btn"][lv="r"]:hover {{ background: {RED}; color: #fff; }}
QScrollBar:vertical {{ background: #0f1012; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: #0f1012; height: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #33373f; border-radius: 3px; min-height: 30px; margin: 3px; }}
QScrollBar::handle:horizontal {{ background: #33373f; border-radius: 3px; min-width: 30px; margin: 3px; }}
QScrollBar::handle:hover {{ background: #808080; }}
QScrollBar::handle:pressed {{ background: #ffb347; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
"""


def lime_title_bar(window: QWidget) -> None:
    """Windows 11: lime caption with black text, like the DM5XX Electron apps (DWM caption colour attributes).

    Older Windows versions and other systems keep their native title bar (the call fails quietly)."""
    if sys.platform != "win32":
        return
    import ctypes  # noqa: PLC0415 (Windows only)

    dwm_caption_color, dwm_text_color = 35, 36  # DWMWA_CAPTION_COLOR, DWMWA_TEXT_COLOR (Windows 11 build 22000+)
    hwnd = ctypes.c_void_p(int(window.winId()))
    for attribute, colorref in ((dwm_caption_color, 0x0032CD32), (dwm_text_color, 0x00000000)):  # COLORREF 0x00BBGGRR
        value = ctypes.c_uint32(colorref)
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
        except (AttributeError, OSError):
            return


def restyle(widget: QWidget, **props: object) -> None:
    """Sets dynamic properties (css classes) and re-applies the style sheet."""
    for key, value in props.items():
        widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def label(text: str = "", cls: str = "", **props: object) -> QLabel:
    widget = QLabel(text)
    widget.setProperty("cls", cls)
    for key, value in props.items():
        widget.setProperty(key, value)
    return widget


def small(text: str) -> str:
    """<small> of the web UI: muted, normal weight, smaller."""
    return f' <span style="color:{MUT};font-weight:400;font-size:13px">{html.escape(text)}</span>'


def rich(widget: QLabel) -> QLabel:
    """Rich-text QLabels get a 4 px QTextDocument margin; cancel it so text aligns like HTML."""
    widget.setTextFormat(Qt.TextFormat.RichText)
    widget.setContentsMargins(-4, -4, -4, 0)
    return widget


def form_label(text: str, hint: str = "") -> QLabel:
    widget = rich(label(html.escape(text) + (small(hint) if hint else ""), "label"))
    widget.setWordWrap(True)
    return widget


def button(text: str, level: str = "") -> QPushButton:
    widget = QPushButton(text)
    widget.setProperty("cls", "btn")
    widget.setProperty("lv", level)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


class Card(QFrame):
    """`.card`: padding 18px 20px."""

    def __init__(self, title: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("cls", "card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 18, 20, 18)
        self.body.setSpacing(0)
        if title:
            self.title_row = QHBoxLayout()
            self.title_row.setSpacing(12)
            self.title_row.addWidget(label(title, "ttl"))
            self.title_row.addStretch()
            self.body.addLayout(self.title_row)
            self.body.addSpacing(6)


class FlowLayout(QLayout):
    """Wrapping row layout (CSS inline-block / flex-wrap)."""

    def __init__(self, parent: QWidget | None = None, h_gap: int = 8, v_gap: int = 8):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h, self._v = h_gap, v_gap
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._place(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _place(self, rect: QRect, apply: bool) -> int:
        x, y, row_height = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and row_height:
                x, y, row_height = rect.x(), y + row_height + self._v, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._h
            row_height = max(row_height, hint.height())
        return y + row_height - rect.y()


def clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()


class PeerCard(Card):
    """One peer: IP, state pill, hint pill and text, counters (`#pc .card`)."""

    def __init__(self, ip: str):
        super().__init__()
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(label(ip, "ip"))
        self.state = label("", "pill")
        self.hint = label("", "pill")
        top.addWidget(self.state)
        top.addWidget(self.hint)
        top.addStretch()
        self.body.addLayout(top)
        self.text = label("")
        self.text.setWordWrap(True)
        self.body.addSpacing(6)
        self.body.addWidget(self.text)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(1, 1)
        self.values: dict[str, QLabel] = {}
        for row, (key, name) in enumerate((("dir", "Direction"), ("rx", "RX"), ("tx", "TX"), ("drops", "Drops"),
                                           ("connects", "Connections"))):
            grid.addWidget(label(name, "st", mut=True), row, 0)
            self.values[key] = label("", "st")
            grid.addWidget(self.values[key], row, 1)
        self.body.addSpacing(8)
        self.body.addLayout(grid)
        self.body.addStretch()

    def update_peer(self, peer: dict, tcp_port: int) -> None:
        restyle(self.state, lv=LEVEL[bx.STATE_LEVEL[peer["state"]]])
        self.state.setText(bx.STATE_LABEL[peer["state"]])
        hint = bx.peer_hint(peer, tcp_port)
        self.hint.setVisible(bool(hint))
        self.text.setVisible(bool(hint))
        if hint:
            self.hint.setText(hint[0])
            restyle(self.hint, lv="r" if hint[2] else "o")
            self.text.setText(hint[1])
            restyle(self.text, cls="err" if hint[2] else "k")
        self.values["dir"].setText("outgoing" if peer["dir"] == "out" else "incoming")
        for key in ("rx", "tx", "drops", "connects"):
            self.values[key].setText(str(peer[key]))


class PeerGrid(QWidget):
    """`.grid`: repeat(auto-fit, minmax(240px, 1fr)), gap 16px."""

    MIN_WIDTH, GAP = 240, 16

    def __init__(self):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(self.GAP)
        self.cards: dict[str, PeerCard] = {}
        self.placeholder = Card()
        self.placeholder.body.addWidget(label("No nodes configured", "k"))
        self._columns = 0

    def update_peers(self, peers: list[dict], tcp_port: int) -> None:
        ips = [p["ip"] for p in peers]
        if list(self.cards) != ips:
            for card in self.cards.values():
                card.deleteLater()
            self.cards = {ip: PeerCard(ip) for ip in ips}
            self._columns = 0
        for peer in peers:
            self.cards[peer["ip"]].update_peer(peer, tcp_port)
        self._arrange()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        fit = max(1, (self.width() + self.GAP) // (self.MIN_WIDTH + self.GAP))
        columns = min(fit, max(1, len(self.cards)))  # auto-fit: empty tracks collapse
        if columns == self._columns and self.grid.count():
            return
        self._columns = columns
        while self.grid.count():
            self.grid.takeAt(0)
        widgets = list(self.cards.values()) or [self.placeholder]
        self.placeholder.setVisible(not self.cards)
        for index, widget in enumerate(widgets):
            self.grid.addWidget(widget, index // columns, index % columns)
        for column in range(16):
            self.grid.setColumnStretch(column, 1 if column < columns else 0)


class StatusPage(QWidget):
    """`section#st`: mesh card, peer grid, UDP port table."""

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        mesh = Card()
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(label("Mesh", "ttl"))
        self.hs = label("…", "pill")
        self.hm = label("", "k")
        top.addWidget(self.hs)
        top.addWidget(self.hm)
        top.addStretch()
        mesh.body.addLayout(top)
        mesh.body.addSpacing(6)
        self.fatal = label("", "err")
        self.fatal.setWordWrap(True)
        self.fatal.hide()
        mesh.body.addWidget(self.fatal)
        self.big = rich(QLabel())
        mesh.body.addWidget(self.big)
        self.boxes = FlowLayout()
        box_host = QWidget()
        box_host.setLayout(self.boxes)
        mesh.body.addSpacing(8)
        mesh.body.addWidget(box_host)
        layout.addWidget(mesh)

        self.peers = PeerGrid()
        layout.addWidget(self.peers)

        ports = Card("UDP ports")
        self.table = QGridLayout()
        self.table.setSpacing(0)
        ports.body.addLayout(self.table)
        self.mx = label("", "k")
        ports.body.addSpacing(14)
        ports.body.addWidget(self.mx)
        layout.addWidget(ports)
        layout.addStretch()

    def update_status(self, s: dict) -> None:
        up, total, text, level = bx.mesh_summary(s)
        self.hs.setText(text)
        restyle(self.hs, lv=LEVEL[level])
        self.hm.setText(f"{s['name']} · {s['ip']} · TCP {s['tcpPort']} · Uptime {bx.format_uptime(s['uptime'])}")
        self.fatal.setVisible(bool(s["fatal_error"]))
        self.fatal.setText(f"Bridge stopped: {s['fatal_error']}")
        self.big.setText(f'<span style="font-size:58px;font-weight:800">{up if s["running"] else "–"}</span>'
                         f'<span style="font-size:18px;color:{MUT}"> / {total} peers</span>')
        clear_layout(self.boxes)
        listened = [p["port"] for p in s["ports"] if p["listen"]]
        for port in listened:
            self.boxes.addWidget(label(str(port), "box"))
        if not listened:
            self.boxes.addWidget(label("no listened ports", "box", lv="o"))
        self.boxes.addWidget(label("UDP", "box", lv="o"))
        self.peers.update_peers(s["peers"], s["tcpPort"])

        clear_layout(self.table)
        heads = ("Port", "listened", "received locally", "sent locally", "errors")
        for column, head in enumerate(heads):
            self.table.addWidget(label(head, "td", th=True), 0, column)
        for row, p in enumerate(s["ports"], start=1):
            for column, value in enumerate((p["port"], "yes" if p["listen"] else "–", p["in"], p["out"], p["err"])):
                self.table.addWidget(label(str(value), "td"), row, column)
        self.mx.setText(bx.misc_line(s))


class SettingsPage(QWidget):
    """`section#cf`: Network card adapted to a PC (name + optional local IPv4), Bridge card as on the device."""

    def __init__(self, ctl: bx.BridgeController, on_saved):
        super().__init__()
        self.ctl, self.on_saved = ctl, on_saved
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        net = Card("Network")
        net.body.addWidget(form_label("Name / hostname", "(a-z, 0-9, -)"))
        self.name = QLineEdit()
        net.body.addWidget(self.name)
        net.body.addWidget(form_label("Local IPv4", "(empty = automatic per peer route; set only on multi-interface "
                                                    "hosts that must use one source address)"))
        self.local_ip = QLineEdit()
        self.local_ip.setPlaceholderText("automatic")
        net.body.addWidget(self.local_ip)
        layout.addWidget(net)

        br = Card("Bridge")
        br.body.addWidget(form_label("UDP ports this node listens on",
                                     f"(comma-separated, max. {bx.MAX_UDP_PORTS}, empty = receive only. Packets "
                                     "from other nodes are always sent on their original port)"))
        self.ports = QLineEdit()
        self.ports.setPlaceholderText("5555, 5556, 4992")
        br.body.addWidget(self.ports)
        br.body.addWidget(form_label("Mesh TCP port", f"(default {bx.DEFAULT_TCP_PORT}, must be the same on all nodes)"))
        self.tcp = QLineEdit()
        self.tcp.setValidator(QIntValidator(1, 65535, self))
        br.body.addWidget(self.tcp)
        br.body.addWidget(form_label("All nodes", f"(one IP per line, own IP may be included, max. {bx.MAX_NODES})"))
        self.nodes = QPlainTextEdit()
        self.nodes.setFixedHeight(128)
        self.nodes.setTabChangesFocus(True)
        br.body.addWidget(self.nodes)
        br.body.addWidget(form_label("Shared key", "(empty = unchanged, same on all nodes)"))
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("••••••")
        br.body.addWidget(self.key)
        save = button("Save && restart")
        save.clicked.connect(self.save)
        row = QHBoxLayout()
        row.addWidget(save)
        row.addStretch()
        br.body.addSpacing(16)
        br.body.addLayout(row)
        self.message = label("")
        self.message.setWordWrap(True)
        self.message.hide()
        br.body.addSpacing(8)
        br.body.addWidget(self.message)
        layout.addWidget(br)
        layout.addStretch()
        self.load()

    def load(self) -> None:
        c = self.ctl.config
        self.name.setText(c.name)
        self.local_ip.setText(c.local_ip)
        self.ports.setText(bx.ports_text(c.udp_ports))
        self.tcp.setText(str(c.tcp_port))
        self.nodes.setPlainText("\n".join(c.nodes))
        self.key.clear()

    def save(self) -> None:
        draft = self.ctl.config.copy()
        try:
            draft.name = self.name.text().strip()
            draft.local_ip = self.local_ip.text().strip()
            draft.udp_ports = bx.parse_ports(self.ports.text())
            if not self.tcp.text().strip().isdigit():
                raise bx.ConfigError("Invalid TCP port (1–65535, not 80)")
            draft.tcp_port = int(self.tcp.text())
            draft.nodes = bx.parse_nodes(self.nodes.toPlainText())
            if self.key.text():
                draft.shared_key = self.key.text()
            self.ctl.apply(draft)
        except (bx.ConfigError, OSError, RuntimeError) as exc:
            self.show_message(f"Error: {exc}", "err")
            return
        self.load()
        self.show_message("Saved. Bridge restarted.", "ttl")
        self.on_saved()

    def show_message(self, text: str, cls: str) -> None:
        self.message.setText(text)
        restyle(self.message, cls=cls)
        self.message.show()


class UpdatePage(QWidget):
    """`section#fw` on a PC: version information instead of firmware upload; 'Restart' restarts the bridge."""

    def __init__(self, ctl: bx.BridgeController, on_restart):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        info = Card("Version")
        running = label(f"Running: {bx.__version__} · Python {platform.python_version()} · Qt {PySide6.__version__} · "
                        f"{platform.system()} {platform.machine()}", "k")
        running.setWordWrap(True)
        info.body.addWidget(running)
        path = label(f"Configuration: {ctl.config_path}", "k")
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path.setWordWrap(True)
        info.body.addSpacing(6)
        info.body.addWidget(path)
        note = label("To update, install the new .exe or .deb; settings are kept.", "k")
        info.body.addSpacing(6)
        info.body.addWidget(note)
        layout.addWidget(info)

        dev = Card("Bridge")
        restart = button("Restart", "r")
        restart.clicked.connect(on_restart)
        row = QHBoxLayout()
        row.addWidget(restart)
        row.addStretch()
        dev.body.addSpacing(10)
        dev.body.addLayout(row)
        layout.addWidget(dev)
        layout.addStretch()


class Header(QFrame):
    """Logo, tab buttons and status pills (`header`)."""

    TABS = (("st", "Status"), ("cf", "Settings"), ("fw", "Update"))

    def __init__(self, on_tab):
        super().__init__()
        self.setObjectName("header")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row = QHBoxLayout(self)
        row.setContentsMargins(22, 12, 22, 15)
        row.setSpacing(22)
        row.addWidget(LogoWidget(52))
        nav = QHBoxLayout()
        nav.setSpacing(6)
        self.tabs: dict[str, QPushButton] = {}
        for key, text in self.TABS:
            tab = QPushButton(text)
            tab.setProperty("cls", "tab")
            tab.setCursor(Qt.CursorShape.PointingHandCursor)
            tab.clicked.connect(lambda _=False, k=key: on_tab(k))
            nav.addWidget(tab)
            self.tabs[key] = tab
        row.addLayout(nav)
        row.addStretch()
        self.pw = label("check TCP port", "pill", lv="r")
        self.pw.hide()
        self.pp = label("…", "pill")
        self.lv = label("live", "pill")
        for pill in (self.pw, self.pp, self.lv):
            row.addWidget(pill)
        row.setSpacing(10)

    def select(self, key: str) -> None:
        for name, tab in self.tabs.items():
            restyle(tab, on=name == key)

    def update_status(self, s: dict) -> None:
        up, total, _, level = bx.mesh_summary(s)
        self.pp.setText(f"{up}/{total} peers connected" if total else "no peers")
        restyle(self.pp, lv=LEVEL[level])
        self.pw.setVisible(bx.tcp_port_warning(s))
        self.lv.setText("live" if s["running"] else "stopped")
        restyle(self.lv, lv="" if s["running"] else "r")


class MainWindow(QWidget):
    def __init__(self, ctl: bx.BridgeController):
        super().__init__()
        self.ctl = ctl
        self.setWindowTitle(bx.APP_NAME)
        self.resize(1180, 860)
        self.setMinimumWidth(560)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = Header(self.select)
        outer.addWidget(self.header)

        self.pages = QStackedWidget()
        self.status_page = StatusPage()
        self.settings_page = SettingsPage(ctl, self.refresh)
        self.update_page = UpdatePage(ctl, self.restart_bridge)
        self.keys = [key for key, _ in Header.TABS]
        for page in (self.status_page, self.settings_page, self.update_page):
            self.pages.addWidget(page)

        # `main{max-width:1100px;margin:auto;padding:22px}`
        content = QWidget()
        content.setObjectName("content")
        content.setMaximumWidth(1100 + 44)
        inner = QVBoxLayout(content)
        inner.setContentsMargins(22, 22, 22, 22)
        inner.addWidget(self.pages)
        page = QWidget()
        page.setObjectName("page")
        centre = QHBoxLayout(page)
        centre.setContentsMargins(0, 0, 0, 0)
        centre.addWidget(content)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(scroll)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.select("st" if ctl.config_path.exists() else "cf")
        self.refresh()

    def paintEvent(self, _event) -> None:  # noqa: N802
        """`background: linear-gradient(160deg, #1f242b, #15191e 70%)`."""
        p = QPainter(self)
        gradient = QLinearGradient(0, 0, self.width() * 0.36, self.height())
        gradient.setColorAt(0, QColor("#1f242b"))
        gradient.setColorAt(0.7, QColor("#15191e"))
        gradient.setColorAt(1, QColor("#15191e"))
        p.fillRect(self.rect(), gradient)
        p.end()

    def select(self, key: str) -> None:
        self.header.select(key)
        index = self.keys.index(key)
        for i in range(self.pages.count()):  # hidden pages must not set the scroll height
            policy = QSizePolicy.Policy.Preferred if i == index else QSizePolicy.Policy.Ignored
            self.pages.widget(i).setSizePolicy(policy, policy)
        self.pages.setCurrentIndex(index)
        self.pages.adjustSize()

    def refresh(self) -> None:
        status = self.ctl.status()
        self.header.update_status(status)
        self.status_page.update_status(status)

    def restart_bridge(self) -> None:
        try:
            self.ctl.restart()
        except (bx.ConfigError, OSError, RuntimeError):
            pass
        self.select("st")
        QTimer.singleShot(300, self.refresh)

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.ctl.stop()
        except RuntimeError:
            pass
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("bumblebxx broadcast")
    font = QFont()
    font.setFamilies(["Nunito", "Segoe UI", "Ubuntu", "Cantarell", "Noto Sans", "DejaVu Sans"])
    font.setPixelSize(16)
    app.setFont(font)
    app.setStyleSheet(STYLE)
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(QPixmap.fromImage(app_icon(size)))
    app.setWindowIcon(icon)

    path = bx.default_config_path()
    try:
        ctl = bx.BridgeController(path)
    except bx.ConfigError as exc:
        QMessageBox.warning(None, bx.APP_NAME, f"{exc}\n\nStarting with default settings; saving overwrites the file.")
        ctl = bx.BridgeController(path, bx.BridgeConfig())
    if ctl.config_path.exists():
        try:
            ctl.start()
        except (bx.ConfigError, OSError, RuntimeError):
            pass
    window = MainWindow(ctl)
    window.show()
    lime_title_bar(window)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
