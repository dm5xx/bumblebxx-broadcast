#!/usr/bin/env python3
"""bumblebxx broadcast - standalone bridge node (single file, Python 3.10+, standard library only).

Forwards local UDP broadcasts over a TCP mesh to other bridge nodes. The wire protocol is identical to
the WT32-ETH01 firmware (src/bridge.cpp), so this node can join a mesh with firmware nodes.

    python3 bumblebxx_server.py                 interactive console menu (status, settings, start/stop)
    python3 bumblebxx_server.py --service       headless foreground mode (systemd)
    python3 bumblebxx_server.py --help          all options

The desktop app (desktop/bumblebxx_desktop.py) imports this file as a module: BridgeConfig, BridgeNode
and the status helpers below are its core.
"""
from __future__ import annotations

import argparse
import collections
import errno
import ipaddress
import json
import logging
import os
import re
import selectors
import signal
import socket
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

__version__ = "1.0.0"
APP_NAME = "bumblebxx broadcast"
LOG = logging.getLogger("bumblebxx")

# ============================================================================ protocol (= src/bridge.cpp)

MAGIC = b"BRG1"
MAX_PAYLOAD = 1472
FRAME_HEADER_SIZE = 4
HANDSHAKE_SIZE = 8
MAX_FRAME_SIZE = FRAME_HEADER_SIZE + MAX_PAYLOAD


class ProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class Frame:
    port: int
    payload: bytes


def fnv1a(data: bytes) -> int:
    value = 2166136261
    for octet in data:
        value = ((value ^ octet) * 16777619) & 0xFFFFFFFF
    return value


def encode_handshake(key: str) -> bytes:
    return MAGIC + fnv1a(key.encode("utf-8")).to_bytes(4, "big")


def encode_frame(port: int, payload: bytes) -> bytes:
    if not 0 <= port <= 65535:
        raise ProtocolError("UDP port must be between 0 and 65535")
    if len(payload) > MAX_PAYLOAD:
        raise ProtocolError(f"UDP payload exceeds {MAX_PAYLOAD} bytes")
    return len(payload).to_bytes(2, "big") + port.to_bytes(2, "big") + payload


class FrameDecoder:
    """Reassembles length-prefixed frames from a TCP byte stream."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[Frame]:
        self._buffer.extend(data)
        frames: list[Frame] = []
        offset = 0
        while len(self._buffer) - offset >= FRAME_HEADER_SIZE:
            length = int.from_bytes(self._buffer[offset:offset + 2], "big")
            port = int.from_bytes(self._buffer[offset + 2:offset + 4], "big")
            if length > MAX_PAYLOAD:
                self._buffer.clear()
                raise ProtocolError(f"UDP payload exceeds {MAX_PAYLOAD} bytes")
            end = offset + FRAME_HEADER_SIZE + length
            if len(self._buffer) < end:
                break
            frames.append(Frame(port, bytes(self._buffer[offset + 4:end])))
            offset = end
        if offset:
            del self._buffer[:offset]
        if len(self._buffer) > MAX_FRAME_SIZE:
            self._buffer.clear()
            raise ProtocolError("receive buffer exceeded the maximum frame size")
        return frames

    def clear(self) -> None:
        self._buffer.clear()


# ============================================================================ configuration (= src/config.cpp)

MAX_NODES = 16
MAX_UDP_PORTS = 16
MAX_KEY_BYTES = 32
DEFAULT_TCP_PORT = 5555
_NAME_RE = re.compile(r"^[A-Za-z0-9-]{1,23}$")


class ConfigError(ValueError):
    pass


def default_config_path() -> Path:
    """Per-user path; root on Linux uses /etc/bumblebxx/config.json (system service)."""
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", Path.home())) / "bumblebxx" / "config.json"
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return Path("/etc/bumblebxx/config.json")
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "bumblebxx" / "config.json"


def parse_ports(text: str) -> list[int]:
    """Comma/space separated UDP port list as typed in the UI."""
    ports: list[int] = []
    for item in re.split(r"[,\s;]+", text.strip()):
        if not item:
            continue
        if not item.isdigit() or not 1 <= int(item) <= 65535:
            raise ConfigError(f"Invalid UDP port: {item}")
        if int(item) not in ports:
            ports.append(int(item))
    if len(ports) > MAX_UDP_PORTS:
        raise ConfigError(f"At most {MAX_UDP_PORTS} UDP ports are allowed")
    return ports


def parse_nodes(text: str) -> list[str]:
    """Node IPs, one per line (commas and spaces are accepted as well)."""
    return [item for item in re.split(r"[,\s;]+", text.strip()) if item]


def ports_text(ports: list[int]) -> str:
    return ", ".join(str(port) for port in ports)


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
        unknown = set(raw) - {"name", "udp_ports", "tcp_port", "nodes", "shared_key", "local_ip"}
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

    @classmethod
    def load_or_default(cls, path: Path) -> BridgeConfig:
        return cls.load(path) if path.exists() else cls()

    def copy(self) -> BridgeConfig:
        return BridgeConfig(**asdict(self))

    def validate(self) -> None:
        if not isinstance(self.name, str) or not _NAME_RE.fullmatch(self.name):
            raise ConfigError("Name: 1–23 characters, letters, digits and '-' only")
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
            raise ConfigError("Invalid TCP port (1–65535, not 80)")
        if self.tcp_port == 80:
            raise ConfigError("Invalid TCP port (1–65535, not 80)")
        if not isinstance(self.nodes, list) or len(self.nodes) > MAX_NODES:
            raise ConfigError(f"At most {MAX_NODES} node IP addresses are allowed")
        normalized: list[str] = []
        for value in self.nodes:
            address = self._ipv4(value, "node IP")
            if address == "0.0.0.0":
                raise ConfigError("Node IP cannot be 0.0.0.0")
            if address not in normalized:
                normalized.append(address)
        self.nodes = normalized
        if not isinstance(self.shared_key, str) or "\0" in self.shared_key:
            raise ConfigError("Shared key must be text without NUL characters")
        if not 1 <= len(self.shared_key.encode("utf-8")) <= MAX_KEY_BYTES:
            raise ConfigError(f"Key: 1–{MAX_KEY_BYTES} characters")
        if not isinstance(self.local_ip, str):
            raise ConfigError("Local IP must be a string")
        if self.local_ip.strip():
            self.local_ip = self._ipv4(self.local_ip, "local IP")
        else:
            self.local_ip = ""

    @staticmethod
    def _ipv4(value: object, label: str) -> str:
        if not isinstance(value, str):
            raise ConfigError(f"Invalid address: {label}")
        try:
            return str(ipaddress.IPv4Address(value.strip()))
        except ipaddress.AddressValueError as exc:
            raise ConfigError(f"Invalid address: {label} {value}") from exc

    def save(self, path: Path) -> None:
        """Atomic write; the file holds the shared key, so it is private (0600) on POSIX."""
        self.validate()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(asdict(self), indent=2) + "\n"
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                             prefix=f".{path.name}.", delete=False) as file:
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
        return cls(name="site-a", udp_ports=[4992], tcp_port=DEFAULT_TCP_PORT,
                   nodes=["192.168.10.50", "192.168.20.50"], shared_key="replace-this-key")


# ============================================================================ bridge node (= src/bridge.cpp)

HANDSHAKE_TIMEOUT = 3.0
CONNECT_TIMEOUT = 3.0
PING_INTERVAL = 1.0
DEAD_TIMEOUT = 4.0
BACKOFF_MIN = 0.25
BACKOFF_MAX = 4.0
DEDUP_WINDOW = 0.050
DEDUP_SLOTS = 32
TX_CAPACITY = 4096
MAX_PORT_STATS = 24
UDP_BATCH = 32
TCP_BATCH = 8
_CONNECTING_ERRORS = {errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY, errno.EINTR}
if hasattr(errno, "EAGAIN"):
    _CONNECTING_ERRORS.add(errno.EAGAIN)
if hasattr(errno, "EISCONN"):
    _CONNECTING_ERRORS.add(errno.EISCONN)
if sys.platform == "win32":
    _CONNECTING_ERRORS.update({10035, 10036, 10037})


@dataclass
class PortStats:
    listen: bool
    received: int = 0
    sent: int = 0
    errors: int = 0


@dataclass
class Peer:
    ip: str
    local_ip: str = ""
    initiator: bool = False
    state: str = "down"
    error: str = ""
    sock: socket.socket | None = None
    state_since: float = 0.0
    last_rx: float = 0.0
    last_tx: float = 0.0
    next_try: float = 0.0
    backoff: float = BACKOFF_MIN
    handshake_rx: bytearray = field(default_factory=bytearray)
    decoder: FrameDecoder = field(default_factory=FrameDecoder)
    tx_buffer: bytearray = field(default_factory=bytearray)
    rx_frames: int = 0
    tx_frames: int = 0
    drops: int = 0
    connects: int = 0


class BridgeNode:
    """One IPv4 bridge node, wire compatible with the WT32 firmware. Runs in its own thread."""

    def __init__(self, config: BridgeConfig):
        config.validate()
        self.config = config
        self._stop = threading.Event()
        self._ready = threading.Event()  # set once sockets are open or start-up failed
        self._thread: threading.Thread | None = None
        self._selector: selectors.BaseSelector | None = None
        self._listener: socket.socket | None = None
        self._send_socket: socket.socket | None = None
        self._udp_sockets: dict[int, socket.socket] = {}
        self._peers: dict[str, Peer] = {}
        self._ports: dict[int, PortStats] = {}
        self._local_ips: set[str] = set()
        self._rejected = 0
        self._own_drops = 0
        self._duplicate_drops = 0
        self._dedup: collections.deque[tuple[int, float]] = collections.deque(maxlen=DEDUP_SLOTS)
        self._lock = threading.RLock()
        self._started_at = 0.0
        self._running = False
        self._fatal_error = ""

    # ---------------------------------------------------------------- lifecycle

    def start(self, wait: float = 2.0) -> None:
        """Starts the bridge thread and waits until its sockets are open (or start-up failed)."""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._ready.clear()
        self._fatal_error = ""
        self._thread = threading.Thread(target=self.run, name="bumblebxx-bridge", daemon=True)
        self._thread.start()
        self._ready.wait(wait)

    def request_stop(self) -> None:
        self._stop.set()

    def stop(self, timeout: float = 3.0) -> None:
        self.request_stop()
        if self._thread:
            self._thread.join(timeout)
            if self._thread.is_alive():
                raise RuntimeError("Bridge thread did not stop in time")

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def run(self) -> None:
        try:
            self._run()
        except Exception as exc:
            self._fatal_error = str(exc)
            LOG.exception("Bridge stopped because of an unexpected error")
        finally:
            self._close_all()
            with self._lock:
                self._running = False
            self._ready.set()

    def status(self) -> dict[str, Any]:
        """Same field names as the firmware's /status.json, plus running/fatal_error."""
        with self._lock:
            peers = [{"ip": p.ip, "local_ip": p.local_ip, "state": p.state, "dir": "out" if p.initiator else "in",
                      "err": p.error, "rx": p.rx_frames, "tx": p.tx_frames, "drops": p.drops,
                      "connects": p.connects, "queued": len(p.tx_buffer)} for p in self._peers.values()]
            ports = [{"port": port, "listen": s.listen, "in": s.received, "out": s.sent, "err": s.errors}
                     for port, s in sorted(self._ports.items())]
            own_ip = self.config.local_ip or next((p["local_ip"] for p in peers if p["local_ip"]), "") \
                or next(iter(sorted(self._local_ips)), "")
            return {
                "name": self.config.name,
                "ip": own_ip or "–",
                "tcpPort": self.config.tcp_port,
                "uptime": max(0, int(time.monotonic() - self._started_at)) if self._running else 0,
                "running": self._running,
                "fatal_error": self._fatal_error,
                "peers": peers,
                "ports": ports,
                "rejected": self._rejected,
                "ownDrops": self._own_drops,
                "dupDrops": self._duplicate_drops,
            }

    # ---------------------------------------------------------------- event loop

    def _run(self) -> None:
        self._selector = selectors.DefaultSelector()
        self._started_at = time.monotonic()
        self._local_ips = self._discover_local_ips()
        self._create_listener()
        self._create_udp_sockets()
        self._create_peers()
        with self._lock:
            self._running = True
        self._ready.set()
        LOG.info("Bridge %s started; local IPs=%s, TCP=%d", self.config.name, sorted(self._local_ips),
                 self.config.tcp_port)
        last_housekeeping = time.monotonic()
        while not self._stop.is_set():
            selector = self._selector
            if selector is None:
                break
            for key, mask in selector.select(timeout=0.02):
                kind, value = key.data
                if kind == "listener":
                    self._accept_all()
                elif kind == "udp":
                    self._receive_udp(value, key.fileobj)
                elif kind == "peer":
                    peer: Peer = value
                    sock = key.fileobj
                    if peer.sock is not sock:
                        continue
                    if mask & selectors.EVENT_WRITE:
                        if peer.state == "connecting":
                            self._connect_complete(peer)
                        elif peer.tx_buffer:
                            self._flush(peer)
                    if peer.sock is sock and peer.state != "connecting" and mask & selectors.EVENT_READ:
                        self._receive_tcp(peer)
            now = time.monotonic()
            if now - last_housekeeping >= 0.05:
                self._housekeeping(now)
                last_housekeeping = now
        LOG.info("Bridge %s stopped", self.config.name)

    def _create_listener(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener = listener
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            listener.setblocking(False)
            listener.bind((self.config.local_ip, self.config.tcp_port))
            listener.listen(64)
            assert self._selector is not None
            self._selector.register(listener, selectors.EVENT_READ, ("listener", None))
        except Exception:
            listener.close()
            self._listener = None
            raise

    def _create_udp_sockets(self) -> None:
        assert self._selector is not None
        for port in self.config.udp_ports:
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._udp_sockets[port] = udp
            try:
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                udp.setblocking(False)
                udp.bind(("", port))
                self._selector.register(udp, selectors.EVENT_READ, ("udp", port))
                self._ports[port] = PortStats(listen=True)
            except Exception:
                udp.close()
                self._udp_sockets.pop(port, None)
                raise
        self._send_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._send_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self._send_socket.setblocking(False)
        except Exception:
            self._send_socket.close()
            self._send_socket = None
            raise

    def _create_peers(self) -> None:
        local_addresses = set(self._local_ips)
        for address in self.config.nodes:
            local_ip = self._route_local_ip(address)
            if local_ip:
                local_addresses.add(local_ip)
            if address in local_addresses or local_ip == address:
                continue
            initiator = int(ipaddress.IPv4Address(local_ip)) < int(ipaddress.IPv4Address(address)) if local_ip else True
            self._peers[address] = Peer(ip=address, local_ip=local_ip, initiator=initiator)
        self._local_ips = local_addresses

    def _discover_local_ips(self) -> set[str]:
        addresses: set[str] = set()
        if self.config.local_ip:
            addresses.add(self.config.local_ip)
        try:
            for result in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_DGRAM):
                addresses.add(result[4][0])
        except OSError:
            LOG.debug("Could not enumerate host IPv4 addresses", exc_info=True)
        return addresses

    def _route_local_ip(self, peer_ip: str) -> str:
        if self.config.local_ip:
            return self.config.local_ip
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect((peer_ip, self.config.tcp_port))
            return probe.getsockname()[0]
        except OSError:
            LOG.warning("Could not determine local route to peer %s", peer_ip)
            return ""
        finally:
            probe.close()

    def _accept_all(self) -> None:
        assert self._listener is not None
        while True:
            try:
                sock, address = self._listener.accept()
            except BlockingIOError:
                return
            except OSError:
                LOG.warning("TCP accept failed", exc_info=True)
                return
            peer = self._peers.get(address[0])
            if peer is None:
                self._rejected += 1
                sock.close()
                continue
            if peer.sock is not None:
                self._close_peer(peer, "io", reconnect=False)
            self._prepare_tcp_socket(sock)
            peer.sock = sock
            self._connected(peer)

    @staticmethod
    def _prepare_tcp_socket(sock: socket.socket) -> None:
        sock.setblocking(False)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)

    def _connect(self, peer: Peer, now: float) -> None:
        local_ip = self._route_local_ip(peer.ip)
        if not local_ip:
            peer.error = "unreach"
            peer.next_try = now + peer.backoff
            peer.backoff = min(peer.backoff * 2, BACKOFF_MAX)
            return
        peer.local_ip = local_ip
        with self._lock:
            self._local_ips.add(local_ip)
        if peer.ip == local_ip:
            return
        peer.initiator = int(ipaddress.IPv4Address(local_ip)) < int(ipaddress.IPv4Address(peer.ip))
        if not peer.initiator:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._prepare_tcp_socket(sock)
        try:
            sock.bind((local_ip, 0))
            result = sock.connect_ex((peer.ip, self.config.tcp_port))
        except OSError as exc:
            sock.close()
            self._close_peer(peer, self._error_for_oserror(exc), now=now)
            return
        peer.sock = sock
        peer.state_since = now
        if result == 0:
            self._connected(peer)
        elif result in _CONNECTING_ERRORS:
            peer.state = "connecting"
            peer.error = ""
            self._register_peer(peer, selectors.EVENT_READ | selectors.EVENT_WRITE)
        else:
            self._close_peer(peer, self._error_for_code(result), now=now)

    def _connect_complete(self, peer: Peer) -> None:
        assert peer.sock is not None
        error = peer.sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if error:
            self._close_peer(peer, self._error_for_code(error))
        else:
            self._connected(peer)

    def _connected(self, peer: Peer) -> None:
        now = time.monotonic()
        peer.state = "hello"
        peer.error = ""
        peer.state_since = peer.last_rx = now
        peer.handshake_rx.clear()
        peer.decoder.clear()
        peer.tx_buffer.clear()
        peer.last_tx = 0.0
        self._send_bytes(peer, encode_handshake(self.config.shared_key))
        if peer.sock is not None:
            self._register_peer(peer, selectors.EVENT_READ | (selectors.EVENT_WRITE if peer.tx_buffer else 0))

    def _register_peer(self, peer: Peer, events: int) -> None:
        if peer.sock is None or self._selector is None:
            return
        try:
            self._selector.modify(peer.sock, events, ("peer", peer))
        except KeyError:
            self._selector.register(peer.sock, events, ("peer", peer))
        except (OSError, ValueError):
            self._close_peer(peer, "io")

    def _receive_tcp(self, peer: Peer) -> None:
        assert peer.sock is not None
        for _ in range(TCP_BATCH):
            try:
                data = peer.sock.recv(MAX_FRAME_SIZE * 8)
            except BlockingIOError:
                return
            except OSError:
                self._close_peer(peer, "io")
                return
            if not data:
                self._close_peer(peer, "io")
                return
            now = time.monotonic()
            peer.last_rx = now
            if peer.state == "hello":
                peer.handshake_rx.extend(data)
                if len(peer.handshake_rx) < HANDSHAKE_SIZE:
                    continue
                if bytes(peer.handshake_rx[:HANDSHAKE_SIZE]) != encode_handshake(self.config.shared_key):
                    self._rejected += 1
                    self._close_peer(peer, "key", now=now)
                    peer.next_try = now + BACKOFF_MAX
                    return
                remainder = bytes(peer.handshake_rx[HANDSHAKE_SIZE:])
                peer.handshake_rx.clear()
                peer.state = "up"
                peer.error = ""
                peer.backoff = BACKOFF_MIN
                peer.connects += 1
                LOG.info("Peer %s connected", peer.ip)
                if remainder:
                    self._process_frames(peer, remainder, now)
                continue
            if peer.state == "up":
                self._process_frames(peer, data, now)

    def _process_frames(self, peer: Peer, data: bytes, now: float) -> None:
        try:
            frames = peer.decoder.feed(data)
        except ProtocolError:
            self._close_peer(peer, "proto", now=now)
            return
        for frame in frames:
            self._receive_frame(peer, frame, now)

    def _receive_frame(self, peer: Peer, frame: Frame, now: float) -> None:
        if frame.port == 0:  # ping
            return
        peer.rx_frames += 1
        self._remember_packet(frame.port, frame.payload, now)
        stats = self._port_stats(frame.port, listen=False)
        udp = self._udp_sockets.get(frame.port, self._send_socket)
        if udp is None:
            stats.errors += 1
            return
        try:
            udp.sendto(frame.payload, ("255.255.255.255", frame.port))
        except OSError:
            stats.errors += 1
            LOG.warning("Broadcast on UDP port %d failed", frame.port, exc_info=True)
        else:
            stats.sent += 1

    def _receive_udp(self, port: int, sock: socket.socket) -> None:
        stats = self._ports[port]
        for _ in range(UDP_BATCH):
            try:
                payload, source = sock.recvfrom(MAX_PAYLOAD + 1)
            except BlockingIOError:
                return
            except OSError as exc:
                stats.errors += 1
                if getattr(exc, "winerror", None) == 10040:  # WSAEMSGSIZE: datagram larger than buffer
                    continue
                LOG.warning("UDP receive on port %d failed", port, exc_info=True)
                return
            if len(payload) > MAX_PAYLOAD:
                stats.errors += 1
                continue
            if source[0] in self._local_ips:
                self._own_drops += 1
                continue
            now = time.monotonic()
            if self._is_duplicate(port, payload, now):
                self._duplicate_drops += 1
                continue
            stats.received += 1
            frame = encode_frame(port, payload)
            for peer in self._peers.values():  # split horizon: peer frames are never re-sent to peers
                if peer.state == "up" and self._send_bytes(peer, frame):
                    peer.tx_frames += 1

    def _send_bytes(self, peer: Peer, data: bytes) -> bool:
        if peer.sock is None:
            return False
        now = time.monotonic()
        remaining = data
        if not peer.tx_buffer:
            try:
                sent = peer.sock.send(data)
            except BlockingIOError:
                sent = 0
            except OSError:
                self._close_peer(peer, "io", now=now)
                return False
            peer.last_tx = now
            remaining = data[sent:]
            if not remaining:
                return True
        if len(peer.tx_buffer) + len(remaining) > TX_CAPACITY:
            peer.drops += 1
            return False
        peer.tx_buffer.extend(remaining)
        self._register_peer(peer, selectors.EVENT_READ | selectors.EVENT_WRITE)
        return peer.sock is not None

    def _flush(self, peer: Peer) -> None:
        if peer.sock is None or not peer.tx_buffer:
            return
        try:
            sent = peer.sock.send(peer.tx_buffer)
        except BlockingIOError:
            return
        except OSError:
            self._close_peer(peer, "io")
            return
        if sent == 0:
            return
        del peer.tx_buffer[:sent]
        peer.last_tx = time.monotonic()
        self._register_peer(peer, selectors.EVENT_READ | (selectors.EVENT_WRITE if peer.tx_buffer else 0))

    def _housekeeping(self, now: float) -> None:
        for peer in self._peers.values():
            if peer.state == "down":
                if peer.initiator and now >= peer.next_try:
                    self._connect(peer, now)
            elif peer.state == "connecting":
                if now - peer.state_since > CONNECT_TIMEOUT:
                    self._close_peer(peer, "timeout", now=now)
            elif peer.state == "hello":
                if now - peer.state_since > HANDSHAKE_TIMEOUT:
                    self._close_peer(peer, "hello", now=now)
            elif peer.state == "up":
                if now - peer.last_rx > DEAD_TIMEOUT:
                    self._close_peer(peer, "dead", now=now)
                elif now - peer.last_tx >= PING_INTERVAL:
                    self._send_bytes(peer, encode_frame(0, b""))

    def _close_peer(self, peer: Peer, error: str, now: float | None = None, reconnect: bool = True) -> None:
        sock = peer.sock
        if sock is not None:
            if self._selector is not None:
                try:
                    self._selector.unregister(sock)
                except (KeyError, OSError, ValueError):
                    pass
            try:
                sock.close()
            except OSError:
                LOG.debug("Error closing peer socket", exc_info=True)
            if peer.state == "up":
                LOG.info("Peer %s disconnected (%s)", peer.ip, error)
        peer.sock = None
        peer.state = "down"
        peer.error = error
        peer.handshake_rx.clear()
        peer.decoder.clear()
        peer.tx_buffer.clear()
        if reconnect:
            now = time.monotonic() if now is None else now
            peer.next_try = now + peer.backoff
            peer.backoff = min(peer.backoff * 2, BACKOFF_MAX)

    def _port_stats(self, port: int, listen: bool) -> PortStats:
        with self._lock:
            stats = self._ports.get(port)
            if stats is None:
                if len(self._ports) >= MAX_PORT_STATS:
                    return PortStats(listen=False)
                stats = PortStats(listen=listen)
                self._ports[port] = stats
            return stats

    @staticmethod
    def _packet_hash(port: int, payload: bytes) -> int:
        return fnv1a(port.to_bytes(2, "big") + payload)

    def _remember_packet(self, port: int, payload: bytes, now: float) -> None:
        self._dedup.append((self._packet_hash(port, payload), now))

    def _is_duplicate(self, port: int, payload: bytes, now: float) -> bool:
        packet_hash = self._packet_hash(port, payload)
        return any(value == packet_hash and now - seen < DEDUP_WINDOW for value, seen in self._dedup)

    @staticmethod
    def _error_for_code(code: int) -> str:
        if code in (errno.ECONNREFUSED, getattr(errno, "ECONNRESET", -1), 10054, 10061):
            return "refused"
        if code in (errno.EHOSTUNREACH, errno.ENETUNREACH, 10051, 10065):
            return "unreach"
        if code in (errno.ETIMEDOUT, 10060):
            return "timeout"
        return "io"

    @classmethod
    def _error_for_oserror(cls, error: OSError) -> str:
        return cls._error_for_code(error.errno or getattr(error, "winerror", 0) or 0)

    def _close_all(self) -> None:
        for peer in self._peers.values():
            self._close_peer(peer, peer.error or "closed", reconnect=False)
        for sock in [*self._udp_sockets.values(), self._listener, self._send_socket]:
            if sock is None:
                continue
            if self._selector:
                try:
                    self._selector.unregister(sock)
                except (KeyError, OSError, ValueError):
                    pass
            try:
                sock.close()
            except OSError:
                pass
        self._udp_sockets.clear()
        self._listener = None
        self._send_socket = None
        if self._selector:
            self._selector.close()
            self._selector = None


class BridgeController:
    """Owns the configuration file and the running node; shared by the console menu and the desktop app."""

    def __init__(self, config_path: Path, config: BridgeConfig | None = None):
        self.config_path = config_path
        self.config = config if config is not None else BridgeConfig.load_or_default(config_path)
        self.node: BridgeNode | None = None

    @property
    def running(self) -> bool:
        return bool(self.node and self.node.running)

    def start(self) -> None:
        if self.running:
            return
        self.node = BridgeNode(self.config)
        self.node.start()

    def stop(self) -> None:
        if self.node:
            self.node.stop()

    def restart(self) -> None:
        self.stop()
        self.start()

    def apply(self, config: BridgeConfig) -> None:
        """Validate, persist and restart the bridge with the new settings (like 'Save & restart')."""
        config.validate()
        config.save(self.config_path)
        self.config = config
        self.restart()

    def status(self) -> dict[str, Any]:
        if self.node:
            return self.node.status()
        return {"name": self.config.name, "ip": self.config.local_ip or "–", "tcpPort": self.config.tcp_port,
                "uptime": 0, "running": False, "fatal_error": "", "peers": [], "rejected": 0, "ownDrops": 0,
                "dupDrops": 0, "ports": [{"port": p, "listen": True, "in": 0, "out": 0, "err": 0}
                                         for p in self.config.udp_ports]}


# ============================================================================ status presentation (= web UI JS)

STATE_LABEL = {"up": "connected", "connecting": "connecting", "hello": "handshake", "down": "down"}
STATE_LEVEL = {"up": "ok", "connecting": "warn", "hello": "warn", "down": "bad"}
HARD_ERRORS = ("refused", "hello", "key")


def peer_hint(peer: dict[str, Any], tcp_port: int) -> tuple[str, str, bool] | None:
    """(short label, explanation, hard error) for a peer that is not up; mirrors why() in src/web.cpp."""
    if peer["state"] == "up":
        return None
    hints = {
        "refused": ("TCP port?", f"Port {tcp_port} refused. Is bumblebxx broadcast running there with TCP port {tcp_port}?"),
        "hello": ("TCP port?", f"No bumblebxx broadcast answering on port {tcp_port}. Check the TCP port."),
        "key": ("key", "Shared key does not match."),
        "unreach": ("offline", "Unreachable (check WireGuard/routing)."),
        "timeout": ("offline", "No response (node off or unreachable)."),
        "dead": ("lost", "Connection lost, reconnecting."),
        "io": ("closed", "Connection closed, reconnecting."),
        "proto": ("error", "Invalid data received."),
    }
    hint = hints.get(peer["err"])
    if hint is None and peer["dir"] == "in":
        hint = ("waiting", "Waiting for this node to connect (it initiates). "
                           f"If this persists, check its TCP port (here {tcp_port}).")
    return (hint[0], hint[1], peer["err"] in HARD_ERRORS) if hint else None


def mesh_summary(status: dict[str, Any]) -> tuple[int, int, str, str]:
    """(connected, total, label, level) for the mesh pill."""
    total = len(status["peers"])
    up = sum(1 for p in status["peers"] if p["state"] == "up")
    if total and up == total:
        return up, total, "connected", "ok"
    return up, total, ("partial" if up else "disconnected"), ("warn" if up else "bad")


def tcp_port_warning(status: dict[str, Any]) -> bool:
    return any(p["state"] != "up" and p["err"] in ("refused", "hello") for p in status["peers"])


def format_uptime(seconds: int) -> str:
    days, hours, minutes = seconds // 86400, seconds % 86400 // 3600, seconds % 3600 // 60
    return (f"{days}d " if days else "") + f"{hours}h {minutes}m"


def misc_line(status: dict[str, Any]) -> str:
    return f"own dropped {status['ownDrops']} · echoes {status['dupDrops']} · rejected {status['rejected']}"


# ============================================================================ console UI

_COLORS = {"ok": "\033[92m", "warn": "\033[33m", "bad": "\033[91m", "dim": "\033[90m", "bold": "\033[1m",
           "off": "\033[0m"}


class Console:
    """Plain line-based terminal I/O with optional ANSI colours (works over SSH, in tmux and in cmd.exe)."""

    def __init__(self) -> None:
        if os.name == "nt":
            os.system("")  # enables VT100 escape sequences in the Windows console
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        self.color = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None

    def c(self, text: str, style: str) -> str:
        return f"{_COLORS[style]}{text}{_COLORS['off']}" if self.color else text

    def clear(self) -> None:
        if sys.stdout.isatty():
            print("\033[H\033[2J", end="")

    def ask(self, prompt: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        try:
            answer = input(f"{prompt}{suffix}: ").strip()
        except EOFError:
            raise KeyboardInterrupt from None
        return answer or default

    def pause(self) -> None:
        self.ask(self.c("Press Enter", "dim"))

    @staticmethod
    def enter_pressed(timeout: float) -> bool:
        """Waits up to timeout seconds; True if Enter was pressed."""
        if os.name == "nt":
            import msvcrt
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if msvcrt.kbhit() and msvcrt.getwch() in "\r\n":
                    return True
                time.sleep(0.05)
            return False
        import select
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        if ready:
            sys.stdin.readline()
            return True
        return False


class LogBuffer(logging.Handler):
    """Keeps the last log lines in memory for the console 'Log' view."""

    def __init__(self, size: int = 200):
        super().__init__()
        self.lines: collections.deque[str] = collections.deque(maxlen=size)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


class ConsoleApp:
    """Numbered menus: status, live status, settings, start/stop, restart, log."""

    LEVEL_STYLE = {"ok": "ok", "warn": "warn", "bad": "bad"}

    def __init__(self, controller: BridgeController, console: Console, log: LogBuffer):
        self.ctl = controller
        self.io = console
        self.log = log

    # ---------------------------------------------------------------- rendering

    def render_status(self) -> str:
        s = self.ctl.status()
        io = self.io
        up, total, label, level = mesh_summary(s)
        out = [io.c(f"{APP_NAME} {__version__}", "bold") + io.c(f"  ·  config {self.ctl.config_path}", "dim"), ""]
        bridge = io.c("running", "ok") if s["running"] else io.c("stopped", "bad")
        if s["fatal_error"]:
            bridge += io.c(f"  ({s['fatal_error']})", "bad")
        out.append(f"Bridge   {bridge}")
        mesh = f"{up} / {total} peers  " + io.c(label, level)
        if tcp_port_warning(s):
            mesh += "  " + io.c("check TCP port", "bad")
        out.append(f"Mesh     {mesh}")
        out.append(io.c(f"         {s['name']} · {s['ip']} · TCP {s['tcpPort']} · Uptime {format_uptime(s['uptime'])}",
                        "dim"))
        listened = [str(p["port"]) for p in s["ports"] if p["listen"]]
        out.append("UDP      " + (", ".join(listened) if listened else io.c("no listened ports", "warn")))
        out.append("")
        if not s["peers"]:
            out.append(io.c("No nodes configured", "dim"))
        for peer in s["peers"]:
            hint = peer_hint(peer, s["tcpPort"])
            line = f"  {peer['ip']:<16} " + io.c(f"{STATE_LABEL[peer['state']]:<11}", STATE_LEVEL[peer["state"]])
            if hint:
                line += io.c(f" {hint[0]}", "bad" if hint[2] else "warn")
            out.append(line)
            if hint:
                out.append("    " + io.c(hint[1], "bad" if hint[2] else "dim"))
            out.append(io.c(f"    {'outgoing' if peer['dir'] == 'out' else 'incoming'} · RX {peer['rx']} · "
                            f"TX {peer['tx']} · Drops {peer['drops']} · Connections {peer['connects']}", "dim"))
        out.append("")
        out.append(f"  {'Port':>6}  {'listened':<9} {'received locally':>17} {'sent locally':>13} {'errors':>7}")
        for p in s["ports"]:
            out.append(f"  {p['port']:>6}  {'yes' if p['listen'] else '–':<9} {p['in']:>17} {p['out']:>13} {p['err']:>7}")
        out.append(io.c("  " + misc_line(s), "dim"))
        return "\n".join(out)

    # ---------------------------------------------------------------- menus

    def run(self) -> int:
        if self.ctl.config_path.exists():
            self._try(self.ctl.start)
        while True:
            self.io.clear()
            print(self.render_status())
            print()
            toggle = "Stop bridge" if self.ctl.running else "Start bridge"
            print(f" 1  Live status (refresh 2 s)\n 2  Settings\n 3  {toggle}\n 4  Restart bridge\n 5  Log\n 0  Exit")
            choice = self.io.ask("Select")
            if choice == "1":
                self.live()
            elif choice == "2":
                self.settings()
            elif choice == "3":
                self._try(self.ctl.stop if self.ctl.running else self.ctl.start)
            elif choice == "4":
                self._try(self.ctl.restart)
            elif choice == "5":
                self.show_log()
            elif choice in ("0", "q", "exit"):
                self._try(self.ctl.stop)
                return 0

    def live(self) -> None:
        while True:
            self.io.clear()
            print(self.render_status())
            print(self.io.c("\nlive · press Enter to return", "dim"))
            if self.io.enter_pressed(2.0):
                return

    def show_log(self) -> None:
        self.io.clear()
        print("\n".join(self.log.lines) or self.io.c("(no log entries)", "dim"))
        self.io.pause()

    def settings(self) -> None:
        draft = self.ctl.config.copy()
        new_key = ""
        error = ""
        while True:
            self.io.clear()
            print(self.io.c("Settings", "bold") + self.io.c("  (changes apply after 's')", "dim") + "\n")
            print(f" 1  Name / hostname        {draft.name}")
            print(f" 2  UDP ports (listen)     {ports_text(draft.udp_ports) or '–'}")
            print(f" 3  Mesh TCP port          {draft.tcp_port}")
            print(f" 4  All nodes              {', '.join(draft.nodes) or '–'}")
            print(f" 5  Shared key             {'(changed)' if new_key else '••••••'}")
            print(f" 6  Local IPv4 override    {draft.local_ip or '(automatic)'}")
            print(" s  Save & restart\n 0  Back (discard)")
            if error:
                print("\n" + self.io.c(f"Error: {error}", "bad"))
            error = ""
            choice = self.io.ask("Select").lower()
            try:
                if choice == "1":
                    draft.name = self.io.ask("Name / hostname (a-z, 0-9, -)", draft.name)
                elif choice == "2":
                    draft.udp_ports = parse_ports(self.io.ask(
                        f"UDP ports, comma-separated, max. {MAX_UDP_PORTS}, '-' = none", ports_text(draft.udp_ports))
                        .replace("-", ""))
                elif choice == "3":
                    value = self.io.ask(f"Mesh TCP port (default {DEFAULT_TCP_PORT}, same on all nodes)",
                                        str(draft.tcp_port))
                    if not value.isdigit():
                        raise ConfigError("Invalid TCP port (1–65535, not 80)")
                    draft.tcp_port = int(value)
                elif choice == "4":
                    draft.nodes = parse_nodes(self.io.ask(
                        f"All node IPs, comma-separated, own IP may be included, max. {MAX_NODES}",
                        ", ".join(draft.nodes)))
                elif choice == "5":
                    new_key = self.io.ask("Shared key (empty = unchanged, same on all nodes)")
                elif choice == "6":
                    value = self.io.ask("Local IPv4 override ('-' = automatic)", draft.local_ip or "-")
                    draft.local_ip = "" if value == "-" else value
                elif choice == "s":
                    if new_key:
                        draft.shared_key = new_key
                    self.ctl.apply(draft.copy())
                    return
                elif choice == "0":
                    return
                draft.copy().validate()
            except (ConfigError, OSError, RuntimeError) as exc:
                error = str(exc)

    def _try(self, action: Callable[[], None]) -> None:
        try:
            action()
        except (ConfigError, OSError, RuntimeError) as exc:
            print(self.io.c(f"Error: {exc}", "bad"))
            self.io.pause()


# ============================================================================ entry point

SYSTEMD_UNIT = """[Unit]
Description=bumblebxx broadcast bridge node
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 {script} --service --config /etc/bumblebxx/config.json
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
"""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bumblebxx_server.py", description=f"{APP_NAME} – UDP broadcast bridge node")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", type=Path, default=default_config_path(), help="JSON configuration file")
    parser.add_argument("--service", action="store_true", help="run headless in the foreground (systemd)")
    parser.add_argument("--check-config", action="store_true", help="validate the configuration and exit")
    parser.add_argument("--write-example-config", action="store_true", help="write an example configuration and exit")
    parser.add_argument("--systemd-unit", action="store_true", help="print a systemd unit for this script and exit")
    return parser


def run_service(config_path: Path) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
    node = BridgeNode(BridgeConfig.load(config_path))

    def stop(_signum: int, _frame: object) -> None:
        node.request_stop()

    signal.signal(signal.SIGINT, stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, stop)
    node.run()
    return 1 if node.status()["fatal_error"] else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.systemd_unit:
            print(SYSTEMD_UNIT.format(script=Path(__file__).resolve()), end="")
            return 0
        if args.write_example_config:
            if args.config.exists():
                raise ConfigError(f"Configuration already exists: {args.config}")
            BridgeConfig.example().save(args.config)
            print(f"Example configuration written to {args.config}")
            return 0
        if args.check_config:
            BridgeConfig.load(args.config)
            print(f"Configuration is valid: {args.config}")
            return 0
        if args.service:
            return run_service(args.config)
        log = LogBuffer()
        logging.basicConfig(level=logging.INFO, handlers=[log], force=True)
        return ConsoleApp(BridgeController(args.config), Console(), log).run()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print()
        return 0


if __name__ == "__main__":
    sys.exit(main())
