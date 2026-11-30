"""Unit tests for length-prefixed stdio IPC framing."""

from __future__ import annotations

import io
import struct

import pytest

from utter.engine_client.protocol import (
    FRAME_JSON,
    FRAME_PCM,
    MAX_FRAME_BYTES,
    ProtocolError,
    encode_json_frame,
    encode_pcm_frame,
    read_frame,
    write_json_frame,
    write_pcm_frame,
)


def test_json_and_pcm_round_trip() -> None:
    buf = io.BytesIO()
    write_json_frame(buf, {"type": "hello", "text": "UTTER — Speak. Transcribe. Create."})
    pcm = b"\x01\x02\x03\x04" * 200
    write_pcm_frame(buf, pcm)
    buf.seek(0)

    f1 = read_frame(buf)
    assert f1 is not None
    assert f1[0] == FRAME_JSON
    assert f1[1] == {"type": "hello", "text": "UTTER — Speak. Transcribe. Create."}

    f2 = read_frame(buf)
    assert f2 is not None
    assert f2[0] == FRAME_PCM
    assert f2[1] == pcm

    assert read_frame(buf) is None


def test_corrupt_and_truncated_frames_raise() -> None:
    # Truncated mid-header
    with pytest.raises(ProtocolError, match="EOF"):
        read_frame(io.BytesIO(b"\x00\x01"))

    # Truncated payload
    raw = encode_json_frame({"type": "ping"})
    with pytest.raises(ProtocolError, match="EOF"):
        read_frame(io.BytesIO(raw[:-3]))

    # Unknown frame type 0x99
    bad_type = struct.pack(">IB", 2, 0x99) + b"x"
    with pytest.raises(ProtocolError, match="Unknown frame type"):
        read_frame(io.BytesIO(bad_type))

    # Oversized frame length
    huge = struct.pack(">IB", MAX_FRAME_BYTES + 10, FRAME_JSON)
    with pytest.raises(ProtocolError, match="Invalid frame length"):
        read_frame(io.BytesIO(huge))

    # Non-dict JSON
    not_obj = struct.pack(">IB", 3, FRAME_JSON) + b"[]"
    with pytest.raises(ProtocolError, match="must be an object"):
        read_frame(io.BytesIO(not_obj))


def test_encode_pcm_empty_is_valid() -> None:
    raw = encode_pcm_frame(b"")
    frame = read_frame(io.BytesIO(raw))
    assert frame == (FRAME_PCM, b"")
