import unittest

from bumblebxx.config import BridgeConfig
from bumblebxx.node import BridgeNode, PortStats
from bumblebxx.protocol import MAX_PAYLOAD


class OversizedDatagramSocket:
    def __init__(self):
        self.read = False

    def recvfrom(self, size):
        if size != MAX_PAYLOAD + 1:
            raise AssertionError("UDP receive buffer must detect oversized datagrams")
        if self.read:
            raise BlockingIOError
        self.read = True
        return b"x" * size, ("192.0.2.1", 12345)


class NodeTests(unittest.TestCase):
    def test_oversized_udp_datagram_is_dropped_and_counted(self):
        port = 4992
        node = BridgeNode(BridgeConfig(udp_ports=[port]))
        node._ports[port] = PortStats(listen=True)

        node._receive_udp(port, OversizedDatagramSocket())

        self.assertEqual(node._ports[port].errors, 1)
        self.assertEqual(node._ports[port].received, 0)


if __name__ == "__main__":
    unittest.main()
