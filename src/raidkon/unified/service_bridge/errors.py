from __future__ import annotations

from typing import Any


class ServiceBridgeError(Exception):
    pass


class SocketError(ServiceBridgeError):
    pass


class ProtocolError(ServiceBridgeError):
    pass


class CallRejectedError(ServiceBridgeError):
    def __init__(self, code: str | int, message: str, meta: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.meta = meta or {}
