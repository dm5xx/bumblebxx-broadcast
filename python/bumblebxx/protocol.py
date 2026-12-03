from __future__ import annotations

from dataclasses import dataclass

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

    @property
    def is_ping(self) -> bool:
        return self.port == 0 and not self.payload


def fnv1a(data: bytes) -> int:
    value = 2166136261
    for octet in data:
        value = ((value ^ octet) * 16777619) & 0xFFFFFFFF
    return value


def shared_key_hash(key: str) -> int:
    return fnv1a(key.encode("utf-8"))


def encode_handshake(key: str) -> bytes:
    return MAGIC + shared_key_hash(key).to_bytes(4, "big")


def encode_frame(port: int, payload: bytes) -> bytes:
    if not 0 <= port <= 65535:
        raise ProtocolError("UDP port must be between 0 and 65535")
    if len(payload) > MAX_PAYLOAD:
        raise ProtocolError(f"UDP payload exceeds {MAX_PAYLOAD} bytes")
    return len(payload).to_bytes(2, "big") + port.to_bytes(2, "big") + payload


class FrameDecoder:
    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[Frame]:
        self._buffer.extend(data)
        frames: list[Frame] = []
        offset = 0
        while len(self._buffer) - offset >= FRAME_HEADER_SIZE:
            length = int.from_bytes(self._buffer[offset : offset + 2], "big")
            port = int.from_bytes(self._buffer[offset + 2 : offset + 4], "big")
            if length > MAX_PAYLOAD:
                self._buffer.clear()
                raise ProtocolError(f"UDP payload exceeds {MAX_PAYLOAD} bytes")
            end = offset + FRAME_HEADER_SIZE + length
            if len(self._buffer) < end:
                break
            frames.append(Frame(port, bytes(self._buffer[offset + 4 : end])))
            offset = end
        if offset:
            del self._buffer[:offset]
        if len(self._buffer) > MAX_FRAME_SIZE:
            self._buffer.clear()
            raise ProtocolError("receive buffer exceeded the maximum frame size")
        return frames

    def clear(self) -> None:
        self._buffer.clear()
