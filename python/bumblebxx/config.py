from __future__ import annotations

import ipaddress
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MAX_NODES = 16
MAX_UDP_PORTS = 16
MAX_KEY_BYTES = 32
DEFAULT_TCP_PORT = 5555
_NAME_RE = re.compile(r"^[A-Za-z0-9-]{1,23}$")


class ConfigError(ValueError):
    pass


def default_config_path() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", Path.home()))
        return root / "bumblebxx" / "config.json"
    if os.sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "bumblebxx" / "config.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "bumblebxx" / "config.json"


@dataclass
class BridgeConfig:
    name: str = "bumblebxx-node"
    udp_ports: list[int] = field(default_factory=list)
    tcp_port: int = DEFAULT_TCP_PORT
    nodes: list[str] = field(default_factory=list)
    shared_key: str = "change-me"
    local_ip: str = ""

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> BridgeConfig:
        if not isinstance(raw, dict):
            raise ConfigError("Configuration must be a JSON object")
        allowed = {"name", "udp_ports", "tcp_port", "nodes", "shared_key", "local_ip"}
        unknown = set(raw) - allowed
        if unknown:
            raise ConfigError(f"Unknown configuration field(s): {', '.join(sorted(unknown))}")
        try:
            config = cls(**raw)
        except TypeError as exc:
            raise ConfigError(f"Invalid configuration: {exc}") from exc
        config.validate()
        return config

    @classmethod
    def load(cls, path: Path) -> BridgeConfig:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ConfigError(f"Configuration file not found: {path}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"Cannot read configuration {path}: {exc}") from exc
        return cls.from_dict(raw)

    def validate(self) -> None:
        if not isinstance(self.name, str) or not _NAME_RE.fullmatch(self.name):
            raise ConfigError("Name must contain 1–23 letters, digits, or hyphens")
        if not isinstance(self.udp_ports, list) or len(self.udp_ports) > MAX_UDP_PORTS:
            raise ConfigError(f"At most {MAX_UDP_PORTS} UDP ports are allowed")
        seen_ports: set[int] = set()
        for port in self.udp_ports:
            if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
                raise ConfigError(f"Invalid UDP port: {port!r}")
            if port in seen_ports:
                raise ConfigError(f"Duplicate UDP port: {port}")
            seen_ports.add(port)
        if isinstance(self.tcp_port, bool) or not isinstance(self.tcp_port, int) or not 1 <= self.tcp_port <= 65535:
            raise ConfigError("TCP port must be between 1 and 65535")
        if self.tcp_port == 80:
            raise ConfigError("TCP port 80 is reserved for the web interface on WT32 devices")
        if not isinstance(self.nodes, list) or len(self.nodes) > MAX_NODES:
            raise ConfigError(f"At most {MAX_NODES} node IP addresses are allowed")
        normalized_nodes: list[str] = []
        seen_nodes: set[str] = set()
        for value in self.nodes:
            address = self._ipv4(value, "node IP")
            if address == "0.0.0.0":
                raise ConfigError("Node IP cannot be 0.0.0.0")
            if address not in seen_nodes:
                normalized_nodes.append(address)
                seen_nodes.add(address)
        self.nodes = normalized_nodes
        if not isinstance(self.shared_key, str) or "\0" in self.shared_key:
            raise ConfigError("Shared key must be text without NUL characters")
        key_bytes = self.shared_key.encode("utf-8")
        if not 1 <= len(key_bytes) <= MAX_KEY_BYTES:
            raise ConfigError(f"Shared key must be 1–{MAX_KEY_BYTES} UTF-8 bytes")
        if not isinstance(self.local_ip, str):
            raise ConfigError("Local IP must be a string")
        if self.local_ip:
            self.local_ip = self._ipv4(self.local_ip, "local IP")

    @staticmethod
    def _ipv4(value: object, label: str) -> str:
        if not isinstance(value, str):
            raise ConfigError(f"{label} must be an IPv4 address")
        try:
            return str(ipaddress.IPv4Address(value.strip()))
        except ipaddress.AddressValueError as exc:
            raise ConfigError(f"Invalid {label}: {value}") from exc

    def save(self, path: Path) -> None:
        self.validate()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(asdict(self), indent=2) + "\n"
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
            ) as file:
                temporary = file.name
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
            if os.name != "nt":
                os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        except OSError as exc:
            if temporary:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
            raise ConfigError(f"Cannot save configuration {path}: {exc}") from exc

    @classmethod
    def example(cls) -> BridgeConfig:
        return cls(
            name="site-a",
            udp_ports=[4992],
            tcp_port=DEFAULT_TCP_PORT,
            nodes=["192.168.10.50", "192.168.20.50"],
            shared_key="replace-this-key",
        )
