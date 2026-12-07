from __future__ import annotations

import asyncio
from typing import Any

from raidkon.unified.stream import AsyncioStream, StreamInterface

from .protocol import (
    FRAME_BLOB_STREAM,
    FRAME_CTRL,
    Data,
    encode_body,
    pack_envelope,
    read_frame,
    resolve_blobs,
    unpack_envelope,
    write_frame,
)


class FramedConn:
    def __init__(
        self,
        reader_or_stream: asyncio.StreamReader | StreamInterface,
        writer: asyncio.StreamWriter | None = None,
    ) -> None:
        if writer is None:
            assert isinstance(reader_or_stream, StreamInterface)
            self._stream = reader_or_stream
        else:
            assert isinstance(reader_or_stream, asyncio.StreamReader)
            self._stream = AsyncioStream(reader_or_stream, writer)
        self._buf = b""
        self._write_lock = asyncio.Lock()

    async def write_envelope(self, op: str, conn: str, req: int, body: Data | None) -> None:
        encoded, blob_frames = encode_body(body or {})
        ctrl = write_frame(FRAME_CTRL, pack_envelope(op, conn, req, encoded))
        async with self._write_lock:
            for bf in blob_frames:
                await self._stream.write(bf)
            await self._stream.write(ctrl)

    async def read_envelope(self) -> dict[str, Any]:
        while True:
            env = self._try_parse()
            if env is not None:
                return env
            chunk = await self._stream.read(65536)
            if not chunk:
                raise ConnectionError("socket closed")
            self._buf += chunk

    def _try_parse(self) -> dict[str, Any] | None:
        off = 0
        pending: dict[int, bytes] = {}
        while off < len(self._buf):
            parsed = read_frame(self._buf, off)
            if parsed is None:
                return None
            ft, body, off = parsed
            if ft == FRAME_BLOB_STREAM:
                blob_id = int.from_bytes(body[0:4], "little")
                sz = int.from_bytes(body[4:12], "little")
                pending[blob_id] = body[12 : 12 + sz]
                continue
            if ft == FRAME_CTRL:
                env = unpack_envelope(body)
                env["body"] = resolve_blobs(env.get("body") or {}, pending)
                self._buf = self._buf[off:]
                return env
        return None

    def close(self) -> None:
        self._stream.close()

    def get_stream(self) -> StreamInterface:
        return self._stream
