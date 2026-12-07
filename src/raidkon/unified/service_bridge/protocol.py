from __future__ import annotations

import struct
from typing import Any

import msgpack

FRAME_CTRL = 0x01
FRAME_BLOB_STREAM = 0x02
BLOB_INLINE_MAX = 64 * 1024
BLOB_REF_TAG = "@blob"

OP_CONN_HELLO = "conn.hello"
OP_CONN_HELLO_ACK = "conn.hello.ack"
OP_MESSAGE_SEND = "message.send"
OP_MESSAGE_SEND_ACK = "message.send.ack"
OP_CALL_INVOKE = "call.invoke"
OP_CALL_CANCEL = "call.cancel"
OP_CALL_RESOLVE = "call.resolve"
OP_CALL_REJECT = "call.reject"
OP_PING = "ping"
OP_PONG = "pong"

ROLE_CLIENT = "client"

Data = dict[str, Any]


def read_frame(buf: bytes, offset: int = 0) -> tuple[int, bytes, int] | None:
    if len(buf) - offset < 5:
        return None
    ft = buf[offset]
    ln = struct.unpack_from("<I", buf, offset + 1)[0]
    if len(buf) - offset < 5 + ln:
        return None
    body = buf[offset + 5 : offset + 5 + ln]
    return ft, body, offset + 5 + ln


def write_frame(ft: int, body: bytes) -> bytes:
    return struct.pack("<BI", ft, len(body)) + body


def pack_envelope(op: str, conn: str, req: int, body: Data | None) -> bytes:
    env = {"v": 2, "op": op, "conn": conn, "req": req, "body": body or {}}
    return msgpack.packb(env, use_bin_type=True)


def unpack_envelope(raw: bytes) -> dict[str, Any]:
    return msgpack.unpackb(raw, raw=False)


def resolve_blobs(body: Data, blobs: dict[int, bytes]) -> Data:
    out: Data = {}
    for k, v in body.items():
        out[k] = _resolve_value(v, blobs)
    return out


def _resolve_value(v: Any, blobs: dict[int, bytes]) -> Any:
    if isinstance(v, list) and len(v) == 2 and v[0] == BLOB_REF_TAG:
        return blobs.get(int(v[1]), b"")
    if isinstance(v, dict):
        return resolve_blobs(v, blobs)
    return v


def encode_body(body: Data) -> tuple[Data, list[bytes]]:
    out: Data = {}
    frames: list[bytes] = []
    next_id = 0
    for k, v in body.items():
        if isinstance(v, (bytes, bytearray)) and len(v) > BLOB_INLINE_MAX:
            next_id += 1
            hdr = struct.pack("<IQ", next_id, len(v))
            frames.append(write_frame(FRAME_BLOB_STREAM, hdr + bytes(v)))
            out[k] = [BLOB_REF_TAG, next_id]
        else:
            out[k] = v
    return out, frames
