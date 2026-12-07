from __future__ import annotations

import asyncio

import pytest

from raidkon.unified.async_.promise import (
    AggregateAsyncError,
    AsyncError,
    AwaitablePromise,
    CallCancelledError,
    CallPromise,
    RejectError,
    TimeoutError,
    TransportPromise,
    all,
    all_settled,
    any,
    await_promise,
    race,
    sleep,
    timeout,
)


@pytest.mark.asyncio
async def test_transport_promise_lifecycle_and_aliases() -> None:
    p = TransportPromise()
    assert p.isPending() is True
    assert p.is_pending() is True
    with pytest.raises(RuntimeError):
        p.data()
    with pytest.raises(RuntimeError):
        p.error()

    p.fulfill({"ok": 1})
    assert p.isFulfilled() is True
    assert p.is_fulfilled() is True
    assert p.isRejected() is False
    assert p.is_rejected() is False
    assert p.data() == {"ok": 1}
    with pytest.raises(RuntimeError):
        p.error()


@pytest.mark.asyncio
async def test_transport_promise_reject_branch() -> None:
    p = TransportPromise()
    err = ValueError("boom")
    p.reject(err)
    assert p.isRejected() is True
    assert p.error() is err
    with pytest.raises(RuntimeError):
        p.data()


@pytest.mark.asyncio
async def test_await_promise_timeout() -> None:
    p = TransportPromise()
    with pytest.raises(TimeoutError):
        await await_promise(p, timeout_ms=5)


@pytest.mark.asyncio
async def test_timeout_passthrough_and_conversion() -> None:
    ap = AwaitablePromise()
    assert timeout(ap, 0) is ap
    ap.fulfill(7)
    assert await timeout(ap, 0) == 7

    p = TransportPromise()
    wrapped = timeout(p, 0)
    assert isinstance(wrapped, AwaitablePromise)
    p.fulfill("x")
    assert await wrapped == "x"


@pytest.mark.asyncio
async def test_sleep_and_negative_sleep() -> None:
    with pytest.raises(ValueError):
        sleep(-1)
    assert await sleep(1) is None


@pytest.mark.asyncio
async def test_all_success_and_empty() -> None:
    p1, p2 = TransportPromise(), TransportPromise()
    out = all([p1, p2])
    p1.fulfill(1)
    p2.fulfill(2)
    assert await out == [1, 2]
    assert await all([]) == []


@pytest.mark.asyncio
async def test_all_reject_cancels_call_promises() -> None:
    p_bad = TransportPromise()
    p_call = CallPromise()
    out = all([p_bad, p_call])
    p_bad.reject(RuntimeError("nope"))

    with pytest.raises(RuntimeError):
        await out
    assert p_call.isRejected() is True
    assert isinstance(p_call.error(), CallCancelledError)


@pytest.mark.asyncio
async def test_all_settled_any_and_race() -> None:
    ok = TransportPromise()
    bad = TransportPromise()
    settled = all_settled([ok, bad])
    ok.fulfill("ok")
    bad.reject(ValueError("bad"))
    rows = await settled
    assert [r.status for r in rows] == ["fulfilled", "rejected"]
    assert rows[0].value == "ok"
    assert isinstance(rows[1].reason, ValueError)
    assert await all_settled([]) == []

    with pytest.raises(AggregateAsyncError) as agg_empty:
        await any([])
    assert str(agg_empty.value) == "no promises"

    a1, a2 = TransportPromise(), TransportPromise()
    got = any([a1, a2])
    a1.reject(RuntimeError("e1"))
    a2.fulfill("winner")
    assert await got == "winner"

    r1, r2 = TransportPromise(), TransportPromise()
    raced = race([r1, r2])
    r1.fulfill("first")
    r2.fulfill("second")
    assert await raced in {"first", "second"}

    with pytest.raises(AsyncError):
        await race([])

    rr1, rr2 = TransportPromise(), TransportPromise()
    raced_reject = race([rr1, rr2])
    rr1.reject(ValueError("winner error"))
    with pytest.raises(ValueError):
        await raced_reject


def test_error_types_store_contract_fields() -> None:
    err = RejectError("code_1", "message", {"m": 1})
    assert err.code == "code_1"
    assert err.meta == {"m": 1}
