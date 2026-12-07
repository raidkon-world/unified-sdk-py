from __future__ import annotations

import os
import posixpath
import urllib.parse
from dataclasses import dataclass

from .entity import Entity
from .options import EntitiesOption, ReadOption, WriteOption


def _normalize(path: str) -> str:
    if not path:
        return "/"
    out = posixpath.normpath(path)
    if not out.startswith("/"):
        out = "/" + out
    return out


@dataclass(slots=True)
class PathInfo:
    path: "Path"

    def getPath(self) -> "Path":
        return self.path

    def isAbsolute(self) -> bool:
        return self.path.getPath().startswith("/")

    def getDirname(self, levels: int = 1) -> str | None:
        raw = self.path.getPath()
        for _ in range(max(levels, 1)):
            raw = posixpath.dirname(raw)
        return raw or "/"

    def getBasename(self) -> str | None:
        return posixpath.basename(self.path.getPath())

    def getExtension(self) -> str | None:
        base = self.getBasename() or ""
        if "." not in base:
            return None
        return base.rsplit(".", 1)[1]

    def getFilename(self) -> str | None:
        base = self.getBasename() or ""
        if "." not in base:
            return base
        return base.rsplit(".", 1)[0]

    def _url(self):
        return urllib.parse.urlparse(self.path.getPath())

    def getScheme(self) -> str | None:
        return self._url().scheme or None

    def getHost(self) -> str | None:
        return self._url().hostname

    def getPort(self) -> int | None:
        return self._url().port

    def getUser(self) -> str | None:
        return self._url().username

    def getPassword(self) -> str | None:
        return self._url().password


class Path:
    def __init__(self, path: str) -> None:
        self._path = path

    @classmethod
    def of(cls, path: str) -> "Path":
        return cls(path)

    @staticmethod
    def normalize(path: str) -> str:
        return _normalize(path)

    @staticmethod
    def absolute(path: str) -> str:
        if path.startswith("/"):
            return _normalize(path)
        return _normalize(os.path.join(os.getcwd(), path))

    def toString(self) -> str:
        return self.getNormalize(True)

    def __str__(self) -> str:
        return self.toString()

    def getPath(self) -> str:
        return self._path

    def setPath(self, path: str) -> "Path":
        self._path = path
        return self

    def toNormalize(self) -> "Path":
        self._path = self.getNormalize()
        return self

    def getNormalize(self, absolute: bool = False) -> str:
        return self.absolute(self._path) if absolute else self.normalize(self._path)

    def getInfo(self) -> PathInfo:
        return PathInfo(self)

    def dirname(self, levels: int = 1) -> "Path":
        return Path.of(self.getInfo().getDirname(levels) or "/")

    def entity(self) -> Entity:
        return Entity(self)

    def entities(self, option: EntitiesOption | None = None) -> list[Entity]:
        return self.entity().children(option)

    def iterator(self, option: EntitiesOption | None = None):
        for e in self.entities(option):
            yield e

    def getContent(self, option: ReadOption | None = None) -> str | None:
        return self.entity().getContent(option)

    def putContent(self, data: str, option: WriteOption | None = None) -> int | None:
        return self.entity().putContent(data, option)
