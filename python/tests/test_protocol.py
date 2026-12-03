import unittest

from bumblebxx.protocol import (
    Frame,
    FrameDecoder,
    ProtocolError,
    encode_frame,
    encode_handshake,
    fnv1a,
    shared_key_hash,
)


class ProtocolTests(unittest.TestCase):
    def test_fnv1a_known_vectors(self):
        self.assertEqual(fnv1a(b""), 0x811C9DC5)
        self.assertEqual(fnv1a(b"foobar"), 0xBF9CF968)

    def test_handshake_matches_wire_format(self):
        self.assertEqual(encode_handshake("secret"), b"BRG1" + shared_key_hash("secret").to_bytes(4, "big"))

    def test_decoder_handles_fragmented_and_coalesced_frames(self):
        first = encode_frame(4992, b"discovery")
        second = encode_frame(5555, b"other")
        decoder = FrameDecoder()
        self.assertEqual(decoder.feed(first[:2]), [])
        self.assertEqual(decoder.feed(first[2:] + second), [Frame(4992, b"discovery"), Frame(5555, b"other")])

    def test_decoder_rejects_payloads_larger_than_firmware_limit(self):
        decoder = FrameDecoder()
        with self.assertRaises(ProtocolError):
            decoder.feed((1473).to_bytes(2, "big") + (4992).to_bytes(2, "big"))

    def test_frame_rejects_oversized_local_payload(self):
        with self.assertRaises(ProtocolError):
            encode_frame(4992, b"x" * 1473)


if __name__ == "__main__":
    unittest.main()
