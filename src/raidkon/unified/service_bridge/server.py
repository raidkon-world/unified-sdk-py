from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Callable

from raidkon.unified.async_.promise import AwaitablePromise
from raidkon.unified.stream import StreamInterface

from .errors import CallRejectedError, ProtocolError
from .framed import FramedConn
from .options import ServerOption, validate_server_option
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
EventCallback = Callable[["Event"], Any]


@dataclass(slots=True)
class _PeerState:
    conn_id: str
    conn: FramedConn
    owner: "Server"
    extracted: bool = False
    calls: dict[int, asyncio.Event] = field(default_factory=dict)


class Event:
    def __init__(self, peer: _PeerState) -> None:
        self._peer = peer

    def isAllowExtract(self) -> bool:
        return not self._peer.extracted

    def extractToServer(self) -> "Server":
        if not self.isAllowExtract():
            raise ProtocolError("extract is not allowed")
        child = Server(ServerOption(stream=self._peer.conn.get_stream()))
        child._is_extracted_server = True
        self._peer.extracted = True
        self._peer.owner = child
        child._peers[self._peer.conn_id] = self._peer
        return child


class EventNewConnection(Event):
    type = "newConnection"

    def __init__(self, peer: _PeerState) -> None:
        super().__init__(peer)
        self.connId = peer.conn_id


class EventNewMessage(Event):
    type = "newMessage"

    def __init__(self, peer: _PeerState, payload: Data) -> None:
        super().__init__(peer)
        self._payload = payload

    def data(self) -> Data:
        return self._payload


class EventNewCall(Event):
    type = "newCall"

    def __init__(self, peer: _PeerState, req: int, payload: Data) -> None:
        super().__init__(peer)
        self._req = req
        self._payload = payload
        self._cancel = peer.calls.setdefault(req, asyncio.Event())

    def data(self) -> Data:
        return self._payload

    def isCanceled(self) -> bool:
        return self._cancel.is_set()

    def resolve(self, result: Any) -> None:
        self._peer.calls.pop(self._req, None)
        payload = result if isinstance(result, dict) else {"result": result}
        asyncio.create_task(
            self._peer.conn.write_envelope(OP_CALL_RESOLVE, self._peer.conn_id, self._req, payload)
        )

    def reject(self, error: Exception) -> None:
        self._peer.calls.pop(self._req, None)
        body: Data = {"code": "error", "message": str(error)}
        if isinstance(error, CallRejectedError):
            body = {"code": error.code, "message": str(error), "meta": error.meta}
        asyncio.create_task(
            self._peer.conn.write_envelope(OP_CALL_REJECT, self._peer.conn_id, self._req, body)
        )


EventType = EventNewConnection | EventNewMessage | EventNewCall
Event = EventType


class Server:
    def __init__(self, opt: ServerOption) -> None:
        validate_server_option(opt)
        self._opt = opt
        self._callbacks: list[EventCallback] = []
        self._server: asyncio.Server | None = None
        self._closed = False
        self._conn_seq = 0
        self._peers: dict[str, _PeerState] = {}
        self._ready = False
        self._is_extracted_server = False

    def onEvent(self, callback: EventCallback) -> None:
        self._callbacks.append(callback)

    def _emit(self, ev: Event) -> None:
        for cb in self._callbacks:
            cb(ev)

    async def _ensure_listening(self) -> None:
        if self._ready or self._is_extracted_server:
            self._ready = True
            return
        assert self._opt.socket is not None
        self._server = await asyncio.start_unix_server(self._serve_peer, path=self._opt.socket)
        self._ready = True

    def loop(self, ms: int = 0) -> AwaitablePromise:
        out = AwaitablePromise()

        async def _run() -> None:
            await self._ensure_listening()
            if ms <= 0:
                while not self._closed:
                    await asyncio.sleep(0.05)
            else:
                await asyncio.sleep(ms / 1000)
            out.fulfill(None)

        asyncio.create_task(_run())
        return out

    def close(self) -> None:
        self._closed = True
        if self._server is not None:
            self._server.close()
        for peer in list(self._peers.values()):
            peer.conn.close()
        self._peers.clear()

    async def _serve_peer(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        conn = FramedConn(reader, writer)
        hello = await conn.read_envelope()
        if hello["op"] != OP_CONN_HELLO:
            raise ProtocolError(f"expected {OP_CONN_HELLO}")
        self._conn_seq += 1
        cid = f"c{self._conn_seq}"
        await conn.write_envelope(OP_CONN_HELLO_ACK, cid, 0, {"conn_id": cid})
        peer = _PeerState(conn_id=cid, conn=conn, owner=self)
        self._peers[cid] = peer
        self._emit(EventNewConnection(peer))

        try:
            while not self._closed:
                env = await conn.read_envelope()
                op = env["op"]
                req = int(env["req"])
                owner = peer.owner
                if op == OP_MESSAGE_SEND:
                    await conn.write_envelope(OP_MESSAGE_SEND_ACK, cid, req, {})
                    owner._emit(EventNewMessage(peer, env.get("body") or {}))
                elif op == OP_CALL_INVOKE:
                    owner._emit(EventNewCall(peer, req, env.get("body") or {}))
                elif op == OP_CALL_CANCEL:
                    cancel = peer.calls.pop(req, None)
                    if cancel:
                        cancel.set()
                elif op == OP_PING:
                    await conn.write_envelope(OP_PONG, cid, req, {})
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self._peers.pop(cid, None)
            conn.close()
