"""Unit and interop tests for server/bumblebxx_server.py (run: python -m unittest discover -s test/python)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))

import bumblebxx_server as bx  # noqa: E402

HOST_TEST = os.environ.get("BUMBLEBXX_HOST_TEST_BIN")


class ProtocolTests(unittest.TestCase):
    def test_fnv1a_known_vectors(self):
        self.assertEqual(bx.fnv1a(b""), 0x811C9DC5)
        self.assertEqual(bx.fnv1a(b"foobar"), 0xBF9CF968)

    def test_handshake_matches_wire_format(self):
        self.assertEqual(bx.encode_handshake("secret"), b"BRG1" + bx.fnv1a(b"secret").to_bytes(4, "big"))

    def test_decoder_handles_fragmented_and_coalesced_frames(self):
        first = bx.encode_frame(4992, b"discovery")
        second = bx.encode_frame(5555, b"other")
        decoder = bx.FrameDecoder()
        self.assertEqual(decoder.feed(first[:2]), [])
        self.assertEqual(decoder.feed(first[2:] + second), [bx.Frame(4992, b"discovery"), bx.Frame(5555, b"other")])

    def test_decoder_rejects_payloads_larger_than_firmware_limit(self):
        with self.assertRaises(bx.ProtocolError):
            bx.FrameDecoder().feed((1473).to_bytes(2, "big") + (4992).to_bytes(2, "big"))

    def test_frame_rejects_oversized_local_payload(self):
        with self.assertRaises(bx.ProtocolError):
            bx.encode_frame(4992, b"x" * 1473)


class ConfigTests(unittest.TestCase):
    def test_round_trip_saves_private_configuration(self):
        config = bx.BridgeConfig.example()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            config.save(path)
            self.assertEqual(bx.BridgeConfig.load(path), config)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_rejects_invalid_values(self):
        for bad in (bx.BridgeConfig(udp_ports=[0]), bx.BridgeConfig(nodes=["not-an-ip"]),
                    bx.BridgeConfig(shared_key="x" * 33), bx.BridgeConfig(tcp_port=80), bx.BridgeConfig(name="a b")):
            with self.assertRaises(bx.ConfigError):
                bad.validate()

    def test_unknown_fields_are_rejected(self):
        with self.assertRaises(bx.ConfigError):
            bx.BridgeConfig.from_dict({"extra": True})

    def test_duplicate_node_addresses_are_normalized(self):
        config = bx.BridgeConfig(nodes=["192.168.10.50", " 192.168.10.50"])
        config.validate()
        self.assertEqual(config.nodes, ["192.168.10.50"])

    def test_ui_text_parsers(self):
        self.assertEqual(bx.parse_ports("4992, 5555 4992"), [4992, 5555])
        self.assertEqual(bx.parse_ports(""), [])
        with self.assertRaises(bx.ConfigError):
            bx.parse_ports("70000")
        self.assertEqual(bx.parse_nodes("10.0.0.1\n10.0.0.2, 10.0.0.3"), ["10.0.0.1", "10.0.0.2", "10.0.0.3"])


class StatusTests(unittest.TestCase):
    def test_hints_match_web_ui(self):
        peer = {"state": "down", "err": "key", "dir": "out"}
        self.assertEqual(bx.peer_hint(peer, 5555), ("key", "Shared key does not match.", True))
        self.assertEqual(bx.peer_hint({"state": "down", "err": "", "dir": "in"}, 5555)[0], "waiting")
        self.assertIsNone(bx.peer_hint({"state": "up", "err": "", "dir": "out"}, 5555))

    def test_mesh_summary(self):
        peers = [{"state": "up"}, {"state": "down"}]
        self.assertEqual(bx.mesh_summary({"peers": peers}), (1, 2, "partial", "warn"))
        self.assertEqual(bx.mesh_summary({"peers": []}), (0, 0, "disconnected", "bad"))
        self.assertEqual(bx.format_uptime(90061), "1d 1h 1m")

    def test_console_renders_stopped_controller(self):
        with tempfile.TemporaryDirectory() as directory:
            ctl = bx.BridgeController(Path(directory) / "config.json")
            text = bx.ConsoleApp(ctl, bx.Console(), bx.LogBuffer()).render_status()
            self.assertIn("stopped", text)
            self.assertIn("No nodes configured", text)


class NodeTests(unittest.TestCase):
    def test_oversized_udp_datagram_is_dropped_and_counted(self):
        class OversizedSocket:
            read = False

            def recvfrom(self, size):
                if self.read:
                    raise BlockingIOError
                self.read = True
                return b"x" * size, ("192.0.2.1", 12345)

        node = bx.BridgeNode(bx.BridgeConfig(udp_ports=[4992]))
        node._ports[4992] = bx.PortStats(listen=True)
        node._receive_udp(4992, OversizedSocket())
        self.assertEqual((node._ports[4992].errors, node._ports[4992].received), (1, 0))


def free_port(kind: int) -> int:
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipUnless(HOST_TEST and Path(HOST_TEST).is_file(), "C++ host bridge test binary is not available")
class FirmwareInteropTests(unittest.TestCase):
    def test_python_node_interoperates_with_firmware_bridge(self):
        tcp_port = free_port(socket.SOCK_STREAM)
        cpp_udp = free_port(socket.SOCK_DGRAM)
        py_udp = free_port(socket.SOCK_DGRAM)
        while py_udp == cpp_udp:
            py_udp = free_port(socket.SOCK_DGRAM)
        node = bx.BridgeNode(bx.BridgeConfig(name="python-node", udp_ports=[py_udp], tcp_port=tcp_port,
                                             nodes=["127.0.0.2", "127.0.0.3"], shared_key="secret",
                                             local_ip="127.0.0.3"))
        node.start()
        env = dict(os.environ, MYIP="127.0.0.2", TCP=str(tcp_port), UDP=str(cpp_udp), KEY="secret", RUN_MS="5000")
        process = subprocess.Popen([str(HOST_TEST), "127.0.0.2", "127.0.0.3"], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, env=env)
        try:
            deadline = time.monotonic() + 3
            while not [p for p in node.status()["peers"] if p["state"] == "up"]:
                if time.monotonic() > deadline or process.poll() is not None:
                    self.fail(f"Python node did not connect: {node.status()}")
                time.sleep(0.05)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                sender.bind(("127.0.0.9", 0))
                sender.sendto(b"from-cpp", ("127.0.0.2", cpp_udp))
                sender.sendto(b"from-python", ("127.0.0.3", py_udp))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                peer = node.status()["peers"][0]
                if peer["rx"] >= 1 and peer["tx"] >= 1:
                    break
                time.sleep(0.05)
            self.assertGreaterEqual(peer["rx"], 1, "Python did not receive a firmware UDP frame")
            self.assertGreaterEqual(peer["tx"], 1, "Python did not send a UDP frame to the firmware")
            output, _ = process.communicate(timeout=6)
            lines = [line[7:] for line in output.splitlines() if line.startswith("STATUS ")]
            self.assertTrue(lines, output)
            cpp_peer = next(p for p in json.loads(lines[-1])["peers"] if p["ip"] == "127.0.0.3")
            self.assertGreaterEqual(cpp_peer["rx"], 1, "Firmware did not receive the Python UDP frame")
            self.assertGreaterEqual(cpp_peer["tx"], 1, "Firmware did not send a UDP frame to Python")
        finally:
            node.stop()
            if process.poll() is None:
                process.kill()
                process.wait(timeout=2)


if __name__ == "__main__":
    unittest.main()
