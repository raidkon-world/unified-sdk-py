from __future__ import annotations

import asyncio

from raidkon.unified.async_.promise import (
    AwaitablePromise,
    CallCancelledError,
    CallPromise,
    TransportPromise,
    timeout,
)
from raidkon.unified.stream import StreamInterface, open_unix_stream

from .errors import CallRejectedError
from .framed import FramedConn
from .options import ClientOption, validate_client_option
from .protocol import (
    OP_CALL_CANCEL,
    OP_CALL_INVOKE,
    OP_CALL_REJECT,
    OP_CALL_RESOLVE,
    OP_CONN_HELLO,
    OP_CONN_HELLO_ACK,
    OP_MESSAGE_SEND,
    OP_MESSAGE_SEND_ACK,
    OP_PING,
    OP_PONG,
    Data,
)


class Client:
    def __init__(self, opt: ClientOption) -> None:
        validate_client_option(opt)
        self._opt = opt
        self._conn: FramedConn | None = None
        self._conn_id = ""
        self._next_req = 0
        self._send_wait: dict[int, TransportPromise] = {}
        self._call_wait: dict[int, CallPromise] = {}
        self._pending_send: list[TransportPromise] = []
        self._reader_task: asyncio.Task[None] | None = None

    @classmethod
    async def connect(cls, opt: ClientOption) -> Client:
        c = cls(opt)
        stream = opt.stream
        if stream is None:
            assert opt.socket is not None
            stream = await open_unix_stream(opt.socket)
        c._conn = FramedConn(stream)
        await c._handshake()
        c._reader_task = asyncio.create_task(c._read_loop())
        return c

    async def _handshake(self) -> None:
        assert self._conn
        await self._conn.write_envelope(OP_CONN_HELLO, "", 0, {"role": "client"})
        ack = await self._conn.read_envelope()
        if ack["op"] != OP_CONN_HELLO_ACK:
            raise RuntimeError(f"expected {OP_CONN_HELLO_ACK}")
        self._conn_id = str(ack.get("body", {}).get("conn_id", ack.get("conn", "")))

    async def _read_loop(self) -> None:
        assert self._conn
        try:
            while True:
                env = await self._conn.read_envelope()
                await self._dispatch(env)
        except (asyncio.CancelledError, ConnectionError):
            pass

    async def _dispatch(self, env: dict) -> None:
        op = env["op"]
        req = int(env["req"])
        if op == OP_MESSAGE_SEND_ACK:
            p = self._send_wait.pop(req, None)
            if p:
                p.fulfill(True)
        elif op == OP_CALL_RESOLVE:
            p = self._call_wait.pop(req, None)
            if p:
                p.fulfill(env.get("body") or {})
        elif op == OP_CALL_REJECT:
            p = self._call_wait.pop(req, None)
            body = env.get("body") or {}
            if p:
                p.reject(
                    CallRejectedError(
                        str(body.get("code", "error")),
                        str(body.get("message", "rejected")),
                        body.get("meta"),
                    )
                )
        elif op == OP_PING:
            assert self._conn
            await self._conn.write_envelope(OP_PONG, self._conn_id, req, {})

    def send(self, data: Data | None = None) -> TransportPromise:
        assert self._conn
        self._next_req += 1
        req = self._next_req
        p = AwaitablePromise()
        self._send_wait[req] = p
        self._pending_send.append(p)

        async def _do() -> None:
            await self._conn.write_envelope(OP_MESSAGE_SEND, self._conn_id, req, data or {})

        asyncio.create_task(_do())
        return p

    def call(self, data: Data | None = None) -> CallPromise:
        assert self._conn
        self._next_req += 1
        req = self._next_req
        p = CallPromise()
        self._call_wait[req] = p

        def _cancel() -> None:
            p.reject(CallCancelledError("call canceled"))
            if self._conn:
                asyncio.create_task(
                    self._conn.write_envelope(OP_CALL_CANCEL, self._conn_id, req, {})
                )

        p.set_cancel(_cancel)
        async def _invoke() -> None:
            await self._conn.write_envelope(OP_CALL_INVOKE, self._conn_id, req, data or {})

        asyncio.create_task(_invoke())
        return p

    async def await_(self, timeout_ms: int | None = None) -> None:
        ms = timeout_ms if timeout_ms is not None else 0
        pending = self._pending_send[:]
        self._pending_send.clear()
        for p in pending:
            await timeout(p, ms)

    async def await_sends(self, timeout_ms: int | None = None) -> None:
        await self.await_(timeout_ms)

    def getStream(self) -> StreamInterface:
        assert self._conn
        return self._conn.get_stream()

    def close(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
        if self._conn:
            self._conn.close()

    async def aclose(self) -> None:
        self.close()
