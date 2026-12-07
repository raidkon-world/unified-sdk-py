from __future__ import annotations

import mmap
import os
from typing import BinaryIO


class Image:
    def __init__(self, path: str, writable: bool = False) -> None:
        self._path = path
        self._writable = writable
        flags = os.O_RDWR | os.O_CREAT if writable else os.O_RDONLY
        self._fd = os.open(path, flags)
        self._mm: mmap.mmap | None = None
        self._refresh_map()

    def path(self) -> str:
        return self._path

    def _refresh_map(self) -> None:
        size = max(os.fstat(self._fd).st_size, 1)
        if self._mm is not None:
            self._mm.close()
        prot = mmap.PROT_READ | (mmap.PROT_WRITE if self._writable else 0)
        self._mm = mmap.mmap(self._fd, size, access=mmap.ACCESS_WRITE if self._writable else mmap.ACCESS_READ)

    def read(self, offset: int, length: int) -> bytes:
        if length <= 0:
            return b""
        mm = self._mm
        assert mm is not None
        if offset + length > len(mm):
            length = max(0, len(mm) - offset)
        return bytes(mm[offset : offset + length])

    def write(self, offset: int, data: bytes) -> None:
        if not self._writable:
            raise RuntimeError("image is read-only")
        mm = self._mm
        assert mm is not None
        end = offset + len(data)
        if end > len(mm):
            self.truncate(end)
            mm = self._mm
            assert mm is not None
        mm[offset:end] = data

    def size(self) -> int:
        return os.fstat(self._fd).st_size

    def refresh_size(self) -> int:
        if self._mm is not None:
            self._mm.close()
            self._mm = None
        self._refresh_map()
        return self.size()

    def truncate(self, size: int) -> None:
        if not self._writable:
            raise RuntimeError("image is read-only")
        os.ftruncate(self._fd, size)
        self.refresh_size()

    def sync(self) -> None:
        if self._mm is not None:
            self._mm.flush()
        os.fsync(self._fd)

    def flock(self, operation: int) -> bool:
        try:
            import fcntl

            fcntl.flock(self._fd, operation)
            return True
        except OSError:
            return False

    def close(self) -> None:
        if self._mm is not None:
            self._mm.close()
            self._mm = None
        os.close(self._fd)

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass
