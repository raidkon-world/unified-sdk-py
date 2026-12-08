from __future__ import annotations

import asyncio

from .asyncio_adapter import AsyncioStream
from .enums import CryptoMethod
from .interface import SocketStreamInterface


class SocketStream(SocketStreamInterface):
    """Unix/TCP socket-backed StreamInterface + SocketStreamInterface."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        uri: str | None = None,
    ) -> None:
        self._adapter = AsyncioStream(reader, writer, uri=uri)
        self._crypto_enabled = False
        self._crypto_meta: dict | None = None

    @classmethod
    async def connect_unix(cls, socket_path: str) -> "SocketStream":
        reader, writer = await asyncio.open_unix_connection(socket_path)
        return cls(reader, writer, uri=f"unix://{socket_path}")

    def getUri(self) -> str | None:
        return self._adapter.getUri()

    async def read(self, length: int) -> bytes:
        return await self._adapter.read(length)

    async def write(self, data: bytes) -> int:
        return await self._adapter.write(data)

    def close(self) -> None:
        self._adapter.close()

    async def close_async(self) -> None:
        """Закрыть и дождаться освобождения транспорта (см. AsyncioStream)."""
        await self._adapter.close_async()

    def isClosed(self) -> bool:
        return self._adapter.isClosed()

    def eof(self) -> bool:
        return self._adapter.eof()

    def setReadTimeout(self, seconds: int, microseconds: int = 0) -> None:
        self._adapter.setReadTimeout(seconds, microseconds)

    def getCryptoMeta(self) -> dict | None:
        return self._crypto_meta

    def isCryptoEnabled(self) -> bool:
        return self._crypto_enabled

    def enableCrypto(self, enable: bool, method: CryptoMethod | None = None) -> bool:
        if enable and method is None:
            return False
        self._crypto_enabled = enable
        if enable:
            self._crypto_meta = {
                "protocol": str(method),
                "cipherName": "none",
                "cipherBits": 0,
                "cipherVersion": "stub",
            }
        else:
            self._crypto_meta = None
        return True
