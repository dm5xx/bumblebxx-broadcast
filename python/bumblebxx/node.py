from __future__ import annotations

import errno
import ipaddress
import logging
import selectors
import socket
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .config import BridgeConfig, MAX_NODES
from .protocol import (
    MAX_FRAME_SIZE,
    MAX_PAYLOAD,
    Frame,
    FrameDecoder,
    ProtocolError,
    encode_frame,
    encode_handshake,
    fnv1a,
)

LOG = logging.getLogger(__name__)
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
_CONNECTING_ERRORS = {
    errno.EINPROGRESS,
    errno.EWOULDBLOCK,
    errno.EALREADY,
    errno.EINTR,
}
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
    """Runs one IPv4 bridge node compatible with the WT32 TCP mesh protocol."""

    def __init__(self, config: BridgeConfig):
        config.validate()
        if len(config.nodes) > MAX_NODES:
            raise ValueError(f"At most {MAX_NODES} mesh nodes are supported")
        self.config = config
        self._stop = threading.Event()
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
        self._dedup: deque[tuple[int, float]] = deque(maxlen=DEDUP_SLOTS)
        self._lock = threading.RLock()
        self._started_at = 0.0
        self._running = False
        self._fatal_error = ""

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._fatal_error = ""
        self._thread = threading.Thread(target=self.run, name="bumblebxx-bridge", daemon=True)
        self._thread.start()

    def request_stop(self) -> None:
        self._stop.set()

    def stop(self, timeout: float = 3.0) -> None:
        self.request_stop()
        if self._thread:
            self._thread.join(timeout)
            if self._thread.is_alive():
                raise RuntimeError("Bridge thread did not stop in time")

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

    def status(self) -> dict[str, Any]:
        with self._lock:
            peers = [
                {
                    "ip": peer.ip,
                    "local_ip": peer.local_ip,
                    "state": peer.state,
                    "dir": "out" if peer.initiator else "in",
                    "err": peer.error,
                    "rx": peer.rx_frames,
                    "tx": peer.tx_frames,
                    "drops": peer.drops,
                    "connects": peer.connects,
                    "queued": len(peer.tx_buffer),
                }
                for peer in self._peers.values()
            ]
            ports = [
                {
                    "port": port,
                    "listen": stats.listen,
                    "in": stats.received,
                    "out": stats.sent,
                    "err": stats.errors,
                }
                for port, stats in sorted(self._ports.items())
            ]
            return {
                "name": self.config.name,
                "local_ips": sorted(self._local_ips),
                "tcp_port": self.config.tcp_port,
                "uptime": max(0, int(time.monotonic() - self._started_at)) if self._started_at else 0,
                "running": self._running,
                "fatal_error": self._fatal_error,
                "peers": peers,
                "ports": ports,
                "rejected": self._rejected,
                "own_drops": self._own_drops,
                "duplicate_drops": self._duplicate_drops,
            }

    def _run(self) -> None:
        self._selector = selectors.DefaultSelector()
        self._started_at = time.monotonic()
        self._local_ips = self._discover_local_ips()
        self._create_listener()
        self._create_udp_sockets()
        self._create_peers()
        with self._lock:
            self._running = True
        LOG.info("Bridge %s started; local IPs=%s, TCP=%d", self.config.name, sorted(self._local_ips), self.config.tcp_port)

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
            if local_ip:
                initiator = int(ipaddress.IPv4Address(local_ip)) < int(ipaddress.IPv4Address(address))
            else:
                initiator = True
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
                if len(peer.handshake_rx) < 8:
                    continue
                expected = encode_handshake(self.config.shared_key)
                if bytes(peer.handshake_rx[:8]) != expected:
                    self._rejected += 1
                    self._close_peer(peer, "key", now=now)
                    peer.next_try = now + BACKOFF_MAX
                    return
                remainder = bytes(peer.handshake_rx[8:])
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
        if frame.port == 0:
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
                if getattr(exc, "winerror", None) == 10040:
                    stats.errors += 1
                    continue
                stats.errors += 1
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
            for peer in self._peers.values():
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
        events = selectors.EVENT_READ | (selectors.EVENT_WRITE if peer.tx_buffer else 0)
        self._register_peer(peer, events)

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

    def _packet_hash(self, port: int, payload: bytes) -> int:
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
        code = error.errno or getattr(error, "winerror", 0) or 0
        return cls._error_for_code(code)

    def _close_all(self) -> None:
        for peer in self._peers.values():
            self._close_peer(peer, peer.error or "closed", reconnect=False)
        for sock in self._udp_sockets.values():
            try:
                if self._selector:
                    self._selector.unregister(sock)
                sock.close()
            except (KeyError, OSError, ValueError):
                pass
        self._udp_sockets.clear()
        for sock in (self._listener, self._send_socket):
            if sock is None:
                continue
            try:
                if self._selector:
                    try:
                        self._selector.unregister(sock)
                    except (KeyError, OSError, ValueError):
                        pass
                sock.close()
            except OSError:
                pass
        self._listener = None
        self._send_socket = None
        if self._selector:
            self._selector.close()
            self._selector = None
