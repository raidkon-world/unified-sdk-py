from __future__ import annotations

from dataclasses import dataclass

from .enums import ExecuteMode
from .process import ExecuteProcess


@dataclass(slots=True)
class ExecuteResponse:
    exit_code: int = 1
    stdout: str = ""
    stderr: str = ""
    process: ExecuteProcess | None = None
    mode: ExecuteMode = ExecuteMode.Shell

    def getExitCode(self) -> int:
        return self.exit_code

    def getStdout(self) -> str:
        return self.stdout

    def getStderr(self) -> str:
        return self.stderr

    def getProcess(self) -> ExecuteProcess | None:
        return self.process

    def getMode(self) -> ExecuteMode:
        return self.mode

    def isSuccess(self) -> bool:
        return self.exit_code == 0

    def hasProcessControl(self) -> bool:
        return self.process is not None
