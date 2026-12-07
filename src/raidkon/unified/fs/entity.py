from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass

from raidkon.unified.stream import StreamInterface

from .options import DirOption, EntitiesOption, HashOption, OpenOption, ReadOption, WriteOption
from . import dispatch as fs_dispatch


@dataclass(slots=True)
class EntityInfo:
    _path: "Path"
    _raw: object

    def getPath(self) -> "Path":
        return self._path

    def _call(self, name: str, default=None):
        target = getattr(self._raw, name, None)
        if callable(target):
            return target()
        return default

    def exists(self) -> bool:
        return bool(self._call("exists", False))

    def isFile(self) -> bool:
        return bool(self._call("isFile", False))

    def isDir(self) -> bool:
        return bool(self._call("isDir", False))

    def isLink(self) -> bool:
        return bool(self._call("isLink", False))

    def isReadable(self) -> bool:
        return self.exists()

    def isWritable(self) -> bool:
        return self.exists()

    def isExecutable(self) -> bool:
        return False

    def getSize(self) -> int | None:
        fn = getattr(self._raw, "getSize", None)
        return fn() if callable(fn) else None

    def getType(self):
        fn = getattr(self._raw, "getType", None)
        return fn() if callable(fn) else None

    def getStat(self):
        fn = getattr(self._raw, "getStat", None)
        return fn() if callable(fn) else None

    def getLstat(self):
        fn = getattr(self._raw, "getLstat", None)
        return fn() if callable(fn) else None


class Entity:
    def __init__(self, path: "Path") -> None:
        self._path = path

    def toString(self) -> str:
        return self._path.getNormalize(True)

    def __str__(self) -> str:
        return self.toString()

    def getPath(self) -> "Path":
        return self._path

    def getInfo(self) -> EntityInfo:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        return EntityInfo(self._path, backend.getInfo(stream_path))

    def getContent(self, option: ReadOption | None = None) -> str | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        return backend.getContent(stream_path, option)

    def putContent(self, data: str, option: WriteOption | None = None) -> int | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        return backend.putContent(stream_path, data, option)

    def open(self, mode: str, option: OpenOption | None = None) -> StreamInterface | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        return backend.open(stream_path, mode, option)

    def exists(self) -> bool:
        return self.getInfo().exists()

    def isFile(self) -> bool:
        return self.getInfo().isFile()

    def isDir(self) -> bool:
        return self.getInfo().isDir()

    def isLink(self) -> bool:
        return self.getInfo().isLink()

    def isReadable(self) -> bool:
        return self.getInfo().isReadable()

    def isWritable(self) -> bool:
        return self.getInfo().isWritable()

    def isExecutable(self) -> bool:
        return self.getInfo().isExecutable()

    def hash(self, algorithm: str, option: HashOption | None = None) -> str | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        value = backend.hash(stream_path, algorithm, option)
        if value is not None:
            return value
        content = self.getContent()
        if content is None:
            return None
        h = hashlib.new(algorithm)
        h.update(content.encode())
        return h.hexdigest()

    def setChmod(self, permissions: int) -> bool | None:
        try:
            os.chmod(self._path.getNormalize(True), permissions)
            return True
        except OSError:
            return None

    def setChown(self, user: int | str) -> bool | None:
        return None

    def setChgrp(self, group: int | str) -> bool | None:
        return None

    def touch(self, mtime: int | None = None, atime: int | None = None) -> bool | None:
        try:
            os.utime(self._path.getNormalize(True), (atime or 0, mtime or 0))
            return True
        except OSError:
            return None

    def unlink(self, context: StreamInterface | None = None) -> bool | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        return backend.unlink(stream_path, context)

    def mkdir(self, option: DirOption | None = None) -> bool | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        return backend.mkdir(stream_path, option)

    def rmdir(self, context: StreamInterface | None = None) -> bool | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        return backend.rmdir(stream_path, context)

    def renameTo(self, destination: "Entity", context: StreamInterface | None = None) -> bool | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        _, dst_path = fs_dispatch.resolve(destination.getPath().getNormalize(True))
        return backend.renameTo(stream_path, dst_path, context)

    def copyTo(self, destination: "Entity", context: StreamInterface | None = None) -> bool | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        _, dst_path = fs_dispatch.resolve(destination.getPath().getNormalize(True))
        return backend.copyTo(stream_path, dst_path, context)

    def linkTo(self, link: "Entity", context: StreamInterface | None = None) -> bool | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        _, dst_path = fs_dispatch.resolve(link.getPath().getNormalize(True))
        return backend.linkTo(stream_path, dst_path, context)

    def symlinkTo(self, target: str) -> bool | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        return backend.symlinkTo(stream_path, target)

    def realpath(self) -> str | None:
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        return backend.realpath(stream_path)

    def children(self, option: EntitiesOption | None = None) -> list["Entity"]:
        opt = option or EntitiesOption()
        out: list[Entity] = []
        backend, stream_path = fs_dispatch.resolve(self._path.getNormalize(True))
        for child in backend.entities(stream_path):
            if opt.skipDotDirs and os.path.basename(child).startswith("."):
                continue
            out.append(Entity(self._path.of(child)))
            if opt.recursive and os.path.isdir(child):
                out.extend(Entity(self._path.of(child)).children(option))
        return out


from .path import Path  # noqa: E402
