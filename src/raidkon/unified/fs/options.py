from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from raidkon.unified.stream import StreamInterface


class PathMode(Enum):
    Lazy = 0
    LoadFirstCall = 1


class PathType(str, Enum):
    File = "file"
    Dir = "dir"
    Link = "link"
    Fifo = "fifo"
    Char = "char"
    Block = "block"
    Socket = "socket"
    Unknown = "unknown"


class WriteMode(Enum):
    Replace = 0
    Append = 1


class WriteConflictPolicy(Enum):
    Overwrite = 0
    FailIfExists = 1


class CreateParentsPolicy(Enum):
    Skip = 0
    Create = 1


class AtomicWriteStrategy(Enum):
    None_ = 0
    TempAndRename = 1


class RegistryEntryType(Enum):
    File = 0
    Dir = 1


@dataclass(slots=True)
class ReadOption:
    use_include_path: bool = False
    context: StreamInterface | None = None
    offset: int = 0
    length: int | None = None


@dataclass(slots=True)
class WriteOption:
    mode: WriteMode = WriteMode.Replace
    conflict: WriteConflictPolicy = WriteConflictPolicy.Overwrite
    create_parents: CreateParentsPolicy = CreateParentsPolicy.Skip
    atomic: AtomicWriteStrategy = AtomicWriteStrategy.None_
    lock: bool = False
    context: StreamInterface | None = None


@dataclass(slots=True)
class OpenOption:
    use_include_path: bool = False
    context: StreamInterface | None = None


@dataclass(slots=True)
class DirOption:
    recursive: bool = True
    mode: int = 0o777


@dataclass(slots=True)
class HashOption:
    offset: int = 0
    length: int | None = None


@dataclass(slots=True)
class EntitiesOption:
    skipDotDirs: bool = True
    recursive: bool = False
