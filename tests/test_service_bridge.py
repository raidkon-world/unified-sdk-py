from __future__ import annotations

import asyncio
import os

import pytest

from raidkon.unified.async_.promise import CallCancelledError, TransportPromise
from raidkon.unified.service_bridge.blob import Blob
from raidkon.unified.service_bridge.client import Client
from raidkon.unified.service_bridge.errors import CallRejectedError, ProtocolError, SocketError
from raidkon.unified.service_bridge.options import (
    ClientOption,
    ServerOption,
    validate_client_option,
    validate_server_option,
)
from raidkon.unified.service_bridge.protocol import (
    OP_CALL_REJECT,
    OP_CALL_RESOLVE,
    OP_MESSAGE_SEND_ACK,
    OP_PING,
)
from raidkon.unified.service_bridge.server import EventNewCall, EventNewConnection, EventNewMessage, Server


def test_blob_options_and_call_rejected_error() -> None:
    b = Blob("payload", Blob.FORMAT_BIN)
    assert b.format() == Blob.FORMAT_BIN
    assert b.bytes() == "payload"

    err = CallRejectedError("E1", "failed", {"x": 1})
    assert err.code == "E1"
    assert err.meta == {"x": 1}


def test_validate_options_raise_socket_error() -> None:
    with pytest.raises(SocketError):
        validate_client_option(ClientOption())
    with pytest.raises(SocketError):
        validate_server_option(ServerOption())


@pytest.mark.asyncio
async def test_client_server_message_call_reject_cancel_and_extract(tmp_path) -> None:
    sock = os.fspath(tmp_path / "bridge.sock")
    events: list[object] = []

    server = Server(ServerOption(socket=sock))

    def on_event(ev) -> None:
        events.append(ev)
        if isinstance(ev, EventNewCall):
            payload = ev.data()
            if payload.get("kind") == "resolve":
                ev.resolve({"ok": True})
            elif payload.get("kind") == "reject":
                ev.reject(CallRejectedError("DENY", "denied", {"a": 1}))
            elif payload.get("kind") == "cancel-wait":
                return

    server.onEvent(on_event)
    await server.loop(20)

    client = await Client.connect(ClientOption(socket=sock))
    sent = client.send({"msg": 1})
    await client.await_sends(200)
    assert await sent is True

    call_ok = client.call({"kind": "resolve"})
    assert await call_ok == {"ok": True}

    call_bad = client.call({"kind": "reject"})
    with pytest.raises(CallRejectedError) as reject_exc:
        await call_bad
    assert reject_exc.value.code == "DENY"

    call_cancel = client.call({"kind": "cancel-wait"})
    call_cancel.cancel()
    with pytest.raises(CallCancelledError):
        await call_cancel

    conn_events = [e for e in events if isinstance(e, EventNewConnection)]
    msg_events = [e for e in events if isinstance(e, EventNewMessage)]
    call_events = [e for e in events if isinstance(e, EventNewCall)]
    assert conn_events and msg_events and call_events
    assert msg_events[0].data() == {"msg": 1}
    assert call_events[0].isAllowExtract() is True
    child = call_events[0].extractToServer()
    assert call_events[0].isAllowExtract() is False
    with pytest.raises(ProtocolError):
        call_events[0].extractToServer()
    child.close()

    await client.aclose()
    server.close()


@pytest.mark.asyncio
async def test_client_dispatch_readloop_and_handshake_branches() -> None:
    class DummyConn:
        def __init__(self, envelopes=None):
            self.writes: list[tuple[str, str, int, dict]] = []
            self._env = list(envelopes or [])
            self.closed = False

        async def write_envelope(self, op, conn, req, body):
            self.writes.append((op, conn, req, body))

        async def read_envelope(self):
            if self._env:
                item = self._env.pop(0)
                if isinstance(item, BaseException):
                    raise item
                return item
            raise ConnectionError("closed")

        def get_stream(self):
            return object()

        def close(self):
            self.closed = True

    c = Client(ClientOption(stream=object()))
    c._conn = DummyConn([{"op": "wrong", "conn": "cX", "req": 0, "body": {}}])
    with pytest.raises(RuntimeError):
        await c._handshake()

    c._conn = DummyConn([{"op": "conn.hello.ack", "conn": "c1", "req": 0, "body": {"conn_id": "id1"}}])
    await c._handshake()
    assert c._conn_id == "id1"

    send_p = TransportPromise()
    c._send_wait[10] = send_p
    call_p = TransportPromise()
    c._call_wait[11] = call_p  # type: ignore[assignment]
    await c._dispatch({"op": OP_MESSAGE_SEND_ACK, "req": 10, "body": {}})
    assert send_p.data() is True

    from raidkon.unified.async_.promise import CallPromise

    cp_ok = CallPromise()
    c._call_wait[12] = cp_ok
    await c._dispatch({"op": OP_CALL_RESOLVE, "req": 12, "body": {"x": 1}})
    assert await cp_ok == {"x": 1}

    cp_bad = CallPromise()
    c._call_wait[13] = cp_bad
    await c._dispatch({"op": OP_CALL_REJECT, "req": 13, "body": {"code": "E", "message": "m"}})
    with pytest.raises(CallRejectedError):
        await cp_bad

    c._conn = DummyConn()
    c._conn_id = "cc"
    await c._dispatch({"op": OP_PING, "req": 5, "body": {}})
    assert c._conn.writes

    c._conn = DummyConn([asyncio.CancelledError()])
    await c._read_loop()
    c._conn = DummyConn([ConnectionError("x")])
    await c._read_loop()

    c._reader_task = asyncio.create_task(asyncio.sleep(1))
    c.close()
    assert c._conn.closed is True
