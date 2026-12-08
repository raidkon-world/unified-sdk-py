from __future__ import annotations

import asyncio

from .interface import SocketStreamInterface


class AsyncioStream(SocketStreamInterface):
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        uri: str | None = None,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._closed = False
        self._uri = uri
        self._read_timeout: float | None = None
        self._eof = False

    def getUri(self) -> str | None:
        return self._uri

    async def read(self, length: int) -> bytes:
        if self._closed:
            return b""
        n = length if length and length > 0 else -1
        try:
            if self._read_timeout is not None:
                data = await asyncio.wait_for(self._reader.read(n), timeout=self._read_timeout)
            else:
                data = await self._reader.read(n)
        except asyncio.TimeoutError:
            return b""
        if not data:
            self._eof = True
        return data

    async def write(self, data: bytes) -> int:
        if self._closed or not data:
            return 0
        self._writer.write(data)
        await self._writer.drain()
        return len(data)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._writer.close()

    async def close_async(self) -> None:
        """Закрыть и дождаться освобождения транспорта.

        `close()` только инициирует закрытие: транспорт остаётся до
        следующего цикла loop. Если loop успевает закрыться раньше, его
        `__del__` обращается к уже закрытому loop и падает с
        RuntimeError('Event loop is closed'). В асинхронном коде используйте
        этот метод.
        """
        if self._closed:
            return
        self._closed = True
        self._writer.close()
        try:
            await self._writer.wait_closed()
        except (ConnectionResetError, BrokenPipeError):
            pass

    def isClosed(self) -> bool:
        return self._closed or self._writer.is_closing()

    def eof(self) -> bool:
        return self._eof

    def setReadTimeout(self, seconds: int, microseconds: int = 0) -> None:
        total = float(seconds) + (float(microseconds) / 1_000_000)
        self._read_timeout = total if total > 0 else None


async def open_unix_stream(socket_path: str) -> AsyncioStream:
    reader, writer = await asyncio.open_unix_connection(socket_path)
    return AsyncioStream(reader, writer, uri=f"unix://{socket_path}")
