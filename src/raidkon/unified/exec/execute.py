from __future__ import annotations

import asyncio
import os
import shlex
from dataclasses import dataclass

from .enums import ExecuteMode, SchedulerPriority
from .exceptions import CommandError, TimeoutError
from .process import ExecuteProcess
from .registry import ExecuteRegisterResult, registries
from .response import ExecuteResponse


@dataclass(slots=True, frozen=True)
class ExecuteSpec:
    raw: str
    argv: list[str] | None
    shell: str
    isPipeline: bool
    isCompound: bool


class ExecuteSpecCompiler:
    @staticmethod
    def fromString(raw: str) -> ExecuteSpec:
        text = raw.strip()
        if not text:
            raise CommandError("empty command")
        return ExecuteSpec(
            raw=text,
            argv=None,
            shell=text,
            isPipeline="|" in text,
            isCompound=any(token in text for token in ("&&", "||", ";")),
        )

    @staticmethod
    def fromArgv(argv: list[str]) -> ExecuteSpec:
        if not argv:
            raise CommandError("argv must not be empty")
        shell = shlex.join(argv)
        return ExecuteSpec(raw=shell, argv=list(argv), shell=shell, isPipeline=False, isCompound=False)


@dataclass(slots=True)
class Option:
    mode: ExecuteMode = ExecuteMode.Shell
    stdoutPrint: bool = False
    stderrPrint: bool = False
    captureStdout: bool = True
    captureStderr: bool = False
    controlExecute: bool = False
    stdinPipe: bool = False
    wait: bool = True
    mergeStderrToStdout: bool = False
    cwd: str | None = None
    env: dict[str, str] | None = None
    timeoutSeconds: int | None = None
    priority: SchedulerPriority | None = None


class Execute:
    _last_response: ExecuteResponse | None = None
    _process: ExecuteProcess | None = None

    def __init__(self, option: Option | None = None) -> None:
        self._option = option or Option()
        self._spec: ExecuteSpec | None = None
        self._last_response: ExecuteResponse | None = None
        self._process: ExecuteProcess | None = None

    @classmethod
    def of(cls, spec: ExecuteSpec, option: Option | None = None) -> "Execute":
        obj = cls(option)
        obj.setSpec(spec)
        return obj

    @classmethod
    def with_(cls, option: Option | None = None) -> "Execute":
        return cls(option)

    @classmethod
    def run(cls, spec: ExecuteSpec, option: Option | None = None) -> ExecuteResponse:
        return cls.of(spec, option).execute()

    @staticmethod
    def setHostPriority(priority: SchedulerPriority) -> bool:
        try:
            os.nice(priority.value)
            return True
        except OSError:
            return False

    def setSpec(self, spec: ExecuteSpec) -> "Execute":
        self._spec = spec
        return self

    def getSpec(self) -> ExecuteSpec | None:
        return self._spec

    def execute(self) -> ExecuteResponse:
        return asyncio.run(self.execute_async())

    async def execute_async(self) -> ExecuteResponse:
        if self._spec is None:
            raise CommandError("spec is not set")
        spec = self._spec
        option = self._option

        for registry in registries:
            result = registry.prepareCommand(spec, option)
            if result.captured:
                assert result.response is not None
                self._last_response = result.response
                return result.response
            if result.spec is not None:
                spec = result.spec
            if result.option is not None:
                option = result.option

        stderr_target = asyncio.subprocess.STDOUT if option.mergeStderrToStdout else asyncio.subprocess.PIPE
        stdin_target = asyncio.subprocess.PIPE if option.stdinPipe else None
        stdout_target = asyncio.subprocess.PIPE

        try:
            if option.mode == ExecuteMode.Direct:
                if not spec.argv:
                    raise CommandError("direct mode requires argv")
                proc = await asyncio.create_subprocess_exec(
                    *spec.argv,
                    cwd=option.cwd,
                    env=option.env,
                    stdin=stdin_target,
                    stdout=stdout_target,
                    stderr=stderr_target,
                )
            else:
                proc = await asyncio.create_subprocess_shell(
                    spec.shell,
                    cwd=option.cwd,
                    env=option.env,
                    stdin=stdin_target,
                    stdout=stdout_target,
                    stderr=stderr_target,
                )
        except OSError:
            resp = ExecuteResponse(exit_code=1, mode=option.mode)
            self._last_response = resp
            return resp

        process = ExecuteProcess(proc, spec.raw)
        pipes = process.getPipes()
        if pipes is not None:
            for registry in registries:
                registry.dispatchedCommand(spec, option, pipes)

        if option.controlExecute and not option.wait:
            resp = ExecuteResponse(exit_code=0, mode=option.mode, process=process)
            self._process = process
            self._last_response = resp
            return resp

        try:
            if option.timeoutSeconds and option.timeoutSeconds > 0:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=option.timeoutSeconds
                )
            else:
                stdout, stderr = await proc.communicate()
        except asyncio.TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise TimeoutError("process timeout exceeded") from exc

        out_text = stdout.decode(errors="replace") if stdout and option.captureStdout else ""
        err_text = stderr.decode(errors="replace") if stderr and option.captureStderr else ""
        if option.stdoutPrint and out_text:
            print(out_text, end="")
        if option.stderrPrint and err_text:
            print(err_text, end="")

        resp = ExecuteResponse(
            exit_code=proc.returncode or 0,
            stdout=out_text,
            stderr=err_text,
            mode=option.mode,
        )
        self._last_response = resp
        self._process = process if option.controlExecute else None
        return resp

    def getLastResponse(self) -> ExecuteResponse | None:
        return self._last_response

    def getProcess(self) -> ExecuteProcess | None:
        return self._process
