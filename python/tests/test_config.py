import json
import os
import tempfile
import unittest
from pathlib import Path

from bumblebxx.config import BridgeConfig, ConfigError


class ConfigTests(unittest.TestCase):
    def test_round_trip_saves_private_configuration(self):
        config = BridgeConfig.example()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            config.save(path)
            self.assertEqual(BridgeConfig.load(path), config)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_rejects_oversized_or_invalid_values(self):
        with self.assertRaises(ConfigError):
            BridgeConfig(udp_ports=[0]).validate()
        with self.assertRaises(ConfigError):
            BridgeConfig(nodes=["not-an-ip"]).validate()
        with self.assertRaises(ConfigError):
            BridgeConfig(shared_key="x" * 33).validate()

    def test_unknown_fields_are_rejected(self):
        with self.assertRaises(ConfigError):
            BridgeConfig.from_dict({"extra": True})

    def test_duplicate_node_addresses_are_normalized(self):
        config = BridgeConfig(nodes=["192.168.10.50", "192.168.10.50"])
        config.validate()
        self.assertEqual(config.nodes, ["192.168.10.50"])

    def test_example_config_is_json_serializable(self):
        self.assertIn('"tcp_port": 5555', json.dumps(BridgeConfig.example().__dict__))


if __name__ == "__main__":
    unittest.main()
