from __future__ import annotations

import ipaddress
import logging
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from .config import BridgeConfig, ConfigError
from .node import BridgeNode

LOG = logging.getLogger(__name__)


class BridgeWindow:
    def __init__(self, config: BridgeConfig, config_path: Path):
        self.config = config
        self.config_path = config_path
        self.node: BridgeNode | None = None
        self._fatal_error_shown = ""

        self.root = tk.Tk()
        self.root.title("bumblebxx broadcast")
        self.root.geometry("940x720")
        self.root.minsize(760, 600)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        header = tk.Frame(self.root, background="#000000", padx=16, pady=8)
        header.pack(fill="x")
        self._logo_image = tk.PhotoImage(file=str(Path(__file__).with_name("logo.png")))
        tk.Label(header, image=self._logo_image, background="#000000", borderwidth=0).pack(side="left")
        self.state_label = tk.Label(
            header, text="Stopped", background="#000000", foreground="#32cd32", font=("TkDefaultFont", 11, "bold")
        )
        self.state_label.pack(side="right")

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.settings_tab = ttk.Frame(self.tabs, padding=16)
        self.status_tab = ttk.Frame(self.tabs, padding=16)
        self.tabs.add(self.settings_tab, text="Settings")
        self.tabs.add(self.status_tab, text="Status")

        self._build_settings()
        self._build_status()
        self._load_form(config)
        self.root.after(500, self.refresh)

    def _build_settings(self) -> None:
        frame = self.settings_tab
        frame.columnconfigure(1, weight=1)
        self.name_var = tk.StringVar()
        self.local_ip_var = tk.StringVar()
        self.udp_ports_var = tk.StringVar()
        self.tcp_port_var = tk.StringVar()
        self.shared_key_var = tk.StringVar()

        fields = [
            ("Name / hostname", self.name_var),
            ("Local IPv4 override (blank = automatic)", self.local_ip_var),
            ("UDP ports to receive", self.udp_ports_var),
            ("Mesh TCP port", self.tcp_port_var),
        ]
        for row, (label, variable) in enumerate(fields):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=6)
            ttk.Entry(frame, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=6)

        row = len(fields)
        ttk.Label(frame, text="All node IPv4 addresses").grid(
            row=row, column=0, sticky="nw", padx=(0, 12), pady=6
        )
        self.nodes_text = tk.Text(frame, height=6, width=48, wrap="none")
        self.nodes_text.grid(row=row, column=1, sticky="nsew", pady=6)
        frame.rowconfigure(row, weight=1)
        ttk.Label(frame, text="Shared key").grid(row=row + 1, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Entry(frame, textvariable=self.shared_key_var, show="*").grid(
            row=row + 1, column=1, sticky="ew", pady=6
        )
        ttk.Label(
            frame,
            text="Use the same node list, TCP port, and shared key on every bridge. "
            "The local IP is detected per peer route unless overridden.",
            wraplength=670,
        ).grid(row=row + 2, column=0, columnspan=2, sticky="w", pady=(4, 12))

        buttons = ttk.Frame(frame)
        buttons.grid(row=row + 3, column=0, columnspan=2, sticky="ew")
        ttk.Button(buttons, text="Save settings", command=self.save_settings).pack(side="left")
        self.start_button = ttk.Button(buttons, text="Start bridge", command=self.start_bridge)
        self.start_button.pack(side="right", padx=(8, 0))
        self.stop_button = ttk.Button(buttons, text="Stop bridge", command=self.stop_bridge, state="disabled")
        self.stop_button.pack(side="right")

    def _build_status(self) -> None:
        frame = self.status_tab
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        self.summary = tk.StringVar(value="Bridge is stopped.")
        ttk.Label(frame, textvariable=self.summary, wraplength=850).grid(
            row=0, column=0, sticky="ew", pady=(0, 12)
        )

        ttk.Label(frame, text="Peers", font=("TkDefaultFont", 11, "bold")).grid(
            row=1, column=0, sticky="w", pady=(0, 4)
        )
        peer_columns = ("ip", "local_ip", "state", "direction", "rx", "tx", "drops")
        self.peer_table = ttk.Treeview(frame, columns=peer_columns, show="headings", height=8)
        for column, title, width in (
            ("ip", "Peer IP", 130),
            ("local_ip", "Local route IP", 130),
            ("state", "State", 100),
            ("direction", "Direction", 90),
            ("rx", "RX", 70),
            ("tx", "TX", 70),
            ("drops", "Drops", 70),
        ):
            self.peer_table.heading(column, text=title)
            self.peer_table.column(column, width=width, anchor="w" if column in ("ip", "state") else "center")
        self.peer_table.grid(row=2, column=0, sticky="nsew")
        peer_scroll = ttk.Scrollbar(frame, orient="vertical", command=self.peer_table.yview)
        peer_scroll.grid(row=2, column=1, sticky="ns")
        self.peer_table.configure(yscrollcommand=peer_scroll.set)

        ttk.Label(frame, text="UDP ports", font=("TkDefaultFont", 11, "bold")).grid(
            row=3, column=0, sticky="w", pady=(16, 4)
        )
        port_columns = ("port", "listening", "received", "sent", "errors")
        self.port_table = ttk.Treeview(frame, columns=port_columns, show="headings", height=7)
        for column, title, width in (
            ("port", "Port", 120),
            ("listening", "Listening", 120),
            ("received", "Received locally", 150),
            ("sent", "Sent locally", 150),
            ("errors", "Errors", 100),
        ):
            self.port_table.heading(column, text=title)
            self.port_table.column(column, width=width, anchor="center")
        self.port_table.grid(row=4, column=0, sticky="ew")

        self.log_line = tk.StringVar(value=f"Configuration: {self.config_path}")
        ttk.Label(frame, textvariable=self.log_line, wraplength=850).grid(
            row=5, column=0, sticky="ew", pady=(12, 0)
        )

    def _load_form(self, config: BridgeConfig) -> None:
        self.name_var.set(config.name)
        self.local_ip_var.set(config.local_ip)
        self.udp_ports_var.set(", ".join(str(port) for port in config.udp_ports))
        self.tcp_port_var.set(str(config.tcp_port))
        self.shared_key_var.set(config.shared_key)
        self.nodes_text.delete("1.0", "end")
        self.nodes_text.insert("1.0", "\n".join(config.nodes))

    def _read_form(self) -> BridgeConfig:
        port_values = self.udp_ports_var.get().replace(";", ",").replace("\n", ",").split(",")
        udp_ports: list[int] = []
        for value in port_values:
            token = value.strip()
            if token:
                try:
                    udp_ports.append(int(token))
                except ValueError as exc:
                    raise ConfigError(f"Invalid UDP port: {token}") from exc
        node_values = self.nodes_text.get("1.0", "end").replace(";", "\n").replace(",", "\n").splitlines()
        nodes = [value.strip() for value in node_values if value.strip()]
        try:
            tcp_port = int(self.tcp_port_var.get().strip())
        except ValueError as exc:
            raise ConfigError("TCP port must be a number") from exc
        local_ip = self.local_ip_var.get().strip()
        if local_ip:
            try:
                local_ip = str(ipaddress.IPv4Address(local_ip))
            except ipaddress.AddressValueError as exc:
                raise ConfigError(f"Invalid local IPv4 address: {local_ip}") from exc
        config = BridgeConfig(
            name=self.name_var.get().strip(),
            udp_ports=udp_ports,
            tcp_port=tcp_port,
            nodes=nodes,
            shared_key=self.shared_key_var.get(),
            local_ip=local_ip,
        )
        config.validate()
        return config

    def save_settings(self) -> bool:
        try:
            config = self._read_form()
            config.save(self.config_path)
        except ConfigError as exc:
            messagebox.showerror("Invalid settings", str(exc), parent=self.root)
            return False
        self.config = config
        self._load_form(config)
        self.log_line.set(f"Saved configuration: {self.config_path}")
        return True

    def start_bridge(self) -> None:
        if self.node and self.node.status()["running"]:
            return
        if not self.save_settings():
            return
        self.node = BridgeNode(self.config)
        self._fatal_error_shown = ""
        self.node.start()
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.tabs.select(self.status_tab)
        self.state_label.configure(text="Starting…")

    def stop_bridge(self) -> None:
        if self.node:
            try:
                self.node.stop()
            except RuntimeError as exc:
                messagebox.showerror("Stop failed", str(exc), parent=self.root)
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.state_label.configure(text="Stopped")
        self.summary.set("Bridge is stopped.")

    def refresh(self) -> None:
        if self.node:
            status = self.node.status()
            self.state_label.configure(text="Running" if status["running"] else "Stopped")
            self.summary.set(self._summary(status))
            self._refresh_table(self.peer_table, status["peers"], "ip")
            self._refresh_table(self.port_table, status["ports"], "port")
            if status["fatal_error"] and status["fatal_error"] != self._fatal_error_shown:
                self._fatal_error_shown = status["fatal_error"]
                messagebox.showerror("Bridge error", status["fatal_error"], parent=self.root)
                self.start_button.configure(state="normal")
                self.stop_button.configure(state="disabled")
            if not status["running"] and not status["fatal_error"]:
                self.start_button.configure(state="normal")
                self.stop_button.configure(state="disabled")
        self.root.after(500, self.refresh)

    @staticmethod
    def _summary(status: dict[str, object]) -> str:
        peers = status["peers"]
        connected = sum(1 for peer in peers if peer["state"] == "up")
        total = len(peers)
        local_ips = ", ".join(status["local_ips"]) or "not detected"
        return (
            f"{status['name']} · local IPs: {local_ips} · TCP {status['tcp_port']} · "
            f"{connected}/{total} peers connected · uptime {status['uptime']} s · "
            f"rejected {status['rejected']} · own drops {status['own_drops']} · "
            f"duplicate drops {status['duplicate_drops']}"
        )

    @staticmethod
    def _refresh_table(table: ttk.Treeview, rows: list[dict[str, object]], key_name: str) -> None:
        existing = {str(item) for item in table.get_children()}
        expected: set[str] = set()
        for index, row in enumerate(rows):
            key = str(row[key_name])
            item_id = f"{key}-{index}"
            expected.add(item_id)
            values = BridgeWindow._row_values(row)
            if item_id in existing:
                table.item(item_id, values=values, tags=())
            else:
                table.insert("", "end", iid=item_id, values=values)
        for item_id in existing - expected:
            table.delete(item_id)

    @staticmethod
    def _row_values(row: dict[str, object]) -> tuple[object, ...]:
        if "ip" in row:
            return (
                row["ip"],
                row["local_ip"] or "auto",
                row["state"],
                "outgoing" if row["dir"] == "out" else "incoming",
                row["rx"],
                row["tx"],
                row["drops"],
            )
        return (row["port"], "yes" if row["listen"] else "no", row["in"], row["out"], row["err"])

    def close(self) -> None:
        self.stop_bridge()
        self.root.destroy()

    def run(self) -> int:
        self.root.mainloop()
        return 0


def launch(config: BridgeConfig, config_path: Path) -> int:
    try:
        return BridgeWindow(config, config_path).run()
    except tk.TclError as exc:
        LOG.exception("Could not start desktop UI")
        messagebox.showerror("Desktop UI error", str(exc))
        return 1
