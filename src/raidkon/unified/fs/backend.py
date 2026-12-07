from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterator

from raidkon.unified.stream import StreamInterface

from .options import DirOption, HashOption, OpenOption, ReadOption, WriteOption


class Fs(ABC):
    @abstractmethod
    def getRootDir(self) -> str: ...

    @abstractmethod
    def isOwn(self, path: str) -> bool: ...

    @abstractmethod
    def entities(self, path: str) -> Iterator[str]: ...

    @abstractmethod
    def getInfo(self, path: str) -> "EntityInfo": ...

    @abstractmethod
    def getContent(self, path: str, option: ReadOption | None = None) -> str | None: ...

    @abstractmethod
    def putContent(self, path: str, data: str, option: WriteOption | None = None) -> int | None: ...

    @abstractmethod
    def open(
        self, path: str, mode: str, option: OpenOption | None = None
    ) -> StreamInterface | None: ...

    @abstractmethod
    def hash(
        self, path: str, algorithm: str, option: HashOption | None = None
    ) -> str | None: ...

    @abstractmethod
    def unlink(self, path: str, context: StreamInterface | None = None) -> bool | None: ...

    @abstractmethod
    def mkdir(self, path: str, option: DirOption | None = None) -> bool | None: ...

    @abstractmethod
    def rmdir(self, path: str, context: StreamInterface | None = None) -> bool | None: ...

    @abstractmethod
    def renameTo(
        self, path: str, destination: str, context: StreamInterface | None = None
    ) -> bool | None: ...

    @abstractmethod
    def copyTo(
        self, path: str, destination: str, context: StreamInterface | None = None
    ) -> bool | None: ...

    @abstractmethod
    def linkTo(self, path: str, link: str, context: StreamInterface | None = None) -> bool | None: ...

    @abstractmethod
    def symlinkTo(self, path: str, target: str) -> bool | None: ...

    @abstractmethod
    def realpath(self, path: str) -> str | None: ...

    def clearCache(self, path: str | None = None) -> None:
        return

    def initRegistryFiles(self, registry: object) -> None:
        return


from .entity import EntityInfo  # noqa: E402
