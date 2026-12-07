from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterable, Literal


class AsyncError(Exception):
    pass


class TimeoutError(AsyncError):
    pass


class CallCancelledError(AsyncError):
    pass


class RejectError(Exception):
    def __init__(self, code: str, message: str, meta: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.meta = meta or {}


class AggregateAsyncError(AsyncError):
    def __init__(self, errors: list[BaseException], message: str = "all promises rejected") -> None:
        super().__init__(message)
        self.errors = errors


@dataclass(slots=True)
class PromiseSettledResult:
    status: Literal["fulfilled", "rejected"]
    value: Any = None
    reason: BaseException | None = None


class TransportPromise:
    def __init__(self) -> None:
        self._fut: asyncio.Future[Any] | None = None

    def _ensure(self) -> asyncio.Future[Any]:
        if self._fut is None:
            self._fut = asyncio.get_running_loop().create_future()
        return self._fut

    def fulfill(self, value: Any) -> None:
        fut = self._ensure()
        if not fut.done():
            fut.set_result(value)

    def reject(self, err: BaseException) -> None:
        fut = self._ensure()
        if not fut.done():
            fut.set_exception(err)

    def isPending(self) -> bool:
        fut = self._fut
        return fut is None or not fut.done()

    def isFulfilled(self) -> bool:
        fut = self._fut
        return fut is not None and fut.done() and not fut.cancelled() and fut.exception() is None

    def isRejected(self) -> bool:
        fut = self._fut
        return fut is not None and fut.done() and fut.exception() is not None

    def data(self) -> Any:
        fut = self._ensure()
        if not fut.done() or fut.exception() is not None:
            raise RuntimeError("promise is not fulfilled")
        return fut.result()

    def error(self) -> BaseException:
        fut = self._ensure()
        if not fut.done():
            raise RuntimeError("promise is not rejected")
        exc = fut.exception()
        if exc is None:
            raise RuntimeError("promise is not rejected")
        return exc

    # snake_case aliases for Python ergonomics
    def is_pending(self) -> bool:
        return self.isPending()

    def is_fulfilled(self) -> bool:
        return self.isFulfilled()

    def is_rejected(self) -> bool:
        return self.isRejected()


class AwaitablePromise(TransportPromise):
    def __await__(self):
        return await_promise(self).__await__()


class CallPromise(AwaitablePromise):
    def __init__(self) -> None:
        super().__init__()
        self._cancel_cb: Callable[[], None] | None = None

    def set_cancel(self, cancel_cb: Callable[[], None]) -> None:
        self._cancel_cb = cancel_cb

    def cancel(self) -> None:
        if not self.isPending():
            return
        if self._cancel_cb is not None:
            self._cancel_cb()
        if self.isPending():
            self.reject(CallCancelledError("call canceled"))


async def await_promise(promise: TransportPromise, timeout_ms: int | None = None) -> Any:
    fut = promise._ensure()
    ms = timeout_ms or 0
    if ms <= 0:
        return await fut
    try:
        return await asyncio.wait_for(fut, ms / 1000)
    except asyncio.TimeoutError as exc:
        raise TimeoutError(f"timeout after {ms}ms") from exc


def timeout(promise: TransportPromise, timeout_ms: int | None = None) -> AwaitablePromise:
    ms = timeout_ms or 0
    if ms <= 0:
        return promise if isinstance(promise, AwaitablePromise) else _to_awaitable(promise)
    out = AwaitablePromise()

    async def _run() -> None:
        try:
            out.fulfill(await await_promise(promise, ms))
        except BaseException as exc:
            out.reject(exc)

    asyncio.create_task(_run())
    return out


def sleep(ms: int) -> AwaitablePromise:
    if ms < 0:
        raise ValueError("sleep ms must be >= 0")
    out = AwaitablePromise()

    async def _run() -> None:
        await asyncio.sleep(ms / 1000)
        out.fulfill(None)

    asyncio.create_task(_run())
    return out


def all(promises: Iterable[TransportPromise]) -> AwaitablePromise:
    seq = list(promises)
    out = AwaitablePromise()
    if not seq:
        out.fulfill([])
        return out

    async def _run() -> None:
        tasks = [asyncio.create_task(await_promise(p)) for p in seq]
        try:
            out.fulfill(await asyncio.gather(*tasks))
        except BaseException as exc:
            for p in seq:
                if isinstance(p, CallPromise):
                    p.cancel()
            out.reject(exc)

    asyncio.create_task(_run())
    return out


def all_settled(promises: Iterable[TransportPromise]) -> AwaitablePromise:
    seq = list(promises)
    out = AwaitablePromise()
    if not seq:
        out.fulfill([])
        return out

    async def _run() -> None:
        results: list[PromiseSettledResult] = []
        for p in seq:
            try:
                value = await await_promise(p)
                results.append(PromiseSettledResult(status="fulfilled", value=value))
            except BaseException as exc:
                results.append(PromiseSettledResult(status="rejected", reason=exc))
        out.fulfill(results)

    asyncio.create_task(_run())
    return out


def any(promises: Iterable[TransportPromise]) -> AwaitablePromise:
    seq = list(promises)
    out = AwaitablePromise()
    if not seq:
        out.reject(AggregateAsyncError([], "no promises"))
        return out

    async def _run() -> None:
        tasks = [asyncio.create_task(await_promise(p)) for p in seq]
        errors: list[BaseException] = []
        pending = set(tasks)
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                try:
                    value = task.result()
                    for rest in pending:
                        rest.cancel()
                    out.fulfill(value)
                    return
                except BaseException as exc:
                    errors.append(exc)
        out.reject(AggregateAsyncError(errors))

    asyncio.create_task(_run())
    return out


def race(promises: Iterable[TransportPromise]) -> AwaitablePromise:
    seq = list(promises)
    out = AwaitablePromise()
    if not seq:
        out.reject(AsyncError("no promises"))
        return out

    async def _run() -> None:
        tasks = [asyncio.create_task(await_promise(p)) for p in seq]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        winner = next(iter(done))
        try:
            out.fulfill(winner.result())
        except BaseException as exc:
            out.reject(exc)

    asyncio.create_task(_run())
    return out


def _to_awaitable(promise: TransportPromise) -> AwaitablePromise:
    if isinstance(promise, AwaitablePromise):
        return promise
    out = AwaitablePromise()

    async def _run() -> None:
        try:
            out.fulfill(await await_promise(promise))
        except BaseException as exc:
            out.reject(exc)

    asyncio.create_task(_run())
    return out
