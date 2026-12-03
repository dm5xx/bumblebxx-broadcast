from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from bumblebxx.config import BridgeConfig
from bumblebxx.node import BridgeNode

HOST_TEST = os.environ.get("BUMBLEBXX_HOST_TEST_BIN")


def free_port(kind: int) -> int:
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipUnless(HOST_TEST and Path(HOST_TEST).is_file(), "C++ host bridge test binary is not available")
class FirmwareInteropTests(unittest.TestCase):
    def test_python_node_interoperates_with_existing_cpp_bridge(self):
        tcp_port = free_port(socket.SOCK_STREAM)
        cpp_udp_port = free_port(socket.SOCK_DGRAM)
        python_udp_port = free_port(socket.SOCK_DGRAM)
        while python_udp_port == cpp_udp_port:
            python_udp_port = free_port(socket.SOCK_DGRAM)

        config = BridgeConfig(
            name="python-node",
            udp_ports=[python_udp_port],
            tcp_port=tcp_port,
            nodes=["127.0.0.2", "127.0.0.3"],
            shared_key="secret",
            local_ip="127.0.0.3",
        )
        node = BridgeNode(config)
        process: subprocess.Popen[str] | None = None
        node.start()
        try:
            environment = dict(
                os.environ,
                MYIP="127.0.0.2",
                TCP=str(tcp_port),
                UDP=str(cpp_udp_port),
                KEY="secret",
                RUN_MS="5000",
            )
            process = subprocess.Popen(
                [str(HOST_TEST), "127.0.0.2", "127.0.0.3"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env=environment,
            )
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                peers = node.status()["peers"]
                if peers and peers[0]["state"] == "up":
                    break
                if process.poll() is not None:
                    self.fail(f"C++ bridge exited early: {process.stdout.read() if process.stdout else ''}")
                time.sleep(0.05)
            else:
                self.fail(f"Python node did not connect: {node.status()}")

            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sender.bind(("127.0.0.9", 0))
                sender.sendto(b"from-cpp", ("127.0.0.2", cpp_udp_port))
                sender.sendto(b"from-python", ("127.0.0.3", python_udp_port))
            finally:
                sender.close()

            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                peer = node.status()["peers"][0]
                if peer["rx"] >= 1 and peer["tx"] >= 1:
                    break
                time.sleep(0.05)
            self.assertGreaterEqual(peer["rx"], 1, "Python did not receive a C++ UDP frame")
            self.assertGreaterEqual(peer["tx"], 1, "Python did not send a UDP frame to C++")

            output, _ = process.communicate(timeout=6)
            status_lines = [line[7:] for line in output.splitlines() if line.startswith("STATUS ")]
            self.assertTrue(status_lines, output)
            cpp_status = json.loads(status_lines[-1])
            cpp_peer = next(peer for peer in cpp_status["peers"] if peer["ip"] == "127.0.0.3")
            self.assertGreaterEqual(cpp_peer["rx"], 1, "C++ did not receive the Python UDP frame")
            self.assertGreaterEqual(cpp_peer["tx"], 1, "C++ did not send a UDP frame to Python")
        finally:
            node.stop()
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)


if __name__ == "__main__":
    unittest.main()
