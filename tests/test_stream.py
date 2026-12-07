from __future__ import annotations

import asyncio
import os

import pytest

from raidkon.unified.stream import (
    AsyncioStream,
    CryptoMethod,
    LockOperation,
    ProxyStream,
    SocketProxyStream,
    StreamInterface,
    open_unix_stream,
)


class MemoryStream(StreamInterface):
    def __init__(self, reads: list[bytes] | None = None) -> None:
        self._reads = list(reads or [])
        self.writes: list[bytes] = []
        self._closed = False

    async def read(self, length: int) -> bytes:
        if self._closed:
            return b""
        if not self._reads:
            return b""
        item = self._reads.pop(0)
        if length > 0:
            return item[:length]
        return item

    async def write(self, data: bytes) -> int:
        if self._closed or not data:
            return 0
        self.writes.append(data)
        return len(data)

    def close(self) -> None:
        self._closed = True

    def isClosed(self) -> bool:
        return self._closed

    def eof(self) -> bool:
        return not self._reads


class MemorySocketStream(MemoryStream):
    def __init__(self) -> None:
        super().__init__()
        self.enabled = False

    def getCryptoMeta(self) -> dict | None:
        return {"enabled": self.enabled}

    def isCryptoEnabled(self) -> bool:
        return self.enabled

    def enableCrypto(self, enable: bool, method: CryptoMethod | None = None) -> bool:
        self.enabled = enable
        return method is None or isinstance(method, CryptoMethod)


def test_stream_interface_default_methods() -> None:
    s = MemoryStream()
    assert s.getUri() is None
    s.flush()
    assert s.seek(1) == -1
    assert s.tell() == 0
    assert s.getStat() is None
    assert s.isReadable() is True
    assert s.isWritable() is True
    assert s.isSeekable() is False
    assert s.isBinary() is True
    assert s.isTimedOut() is False
    assert s.isBlocking() is True
    assert s.getUnreadBytes() == 0
    assert s.isReadableForSelect() is True
    assert s.isWritableForSelect() is True
    assert s.isExceptForSelect() is False
    s.setBlocking(False)
    s.setReadTimeout(0)
    s.setChunkSize(123)
    s.setReadBuffer(16)
    s.setWriteBuffer(32)
    assert s.getReadTimeoutSeconds() == 0
    assert s.getReadTimeoutMicroseconds() == 0
    assert s.getChunkSize() == 8192
    assert s.getReadBuffer() == 0
    assert s.getWriteBuffer() == 0
    assert s.supportsLock() is False
    assert s.lock(LockOperation.Shared) is False
    assert s.unlock() is False
    assert s.isTty() is False
    assert s.isLocal() is True
    s.close()
    assert s.isReadable() is False
    assert s.isWritable() is False


@pytest.mark.asyncio
async def test_proxy_stream_read_write_hooks_and_partial_guard() -> None:
    backing = MemoryStream([b"ab", b"cd", b""])
    proxy = ProxyStream.of(backing)
    assert await proxy.read(2) == b"ab"
    assert await proxy.write(b"z") == 1

    async def on_read(length, read_next):
        data = await read_next(length)
        return data.upper()

    async def on_write(data, write_next):
        return await write_next(data + b"!")

    proxy.overrideOnRead(on_read)
    proxy.overrideOnWrite(on_write)
    assert await proxy.read(2) == b"CD"
    assert await proxy.write(b"x") == 1
    assert backing.writes[-1] == b"x!"

    full_reader = ProxyStream.createRead(MemoryStream([b"a", b"b", b""]), on_read)
    assert await full_reader.read(0) == b"AB"

    bad_writer = ProxyStream.createWrite(MemoryStream(), lambda data, nxt: asyncio.sleep(0, result=1))
    with pytest.raises(ValueError):
        await bad_writer.write(b"long")

    proxy.close()
    assert proxy.isClosed() is True
    assert await proxy.read(1) == b""
    assert await proxy.write(b"x") == 0


def test_socket_proxy_stream_crypto_passthrough() -> None:
    sock = MemorySocketStream()
    proxy = SocketProxyStream.ofSocket(sock)
    assert proxy.getCryptoMeta() == {"enabled": False}
    assert proxy.isCryptoEnabled() is False
    assert proxy.enableCrypto(True, CryptoMethod.TlsClient) is True
    assert proxy.isCryptoEnabled() is True


@pytest.mark.asyncio
async def test_asyncio_stream_and_open_unix_stream(tmp_path) -> None:
    sock = os.fspath(tmp_path / "stream.sock")
    payload = b"hello"

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        data = await reader.read(16)
        writer.write(data + b"!")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_unix_server(handle, path=sock)
    stream = await open_unix_stream(sock)
    assert stream.getUri() == f"unix://{sock}"
    assert await stream.write(payload) == len(payload)
    assert await stream.read(16) == payload + b"!"
    assert await stream.read(16) == b""
    assert stream.eof() is True

    stream.setReadTimeout(0, 0)
    stream.close()
    assert stream.isClosed() is True
    assert await stream.read(1) == b""
    assert await stream.write(b"x") == 0
    stream.close()

    server.close()
    await server.wait_closed()


@pytest.mark.asyncio
async def test_asyncio_stream_timeout_branch(monkeypatch) -> None:
    class FakeWriter:
        def __init__(self) -> None:
            self.closed = False

        def write(self, _data: bytes) -> None:
            return

        async def drain(self) -> None:
            return

        def close(self) -> None:
            self.closed = True

        def is_closing(self) -> bool:
            return self.closed

    async def _fake_timeout(_awaitable, timeout=None):
        if hasattr(_awaitable, "close"):
            _awaitable.close()
        raise asyncio.TimeoutError()

    reader = asyncio.StreamReader()
    stream = AsyncioStream(reader, FakeWriter())
    stream.setReadTimeout(0, 1000)
    monkeypatch.setattr(asyncio, "wait_for", _fake_timeout)
    assert await stream.read(1) == b""
