"""Length-prefixed stdio IPC framing for utter-engine worker (matches utter client)."""

from __future__ import annotations

import json
import struct
from typing import Any, BinaryIO

PROTOCOL_VERSION = 1
FRAME_JSON = 0x01
FRAME_PCM = 0x02

_HEADER_STRUCT = struct.Struct(">IB")
MAX_FRAME_BYTES = 16 * 1024 * 1024


class ProtocolError(ValueError):
    """Raised on malformed or out-of-bounds IPC frames."""


def write_json_frame(stream: BinaryIO, message: dict[str, Any]) -> None:
    payload = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    total_len = 1 + len(payload)
    if total_len > MAX_FRAME_BYTES:
        raise ProtocolError(f"JSON frame exceeds max size: {total_len}")
    stream.write(_HEADER_STRUCT.pack(total_len, FRAME_JSON) + payload)
    stream.flush()


def _read_exact(stream: BinaryIO, n: int) -> bytes | None:
    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        data = stream.read(remaining)
        if not data:
            if not chunks:
                return None
            raise ProtocolError("Unexpected EOF mid-frame")
        chunks.append(data)
        remaining -= len(data)
    return b"".join(chunks)


def read_frame(stream: BinaryIO) -> tuple[int, dict[str, Any] | bytes] | None:
    header = _read_exact(stream, _HEADER_STRUCT.size)
    if header is None:
        return None
    total_len, frame_type = _HEADER_STRUCT.unpack(header)
    if total_len < 1 or total_len > MAX_FRAME_BYTES:
        raise ProtocolError(f"Invalid frame length: {total_len}")
    payload_len = total_len - 1
    payload = _read_exact(stream, payload_len) if payload_len > 0 else b""
    if payload is None:
        raise ProtocolError("Unexpected EOF reading frame payload")

    if frame_type == FRAME_JSON:
        try:
            obj = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProtocolError(f"Corrupt JSON frame: {exc}") from exc
        if not isinstance(obj, dict):
            raise ProtocolError("JSON control frame must be an object")
        return FRAME_JSON, obj

    if frame_type == FRAME_PCM:
        return FRAME_PCM, payload

    raise ProtocolError(f"Unknown frame type: 0x{frame_type:02x}")
