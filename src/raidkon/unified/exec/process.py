from __future__ import annotations

import asyncio
from dataclasses import dataclass

from raidkon.unified.stream import StreamInterface

from .enums import ProcessState


@dataclass(slots=True)
class ProcessHandle:
    registry_key: int
    valid: bool = True

    def isValid(self) -> bool:
        return self.valid

    def getRegistryKey(self) -> int:
        return self.registry_key


@dataclass(slots=True)
class ProcessStatus:
    state: ProcessState
    pid: int
    exitCode: int = 0
    termSignal: int = 0
    stopSignal: int = 0
    command: str = ""

    def isRunning(self) -> bool:
        return self.state == ProcessState.Running


class ProcessPipes:
    def __init__(self) -> None:
        self._stdin: StreamInterface | None = None
        self._stdout: StreamInterface | None = None
        self._stderr: StreamInterface | None = None

    def setStdin(self, stream: StreamInterface) -> None:
        self._stdin = stream

    def setStdout(self, stream: StreamInterface) -> None:
        self._stdout = stream

    def setStderr(self, stream: StreamInterface) -> None:
        self._stderr = stream

    def getStdin(self) -> StreamInterface | None:
        return self._stdin

    def getStdout(self) -> StreamInterface | None:
        return self._stdout

    def getStderr(self) -> StreamInterface | None:
        return self._stderr

    def hasStdin(self) -> bool:
        return self._stdin is not None

    def hasStdout(self) -> bool:
        return self._stdout is not None

    def hasStderr(self) -> bool:
        return self._stderr is not None

    def getPrimaryStream(self) -> StreamInterface | None:
        return self._stdout or self._stdin


class ExecuteProcess:
    def __init__(self, process: asyncio.subprocess.Process, command: str) -> None:
        self._process = process
        self._handle = ProcessHandle(registry_key=id(process))
        self._pipes = ProcessPipes()
        self._command = command
        if process.stdout is not None:
            self._pipes.setStdout(_ReaderStream(process.stdout, "proc://stdout"))
        if process.stderr is not None:
            self._pipes.setStderr(_ReaderStream(process.stderr, "proc://stderr"))
        if process.stdin is not None:
            self._pipes.setStdin(_WriterStream(process.stdin, "proc://stdin"))

    def getHandle(self) -> ProcessHandle:
        return self._handle

    def getPipes(self) -> ProcessPipes | None:
        return self._pipes

    def getPrimaryStream(self) -> StreamInterface | None:
        return self._pipes.getPrimaryStream()

    def isRunning(self) -> bool:
        return self._process.returncode is None

    def getStatus(self) -> ProcessStatus:
        code = self._process.returncode
        if code is None:
            return ProcessStatus(ProcessState.Running, pid=self._process.pid, command=self._command)
        state = ProcessState.Exited if code >= 0 else ProcessState.Signaled
        return ProcessStatus(
            state=state,
            pid=self._process.pid,
            exitCode=max(code, 0),
            termSignal=abs(code) if code < 0 else 0,
            command=self._command,
        )

    def kill(self, signal: int = 15) -> bool:
        if not self.isRunning():
            return False
        self._process.send_signal(signal)
        return True

    async def close_async(self) -> int:
        if self._process.stdin:
            self._process.stdin.close()
        return await self._process.wait()

    def close(self) -> int:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.close_async())
        if loop.is_running():
            raise RuntimeError("close() must be awaited in running loop; use close_async()")
        return asyncio.run(self.close_async())


class _WriterStream(StreamInterface):
    def __init__(self, writer: asyncio.StreamWriter, uri: str) -> None:
        self._writer = writer
        self._closed = False
        self._uri = uri

    async def read(self, length: int) -> bytes:
        return b""

    async def write(self, data: bytes) -> int:
        if self._closed:
            return 0
        self._writer.write(data)
        await self._writer.drain()
        return len(data)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._writer.close()

    def isClosed(self) -> bool:
        return self._closed

    def eof(self) -> bool:
        return self._closed

    def getUri(self) -> str | None:
        return self._uri


class _ReaderStream(StreamInterface):
    def __init__(self, reader: asyncio.StreamReader, uri: str) -> None:
        self._reader = reader
        self._uri = uri
        self._closed = False

    async def read(self, length: int) -> bytes:
        if self._closed:
            return b""
        return await self._reader.read(length if length > 0 else -1)

    async def write(self, data: bytes) -> int:
        return 0

    def close(self) -> None:
        self._closed = True

    def isClosed(self) -> bool:
        return self._closed

    def eof(self) -> bool:
        return self._reader.at_eof()

    def getUri(self) -> str | None:
        return self._uri
