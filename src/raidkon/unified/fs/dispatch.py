from __future__ import annotations

from raidkon.unified.stream import StreamInterface

from .backend import Fs
from .options import DirOption, HashOption, OpenOption, ReadOption, WriteOption
from .registry import alias_registry, fs_registry


def resolve(present_path: str) -> tuple[Fs, str]:
    stream_path = alias_registry.resolve(present_path)
    backend = fs_registry.resolve(stream_path)
    return backend, stream_path


def get_content(present_path: str, option: ReadOption | None = None) -> str | None:
    backend, stream_path = resolve(present_path)
    return backend.getContent(stream_path, option)


def put_content(present_path: str, data: str, option: WriteOption | None = None) -> int | None:
    backend, stream_path = resolve(present_path)
    return backend.putContent(stream_path, data, option)


def open_stream(
    present_path: str, mode: str, option: OpenOption | None = None
) -> StreamInterface | None:
    backend, stream_path = resolve(present_path)
    return backend.open(stream_path, mode, option)


def get_info(present_path: str):
    backend, stream_path = resolve(present_path)
    return backend.getInfo(stream_path)


def hash_path(present_path: str, algorithm: str, option: HashOption | None = None) -> str | None:
    backend, stream_path = resolve(present_path)
    return backend.hash(stream_path, algorithm, option)


def unlink(present_path: str, context: StreamInterface | None = None) -> bool | None:
    backend, stream_path = resolve(present_path)
    return backend.unlink(stream_path, context)


def mkdir(present_path: str, option: DirOption | None = None) -> bool | None:
    backend, stream_path = resolve(present_path)
    return backend.mkdir(stream_path, option)


def entities(present_path: str):
    backend, stream_path = resolve(present_path)
    return backend.entities(stream_path)
