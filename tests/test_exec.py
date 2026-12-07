from __future__ import annotations

import asyncio
import os
import signal

import pytest

from raidkon.unified.exec import (
    CommandError,
    Execute,
    ExecuteMode,
    ExecuteRegisterResult,
    ExecuteResponse,
    ExecuteSpecCompiler,
    Option,
    ProcessState,
    SchedulerPriority,
    TimeoutError,
    clear_registries,
    register_registry,
)
from raidkon.unified.exec.process import ProcessHandle, ProcessPipes
from raidkon.unified.exec.registry import registries


def test_execute_spec_compiler_and_response_helpers() -> None:
    with pytest.raises(CommandError):
        ExecuteSpecCompiler.fromString("   ")
    spec = ExecuteSpecCompiler.fromString("echo 1 && echo 2 | cat")
    assert spec.isCompound is True
    assert spec.isPipeline is True
    assert spec.argv is None
    spec2 = ExecuteSpecCompiler.fromArgv(["echo", "x"])
    assert spec2.argv == ["echo", "x"]
    with pytest.raises(CommandError):
        ExecuteSpecCompiler.fromArgv([])

    resp = ExecuteResponse(exit_code=0, stdout="a\n\nb\n", stderr="e", mode=ExecuteMode.Direct)
    assert resp.getExitCode() == 0
    assert resp.getStdout() == "a\n\nb\n"
    assert resp.getStderr() == "e"
    assert resp.getStdout().split("\n") == ["a", "", "b", ""]
    assert resp.getProcess() is None
    assert resp.getMode() == ExecuteMode.Direct
    assert resp.isSuccess() is True
    assert resp.hasProcessControl() is False


@pytest.mark.asyncio
async def test_execute_process_and_pipes_runtime() -> None:
    proc = await asyncio.create_subprocess_shell(
        "cat",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    ep = Execute.of(ExecuteSpecCompiler.fromString("cat"), Option(controlExecute=True, wait=False))
    assert ep.getSpec() is not None

    from raidkon.unified.exec.process import ExecuteProcess

    p = ExecuteProcess(proc, "cat")
    handle: ProcessHandle = p.getHandle()
    assert handle.isValid() is True
    assert handle.getRegistryKey() > 0

    pipes: ProcessPipes | None = p.getPipes()
    assert pipes is not None
    assert pipes.hasStdin() is True
    assert pipes.hasStdout() is True
    assert pipes.hasStderr() is True
    assert pipes.getPrimaryStream() is not None
    assert p.getPrimaryStream() is not None
    assert p.isRunning() is True
    status = p.getStatus()
    assert status.state == ProcessState.Running
    assert status.isRunning() is True
    stdin = pipes.getStdin()
    assert stdin is not None
    assert await stdin.write(b"hello\n") == 6
    await asyncio.sleep(0.05)
    assert p.kill(signal.SIGTERM) is True
    await p.close_async()
    done = p.getStatus()
    assert done.state in (ProcessState.Exited, ProcessState.Signaled)
    assert p.kill(signal.SIGTERM) is False
    with pytest.raises(RuntimeError):
        p.close()


def test_execute_registry_helpers() -> None:
    clear_registries()

    class R:
        def prepareCommand(self, spec, option):
            return ExecuteRegisterResult.with_(spec=spec, option=option)

        def dispatchedCommand(self, spec, option, pipes):
            assert spec is not None and option is not None and pipes is not None

    r = R()
    register_registry(r)
    assert registries[-1] is r
    hit = ExecuteRegisterResult.intercepted(ExecuteResponse(exit_code=0))
    assert hit.captured is True
    assert hit.response is not None
    assert ExecuteRegisterResult.pass_().captured is False
    clear_registries()


def test_execute_sync_modes_and_errors(monkeypatch, capsys) -> None:
    clear_registries()
    spec = ExecuteSpecCompiler.fromString("printf hi")
    opt = Option(stdoutPrint=True, captureStdout=True)
    resp = Execute.run(spec, opt)
    assert resp.exit_code == 0
    assert "hi" in resp.stdout
    assert "hi" in capsys.readouterr().out

    direct = Execute.run(
        ExecuteSpecCompiler.fromArgv(["python3", "-c", "print('ok')"]),
        Option(mode=ExecuteMode.Direct, captureStdout=True),
    )
    assert direct.exit_code == 0
    assert "ok" in direct.stdout

    merge = Execute.run(
        ExecuteSpecCompiler.fromString("python3 -c \"import sys; print('o'); print('e', file=sys.stderr)\""),
        Option(captureStdout=True, captureStderr=False, mergeStderrToStdout=True),
    )
    assert "o" in merge.stdout and "e" in merge.stdout

    bad = Execute.with_(Option(mode=ExecuteMode.Direct)).setSpec(ExecuteSpecCompiler.fromString("echo x"))
    with pytest.raises(CommandError):
        asyncio.run(bad.execute_async())

    with pytest.raises(CommandError):
        asyncio.run(Execute().execute_async())

    t = Execute.with_(Option(timeoutSeconds=1)).setSpec(
        ExecuteSpecCompiler.fromString("python3 -c \"import time; time.sleep(2)\"")
    )
    with pytest.raises(TimeoutError):
        asyncio.run(t.execute_async())

    called = {"v": False}

    def fake_nice(_):
        called["v"] = True
        raise OSError()

    monkeypatch.setattr(os, "nice", fake_nice)
    assert Execute.setHostPriority(SchedulerPriority.Normal) is False
    assert called["v"] is True


def test_execute_non_wait_control_and_registry_intercept() -> None:
    clear_registries()

    class Interceptor:
        def prepareCommand(self, spec, option):
            return ExecuteRegisterResult.intercepted(
                ExecuteResponse(exit_code=0, stdout="intercepted", mode=option.mode)
            )

        def dispatchedCommand(self, spec, option, pipes):
            return

    register_registry(Interceptor())
    ex = Execute.of(ExecuteSpecCompiler.fromString("echo ignored"), Option())
    got = ex.execute()
    assert got.stdout == "intercepted"
    assert ex.getLastResponse() is got
    clear_registries()

    ex2 = Execute.of(
        ExecuteSpecCompiler.fromString("python3 -c \"print('x')\""),
        Option(controlExecute=True, wait=False),
    )
    res2 = ex2.execute()
    assert res2.hasProcessControl() is True
    assert ex2.getProcess() is not None
    assert ex2.getLastResponse() is not None
