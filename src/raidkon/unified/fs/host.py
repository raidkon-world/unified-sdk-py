from __future__ import annotations

import asyncio
import hashlib
import os
import pathlib
import shutil
import stat
import time
from dataclasses import dataclass
from typing import Iterator

from raidkon.unified.stream import StreamInterface

from .backend import Fs
from .options import DirOption, HashOption, OpenOption, PathType, ReadOption, WriteOption


class LocalFileStream(StreamInterface):
    def __init__(self, fp, uri: str) -> None:
        self._fp = fp
        self._uri = uri
        self._closed = False

    async def read(self, length: int) -> bytes:
        if self._closed:
            return b""
        n = length if length > 0 else -1
        return await asyncio.to_thread(self._fp.read, n)

    async def write(self, data: bytes) -> int:
        if self._closed or not data:
            return 0
        written = await asyncio.to_thread(self._fp.write, data)
        await asyncio.to_thread(self._fp.flush)
        return written

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._fp.close()

    def isClosed(self) -> bool:
        return self._closed

    def eof(self) -> bool:
        return False

    def getUri(self) -> str | None:
        return self._uri

    def isSeekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = 0) -> int:
        self._fp.seek(offset, whence)
        return self._fp.tell()

    def tell(self) -> int:
        return self._fp.tell()


@dataclass(slots=True)
class HostEntityInfo:
    path: str
    st: os.stat_result | None
    lst: os.stat_result | None

    def exists(self) -> bool:
        return self.st is not None or self.lst is not None

    def isFile(self) -> bool:
        return self.st is not None and stat.S_ISREG(self.st.st_mode)

    def isDir(self) -> bool:
        return self.st is not None and stat.S_ISDIR(self.st.st_mode)

    def isLink(self) -> bool:
        return self.lst is not None and stat.S_ISLNK(self.lst.st_mode)

    def getSize(self) -> int | None:
        return self.st.st_size if self.st is not None else None

    def getType(self) -> PathType | None:
        if self.st is None:
            return None
        mode = self.st.st_mode
        if stat.S_ISREG(mode):
            return PathType.File
        if stat.S_ISDIR(mode):
            return PathType.Dir
        if stat.S_ISLNK(mode):
            return PathType.Link
        if stat.S_ISFIFO(mode):
            return PathType.Fifo
        if stat.S_ISCHR(mode):
            return PathType.Char
        if stat.S_ISBLK(mode):
            return PathType.Block
        if stat.S_ISSOCK(mode):
            return PathType.Socket
        return PathType.Unknown

    def getStat(self) -> os.stat_result | None:
        return self.st

    def getLstat(self) -> os.stat_result | None:
        return self.lst


class HostFs(Fs):
    def __init__(self, root: str = "/") -> None:
        self._root = pathlib.Path(root).resolve().as_posix()

    def getRootDir(self) -> str:
        return self._root

    def _to_real(self, path: str) -> pathlib.Path:
        raw = path
        if raw.startswith("file://"):
            raw = raw[len("file://") :]
        return pathlib.Path(raw)

    def isOwn(self, path: str) -> bool:
        p = self._to_real(path).as_posix()
        return p.startswith(self._root) or self._root == "/"

    def entities(self, path: str) -> Iterator[str]:
        p = self._to_real(path)
        if not p.is_dir():
            return iter(())
        return (x.as_posix() for x in p.iterdir())

    def getInfo(self, path: str) -> HostEntityInfo:
        p = self._to_real(path)
        st = None
        lst = None
        try:
            st = p.stat()
        except OSError:
            pass
        try:
            lst = p.lstat()
        except OSError:
            pass
        return HostEntityInfo(path=p.as_posix(), st=st, lst=lst)

    def getContent(self, path: str, option: ReadOption | None = None) -> str | None:
        p = self._to_real(path)
        if not p.exists() or not p.is_file():
            return None
        text = p.read_text()
        if option is None:
            return text
        start = option.offset if option.offset > 0 else 0
        if option.length is None:
            return text[start:]
        return text[start : start + option.length]

    def putContent(self, path: str, data: str, option: WriteOption | None = None) -> int | None:
        p = self._to_real(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if option and option.mode.name == "Append" else "w"
        with p.open(mode, encoding="utf-8") as fp:
            return fp.write(data)

    def open(self, path: str, mode: str, option: OpenOption | None = None) -> StreamInterface | None:
        p = self._to_real(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            fp = p.open(mode + "b")
            return LocalFileStream(fp, p.as_posix())
        except OSError:
            return None

    def hash(self, path: str, algorithm: str, option: HashOption | None = None) -> str | None:
        p = self._to_real(path)
        if not p.exists() or not p.is_file():
            return None
        h = hashlib.new(algorithm)
        content = p.read_bytes()
        start = option.offset if option else 0
        if option and option.length is not None:
            content = content[start : start + option.length]
        else:
            content = content[start:]
        h.update(content)
        return h.hexdigest()

    def unlink(self, path: str, context: StreamInterface | None = None) -> bool | None:
        try:
            self._to_real(path).unlink()
            return True
        except OSError:
            return None

    def mkdir(self, path: str, option: DirOption | None = None) -> bool | None:
        opt = option or DirOption()
        try:
            self._to_real(path).mkdir(mode=opt.mode, parents=opt.recursive, exist_ok=True)
            return True
        except OSError:
            return None

    def rmdir(self, path: str, context: StreamInterface | None = None) -> bool | None:
        try:
            self._to_real(path).rmdir()
            return True
        except OSError:
            return None

    def renameTo(
        self, path: str, destination: str, context: StreamInterface | None = None
    ) -> bool | None:
        try:
            self._to_real(path).rename(self._to_real(destination))
            return True
        except OSError:
            return None

    def copyTo(
        self, path: str, destination: str, context: StreamInterface | None = None
    ) -> bool | None:
        src = self._to_real(path)
        dst = self._to_real(destination)
        try:
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            return True
        except OSError:
            return None

    def linkTo(self, path: str, link: str, context: StreamInterface | None = None) -> bool | None:
        try:
            os.link(self._to_real(path), self._to_real(link))
            return True
        except OSError:
            return None

    def symlinkTo(self, path: str, target: str) -> bool | None:
        try:
            os.symlink(target, self._to_real(path))
            return True
        except OSError:
            return None

    def realpath(self, path: str) -> str | None:
        p = self._to_real(path)
        try:
            return p.resolve().as_posix()
        except OSError:
            return None

    def setChmod(self, path: str, permissions: int) -> bool | None:
        try:
            os.chmod(self._to_real(path), permissions)
            return True
        except OSError:
            return None

    def setChown(self, path: str, user: int | str) -> bool | None:
        if not isinstance(user, int):
            return False
        try:
            os.chown(self._to_real(path), user, -1)
            return True
        except OSError:
            return None

    def setChgrp(self, path: str, group: int | str) -> bool | None:
        if not isinstance(group, int):
            return False
        try:
            os.chown(self._to_real(path), -1, group)
            return True
        except OSError:
            return None

    def touch(self, path: str, mtime: int | None = None, atime: int | None = None) -> bool | None:
        p = self._to_real(path)
        try:
            if not p.exists():
                p.parent.mkdir(parents=True, exist_ok=True)
                p.touch()
            times = (atime if atime is not None else time.time(), mtime if mtime is not None else time.time())
            os.utime(p, times)
            return True
        except OSError:
            return None

    def isUpload(self, path: str) -> bool:
        return False

    def moveUpload(self, from_: str, to: str) -> bool:
        return False

    def diskFreeSpace(self, path: str | None = None) -> int | float | bool:
        try:
            target = self._to_real(path) if path else pathlib.Path(self._root)
            usage = shutil.disk_usage(target)
            return float(usage.free)
        except OSError:
            return False

    def diskTotalSpace(self, path: str | None = None) -> int | float | bool:
        try:
            target = self._to_real(path) if path else pathlib.Path(self._root)
            usage = shutil.disk_usage(target)
            return float(usage.total)
        except OSError:
            return False

    def isBuffering(self) -> bool:
        return False

    def startBuffering(self) -> None:
        return

    def stopBuffering(self) -> None:
        return

    def initRegistryFiles(self, registry: object) -> None:
        raise RuntimeError("HostFs does not support initRegistryFiles")
