#!/usr/bin/env python3
"""Host tests for the bridge core (src/bridge.cpp).

The real bridge code runs as a host binary (test/host/test_main.cpp) against POSIX
sockets. Python plays the other mesh nodes over 127.0.0.x loopback addresses.
Linux only: macOS routes only 127.0.0.1 on loopback by default.

Run via test/run.sh, or directly:  python3 test/test_bridge.py <path-to-binary>
"""
import json
import os
import select
import socket
import struct
import subprocess
import sys
import time
import unittest

BIN = None
KEY = b"secret"


def fnv1a(data: bytes) -> int:
    h = 2166136261
    for b in data:
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return h


HELLO = b"BRG1" + struct.pack(">I", fnv1a(KEY))


def free_port(kind=socket.SOCK_STREAM) -> int:
    s = socket.socket(socket.AF_INET, kind)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def frame(port: int, payload: bytes) -> bytes:
    return struct.pack(">HH", len(payload), port) + payload


def parse_frames(data: bytes):
    frames, pings, off = [], 0, 0
    while off + 4 <= len(data):
        length, port = struct.unpack(">HH", data[off:off + 4])
        if off + 4 + length > len(data):
            break
        if length == 0 and port == 0:
            pings += 1
        else:
            frames.append((port, data[off + 4:off + 4 + length]))
        off += 4 + length
    return frames, pings


def read_for(sock: socket.socket, seconds: float) -> bytes:
    data, end = b"", time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([sock], [], [], 0.05)
        if r:
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    return data


class Bridge:
    """Starts the bridge binary; status() waits for it to finish and returns the JSON."""

    def __init__(self, nodes, my_ip="127.0.0.2", udp=(), key="secret", run_ms=3000, tcp=None):
        self.tcp = tcp or free_port()
        self.my_ip = my_ip
        env = dict(os.environ, MYIP=my_ip, TCP=str(self.tcp), UDP=",".join(map(str, udp)),
                   KEY=key, RUN_MS=str(run_ms))
        self.proc = subprocess.Popen([BIN, *nodes], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, env=env)
        self._out = None
        self.socks = []

    def connect(self, src_ip: str, send_hello=True, hello=HELLO) -> socket.socket:
        deadline = time.time() + 3
        while True:
            s = socket.socket()
            s.bind((src_ip, 0))
            try:
                s.connect((self.my_ip, self.tcp))
                break
            except ConnectionRefusedError:
                s.close()
                if time.time() > deadline:
                    raise
                time.sleep(0.05)
        self.socks.append(s)
        if send_hello:
            s.sendall(hello)
        return s

    def status(self) -> dict:
        if self._out is None:
            self._out = self.proc.communicate(timeout=30)[0]
        line = [l for l in self._out.splitlines() if l.startswith("STATUS ")]
        assert line, "no STATUS line:\n" + self._out
        return json.loads(line[-1][7:])

    def log(self) -> str:
        self.status()
        return self._out

    def kill(self):
        for s in self.socks:
            s.close()
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.communicate()


def recv_hello(sock: socket.socket) -> bytes:
    sock.settimeout(3)
    data = b""
    while len(data) < 8:
        chunk = sock.recv(8 - len(data))
        if not chunk:
            break
        data += chunk
    sock.settimeout(None)
    return data


def peer(st: dict, ip: str) -> dict:
    return next(p for p in st["peers"] if p["ip"] == ip)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.bridges, self.socks = [], []

    def tearDown(self):
        for b in self.bridges:
            b.kill()
        for s in self.socks:
            s.close()

    def sock(self, kind=socket.SOCK_STREAM) -> socket.socket:
        s = socket.socket(socket.AF_INET, kind)
        self.socks.append(s)
        return s

    def start(self, *a, **kw) -> Bridge:
        b = Bridge(*a, **kw)
        self.bridges.append(b)
        return b

    # -------------------------------------------------------------- forwarding

    def test_local_udp_forwarded_to_peer_in_order(self):
        udp = free_port(socket.SOCK_DGRAM)
        b = self.start(["127.0.0.1", "127.0.0.2"], udp=[udp])
        s = b.connect("127.0.0.1")
        self.assertEqual(recv_hello(s), HELLO)
        time.sleep(0.2)
        u = self.sock(socket.SOCK_DGRAM)
        u.bind(("127.0.0.1", 0))
        msgs = [b"FREQ=14074000;MODE=FT8;ANT=%d" % i for i in range(500)]
        for m in msgs:
            u.sendto(m, ("127.0.0.2", udp))
            time.sleep(0.0005)
        frames, _ = parse_frames(read_for(s, 1.5))
        self.assertEqual(frames, [(udp, m) for m in msgs])
        self.assertEqual(peer(b.status(), "127.0.0.1")["tx"], 500)

    def test_oversized_datagram_is_dropped_not_cut(self):
        # A datagram above 1472 bytes was read cut off and forwarded as if it were complete; the Python node
        # drops it (same wire protocol).
        udp = free_port(socket.SOCK_DGRAM)
        b = self.start(["127.0.0.1", "127.0.0.2"], udp=[udp])
        s = b.connect("127.0.0.1")
        self.assertEqual(recv_hello(s), HELLO)
        time.sleep(0.2)
        u = self.sock(socket.SOCK_DGRAM)
        u.bind(("127.0.0.1", 0))
        u.sendto(b"X" * 1473, ("127.0.0.2", udp))
        u.sendto(b"Y" * 1472, ("127.0.0.2", udp))
        u.sendto(b"after", ("127.0.0.2", udp))
        frames, _ = parse_frames(read_for(s, 1.0))
        self.assertEqual(frames, [(udp, b"Y" * 1472), (udp, b"after")])
        port = next(p for p in b.status()["ports"] if p["port"] == udp)
        self.assertEqual((port["in"], port["err"]), (2, 1))

    def test_initiator_connects_to_higher_ip(self):
        tcp = free_port()
        udp = free_port(socket.SOCK_DGRAM)
        ls = self.sock()
        ls.bind(("127.0.0.3", tcp))
        ls.listen()
        ls.settimeout(3)
        b = self.start(["127.0.0.2", "127.0.0.3"], udp=[udp], tcp=tcp)
        s, _ = ls.accept()
        self.socks.append(s)
        self.assertEqual(recv_hello(s), HELLO)
        s.sendall(HELLO)
        time.sleep(0.2)
        u = self.sock(socket.SOCK_DGRAM)
        for i in range(10):
            u.sendto(b"pkt%d" % i, ("127.0.0.2", udp))
        frames, _ = parse_frames(read_for(s, 0.8))
        self.assertEqual(len(frames), 10)
        st = b.status()
        self.assertEqual(peer(st, "127.0.0.3")["dir"], "out")

    def test_frames_split_into_single_bytes_are_reassembled(self):
        udp = free_port(socket.SOCK_DGRAM)
        b = self.start(["127.0.0.1", "127.0.0.2"], udp=[udp])
        s = b.connect("127.0.0.1")
        recv_hello(s)
        data = b"".join(frame(udp, b"msg%d" % i) for i in range(20))
        for byte in data:
            s.send(bytes([byte]))
        time.sleep(0.5)
        self.assertEqual(peer(b.status(), "127.0.0.1")["rx"], 20)

    def test_frame_broadcast_on_original_port_even_if_not_listened(self):
        foreign = free_port(socket.SOCK_DGRAM)
        rx = self.sock(socket.SOCK_DGRAM)
        rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        rx.bind(("", foreign))
        rx.settimeout(1.5)
        b = self.start(["127.0.0.1", "127.0.0.2"], udp=[free_port(socket.SOCK_DGRAM)])
        s = b.connect("127.0.0.1")
        recv_hello(s)
        s.sendall(frame(foreign, b"ANT=3;ROT"))
        try:
            data, _ = rx.recvfrom(100)
        except socket.timeout:
            data = None
        st = b.status()
        ps = next(p for p in st["ports"] if p["port"] == foreign)
        self.assertFalse(ps["listen"])
        if ps["err"] and not data:
            self.skipTest("no IPv4 broadcast route in this environment")
        self.assertEqual(data, b"ANT=3;ROT")
        self.assertEqual(ps["out"], 1)

    # -------------------------------------------------------------- loop protection

    def test_split_horizon_peer_frames_not_relayed(self):
        udp = free_port(socket.SOCK_DGRAM)
        b = self.start(["127.0.0.1", "127.0.0.3", "127.0.0.5"], my_ip="127.0.0.5", udp=[udp])
        s1 = b.connect("127.0.0.1")
        s3 = b.connect("127.0.0.3")
        recv_hello(s1)
        recv_hello(s3)
        time.sleep(0.2)
        s1.sendall(frame(udp, b"from-1"))
        frames3, _ = parse_frames(read_for(s3, 0.8))
        frames1, _ = parse_frames(read_for(s1, 0.1))
        self.assertEqual(frames3, [], "frame from peer 1 must not be relayed to peer 3")
        self.assertEqual(frames1, [], "frame must not echo back to its sender")

    # -------------------------------------------------------------- handshake / errors

    def test_wrong_key_is_rejected(self):
        b = self.start(["127.0.0.1", "127.0.0.2"])
        s = b.connect("127.0.0.1", hello=b"BRG1\0\0\0\0")
        self.assertEqual(recv_hello(s), HELLO)
        s.settimeout(2)
        self.assertEqual(s.recv(100), b"", "bridge must close the connection")
        st = b.status()
        self.assertEqual(peer(st, "127.0.0.1")["err"], "key")
        self.assertEqual(st["rejected"], 1)

    def test_unknown_ip_is_rejected(self):
        b = self.start(["127.0.0.1", "127.0.0.2"])
        s = b.connect("127.0.0.9", send_hello=False)
        s.settimeout(2)
        try:
            self.assertEqual(s.recv(100), b"")
        except ConnectionResetError:
            pass
        self.assertEqual(b.status()["rejected"], 1)

    def test_refused_tcp_port_is_reported(self):
        tcp = free_port()
        blocker = self.sock()
        blocker.bind(("127.0.0.3", tcp))   # bound but not listening -> connection refused
        b = self.start(["127.0.0.2", "127.0.0.3"], tcp=tcp, run_ms=2000)
        p = peer(b.status(), "127.0.0.3")
        self.assertEqual((p["state"], p["err"]), ("down", "refused"))

    def test_ping_sent_and_silent_peer_dropped(self):
        b = self.start(["127.0.0.1", "127.0.0.2"], run_ms=7000)
        s = b.connect("127.0.0.1")
        recv_hello(s)
        data = read_for(s, 6.0)   # we stay silent; bridge pings, then drops us after 4 s
        _, pings = parse_frames(data)
        self.assertGreaterEqual(pings, 3)
        st = b.status()
        self.assertEqual(peer(st, "127.0.0.1")["err"], "dead")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: test_bridge.py <bridge-test-binary> [unittest args]")
    BIN = os.path.abspath(sys.argv.pop(1))
    unittest.main(verbosity=2)
