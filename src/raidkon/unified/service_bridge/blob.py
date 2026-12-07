from __future__ import annotations


class Blob:
    FORMAT_RAW = 1
    FORMAT_BIN = 2

    def __init__(self, payload: bytes | str, format: int = FORMAT_RAW) -> None:
        self._payload = payload
        self._format = format

    def format(self) -> int:
        return self._format

    def bytes(self) -> bytes | str:
        return self._payload
