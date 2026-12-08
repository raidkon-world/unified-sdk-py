from __future__ import annotations

import pytest

from raidkon.unified.stream import CryptoMethod, SocketStream


@pytest.mark.asyncio
async def test_socket_stream_unix(tmp_path) -> None:
    import asyncio
    import os

    sock = os.fspath(tmp_path / "sock")
    payload = b"ping"

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        data = await reader.read(8)
        writer.write(data)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_unix_server(handle, path=sock)
    stream = await SocketStream.connect_unix(sock)
    assert stream.getUri() == f"unix://{sock}"
    assert stream.enableCrypto(True, CryptoMethod.TlsClient) is True
    assert stream.isCryptoEnabled() is True
    assert stream.getCryptoMeta() is not None
    await stream.write(payload)
    assert await stream.read(8) == payload
    # close_async дожидается wait_closed: иначе транспорт доживёт до закрытия
    # loop и упадёт в __del__ с RuntimeError('Event loop is closed').
    await stream.close_async()
    server.close()
    await server.wait_closed()
