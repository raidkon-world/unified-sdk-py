from __future__ import annotations

import asyncio
import os
import tempfile

import pytest

from raidkon.unified.service_bridge.framed import FramedConn
from raidkon.unified.service_bridge.protocol import (
    BLOB_INLINE_MAX,
    BLOB_REF_TAG,
    FRAME_BLOB_STREAM,
    FRAME_CTRL,
    OP_CALL_RESOLVE,
    OP_CONN_HELLO,
    ROLE_CLIENT,
    encode_body,
    pack_envelope,
    read_frame,
    resolve_blobs,
    unpack_envelope,
    write_frame,
)


def test_write_read_frame_roundtrip() -> None:
    body = b"hello"
    framed = write_frame(FRAME_CTRL, body)
    ft, got, rest = read_frame(framed, 0)
    assert ft == FRAME_CTRL
    assert got == body
    assert rest == len(framed)


def test_read_frame_partial_returns_none() -> None:
    framed = write_frame(FRAME_CTRL, b"x")
    assert read_frame(framed[:3], 0) is None


def test_pack_unpack_envelope_v2() -> None:
    raw = pack_envelope(OP_CONN_HELLO, "", 0, {"role": ROLE_CLIENT})
    env = unpack_envelope(raw)
    assert env["v"] == 2
    assert env["op"] == OP_CONN_HELLO
    assert env["body"]["role"] == ROLE_CLIENT


def test_encode_body_large_blob_stream() -> None:
    large = bytes([0xAB]) * (BLOB_INLINE_MAX + 1)
    encoded, frames = encode_body({"payload": large})
    assert encoded["payload"] == [BLOB_REF_TAG, 1]
    assert len(frames) == 1
    ft, body, _ = read_frame(frames[0], 0)
    assert ft == FRAME_BLOB_STREAM
    blob_id = int.from_bytes(body[:4], "little")
    size = int.from_bytes(body[4:12], "little")
    assert blob_id == 1
    assert size == len(large)
    assert body[12:] == large


def test_resolve_blobs_nested() -> None:
    blobs = {2: b"nested"}
    body = {"meta": {"file": [BLOB_REF_TAG, 2]}}
    out = resolve_blobs(body, blobs)
    assert out["meta"]["file"] == b"nested"


@pytest.mark.asyncio
async def test_framed_conn_large_blob_roundtrip() -> None:
    path = os.path.join(tempfile.mkdtemp(), "st-pytest.sock")
    if os.path.exists(path):
        os.unlink(path)

    large = bytes([0x42]) * (BLOB_INLINE_MAX + 1)
    got: bytes | None = None

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal got
        fc = FramedConn(reader, writer)
        env = await fc.read_envelope()
        got = env["body"]["payload"]
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_unix_server(handle, path=path)
    reader, writer = await asyncio.open_unix_connection(path)
    fc = FramedConn(reader, writer)
    await fc.write_envelope(OP_CALL_RESOLVE, "c1", 1, {"payload": large})
    writer.close()
    await writer.wait_closed()
    server.close()
    await server.wait_closed()
    os.unlink(path)

    assert got == large
