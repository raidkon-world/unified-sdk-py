"""raidkon.unified.async — Promise utilities (Python package name: async_)."""

from .interfaces import CallPromiseInterface, PromiseInterface
from .promise import (
    AggregateAsyncError,
    AsyncError,
    AwaitablePromise,
    CallCancelledError,
    CallPromise,
    PromiseSettledResult,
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

__all__ = [
    "PromiseInterface",
    "CallPromiseInterface",
    "AsyncError",
    "TimeoutError",
    "CallCancelledError",
    "AggregateAsyncError",
    "PromiseSettledResult",
    "AwaitablePromise",
    "CallPromise",
    "RejectError",
    "TransportPromise",
    "await_promise",
    "timeout",
    "sleep",
    "all",
    "all_settled",
    "any",
    "race",
]
