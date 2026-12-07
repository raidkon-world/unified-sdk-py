from __future__ import annotations

from typing import Callable

from raidkon.unified.stream import StreamInterface


class ContentStream(StreamInterface):
    def __init__(
        self,
        size: int,
        mode: str,
        uri: str,
        read_range: Callable[[int, int], bytes],
        persist: Callable[[bytes], bool] | None = None,
        persist_append: Callable[[bytes], bool] | None = None,
    ) -> None:
        self._size = size
        self._mode = mode
        self._uri = uri
        self._read_range = read_range
        self._persist = persist
        self._persist_append = persist_append
        self._position = 0
        self._write_buffer = b""
        self._closed = False
        self._eof = False
        if self.mode_truncates_on_open(mode):
            self._size = 0
            self._write_buffer = b""

    @staticmethod
    def is_read_only_mode(mode: str) -> bool:
        return "+" not in mode and "w" not in mode and "a" not in mode and "x" not in mode

    @staticmethod
    def mode_truncates_on_open(mode: str) -> bool:
        return "w" in mode and "a" not in mode

    @classmethod
    def read_only(
        cls,
        size: int,
        read_range: Callable[[int, int], bytes],
        mode: str,
        uri: str,
    ) -> "ContentStream":
        return cls(size, mode, uri, read_range)

    async def read(self, length: int) -> bytes:
        if self._closed or self._position >= self._size:
            self._eof = True
            return b""
        n = length if length > 0 else self._size - self._position
        data = self._read_range(self._position, n)
        self._position += len(data)
        if self._position >= self._size:
            self._eof = True
        return data

    async def write(self, data: bytes) -> int:
        if self._closed or not data or self._persist is None:
            return 0
        self._write_buffer += data
        self._size = len(self._write_buffer)
        self._position = self._size
        if self._persist(self._write_buffer):
            return len(data)
        return 0

    def close(self) -> None:
        self._closed = True

    def isClosed(self) -> bool:
        return self._closed

    def eof(self) -> bool:
        return self._eof

    def getUri(self) -> str | None:
        return self._uri

    def isSeekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 0:
            self._position = offset
        elif whence == 1:
            self._position += offset
        elif whence == 2:
            self._position = self._size + offset
        self._position = max(0, min(self._position, self._size))
        return self._position

    def tell(self) -> int:
        return self._position
