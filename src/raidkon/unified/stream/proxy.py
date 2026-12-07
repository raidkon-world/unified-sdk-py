from __future__ import annotations

from typing import Awaitable, Callable

from .enums import CryptoMethod
from .interface import SocketStreamInterface, StreamInterface

ReadHook = Callable[[int, Callable[[int], Awaitable[bytes]]], Awaitable[bytes]]
WriteHook = Callable[[bytes, Callable[[bytes], Awaitable[int]]], Awaitable[int]]


class ProxyStream(StreamInterface):
    def __init__(self, backing: StreamInterface) -> None:
        self._backing = backing
        self._closed = False
        self._on_read: ReadHook | None = None
        self._on_write: WriteHook | None = None

    @classmethod
    def of(cls, backing: StreamInterface) -> "ProxyStream":
        return cls(backing)

    @classmethod
    def createRead(cls, backing: StreamInterface, on_read: ReadHook) -> StreamInterface:
        proxy = cls(backing)
        proxy.overrideOnRead(on_read)
        return proxy

    @classmethod
    def createWrite(cls, backing: StreamInterface, on_write: WriteHook) -> StreamInterface:
        proxy = cls(backing)
        proxy.overrideOnWrite(on_write)
        return proxy

    def overrideOnRead(self, on_read: ReadHook) -> None:
        self._on_read = on_read

    def overrideOnWrite(self, on_write: WriteHook) -> None:
        self._on_write = on_write

    async def read(self, length: int) -> bytes:
        if self._closed:
            return b""
        if self._on_read is None:
            return await self._backing.read(length)

        async def _read_inner(n: int) -> bytes:
            if n > 0:
                return await self._backing.read(n)
            chunks: list[bytes] = []
            while True:
                chunk = await self._backing.read(8192)
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks)

        return await self._on_read(length, _read_inner)  # type: ignore[arg-type]

    async def write(self, data: bytes) -> int:
        if self._closed or not data:
            return 0
        if self._on_write is None:
            return await self._backing.write(data)

        async def _write_inner(raw: bytes) -> int:
            return await self._backing.write(raw)

        written = await self._on_write(data, _write_inner)  # type: ignore[arg-type]
        if written <= 0:
            return 0
        if written < len(data):
            raise ValueError("proxy write hook returned partial consume")
        return len(data)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._backing.close()

    def isClosed(self) -> bool:
        return self._closed or self._backing.isClosed()

    def eof(self) -> bool:
        return self._backing.eof()


class SocketProxyStream(ProxyStream, SocketStreamInterface):
    def __init__(self, socket: SocketStreamInterface) -> None:
        super().__init__(socket)
        self._socket = socket

    @classmethod
    def ofSocket(cls, socket: SocketStreamInterface) -> "SocketProxyStream":
        return cls(socket)

    def getCryptoMeta(self) -> dict | None:
        return self._socket.getCryptoMeta()

    def isCryptoEnabled(self) -> bool:
        return self._socket.isCryptoEnabled()

    def enableCrypto(self, enable: bool, method: CryptoMethod | None = None) -> bool:
        return self._socket.enableCrypto(enable, method)
