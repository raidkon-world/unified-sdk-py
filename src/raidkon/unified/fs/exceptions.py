from __future__ import annotations


class FsError(Exception):
    pass


class NotFoundError(FsError):
    pass


class NotReadableError(FsError):
    pass


class NotWritableError(FsError):
    pass


class ReadError(FsError):
    pass


class WriteError(FsError):
    pass


class OpenError(FsError):
    pass


class AlreadyExistsError(FsError):
    pass


class HashError(FsError):
    pass


class OperationError(FsError):
    pass


class PermissionError(FsError):
    pass


class FsNodeTypeError(FsError):
    pass


class SymlinkError(FsError):
    pass


class StatError(FsError):
    pass
