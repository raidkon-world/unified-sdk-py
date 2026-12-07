from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from .enums import CryptoMethod, LockOperation


class StreamInterface(ABC):
    @abstractmethod
    async def read(self, length: int) -> bytes: ...

    @abstractmethod
    async def write(self, data: bytes) -> int: ...

    @abstractmethod
    def close(self) -> None: ...

    @abstractmethod
    def isClosed(self) -> bool: ...

    @abstractmethod
    def eof(self) -> bool: ...

    def getUri(self) -> str | None:
        return None

    def flush(self) -> None:
        return

    def seek(self, offset: int, whence: int = 0) -> int:
        return -1

    def tell(self) -> int:
        return 0

    def getStat(self) -> dict[str, Any] | None:
        return None

    def isReadable(self) -> bool:
        return not self.isClosed()

    def isWritable(self) -> bool:
        return not self.isClosed()

    def isSeekable(self) -> bool:
        return False

    def isBinary(self) -> bool:
        return True

    def isTimedOut(self) -> bool:
        return False

    def isBlocking(self) -> bool:
        return True

    def getUnreadBytes(self) -> int:
        return 0

    def isReadableForSelect(self) -> bool:
        return self.isReadable()

    def isWritableForSelect(self) -> bool:
        return self.isWritable()

    def isExceptForSelect(self) -> bool:
        return False

    def setBlocking(self, blocking: bool) -> None:
        return

    def setReadTimeout(self, seconds: int, microseconds: int = 0) -> None:
        return

    def setChunkSize(self, size: int) -> None:
        return

    def setReadBuffer(self, size: int) -> None:
        return

    def setWriteBuffer(self, size: int) -> None:
        return

    def getReadTimeoutSeconds(self) -> int:
        return 0

    def getReadTimeoutMicroseconds(self) -> int:
        return 0

    def getChunkSize(self) -> int:
        return 8192

    def getReadBuffer(self) -> int:
        return 0

    def getWriteBuffer(self) -> int:
        return 0

    def supportsLock(self) -> bool:
        return False

    def lock(self, operation: LockOperation) -> bool:
        return False

    def unlock(self) -> bool:
        return False

    def isTty(self) -> bool:
        return False

    def isLocal(self) -> bool:
        return True


class SocketStreamInterface(StreamInterface):
    def getCryptoMeta(self) -> dict[str, Any] | None:
        return None

    def isCryptoEnabled(self) -> bool:
        return False

    def enableCrypto(self, enable: bool, method: CryptoMethod | None = None) -> bool:
        return False
