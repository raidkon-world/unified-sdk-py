from __future__ import annotations

from dataclasses import dataclass

from raidkon.unified.fs.options import PathType

from .resolver import ResolvedEntry


@dataclass(slots=True)
class UfsrEntityInfo:
    path: str
    entry: ResolvedEntry
    symlink_target: str | None
    writable: bool

    def exists(self) -> bool:
        return True

    def isFile(self) -> bool:
        return self.entry.is_file()

    def isDir(self) -> bool:
        return self.entry.is_dir()

    def isLink(self) -> bool:
        return self.entry.is_symlink()

    def isReadable(self) -> bool:
        return True

    def isWritable(self) -> bool:
        return self.writable

    def isExecutable(self) -> bool:
        return (self.entry.mode & 0o111) != 0

    def getSize(self) -> int | None:
        return 0 if self.entry.is_dir() else self.entry.size

    def getType(self) -> PathType | None:
        if self.entry.is_dir():
            return PathType.Dir
        if self.entry.is_symlink():
            return PathType.Link
        if self.entry.is_file():
            return PathType.File
        return PathType.Unknown

    def getStat(self) -> dict | None:
        mode = self.entry.mode
        if self.entry.is_dir():
            mode |= 0o040000
        elif self.entry.is_symlink():
            mode |= 0o120000
        else:
            mode |= 0o100000
        return {
            "mode": mode,
            "uid": self.entry.uid,
            "gid": self.entry.gid,
            "size": self.entry.size,
            "atime": self.entry.atime,
            "mtime": self.entry.mtime,
            "ctime": self.entry.ctime,
            "ino": self.entry.child_offset,
        }

    def getLstat(self) -> dict | None:
        return self.getStat()
