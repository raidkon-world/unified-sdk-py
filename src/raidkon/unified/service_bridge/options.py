from __future__ import annotations

from dataclasses import dataclass

from raidkon.unified.stream import StreamInterface

from .errors import SocketError


@dataclass
class ServerOption:
    socket: str | None = None
    stream: StreamInterface | None = None


@dataclass
class ClientOption:
    socket: str | None = None
    stream: StreamInterface | None = None


def validate_server_option(opt: ServerOption) -> None:
    if not opt.socket and opt.stream is None:
        raise SocketError("one of socket or stream is required")


def validate_client_option(opt: ClientOption) -> None:
    if not opt.socket and opt.stream is None:
        raise SocketError("one of socket or stream is required")
