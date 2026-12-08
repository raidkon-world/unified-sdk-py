from __future__ import annotations

import asyncio
import os
import signal
import stat
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from raidkon.unified.async_.promise import CallPromise, TransportPromise, any as promise_any, timeout
from raidkon.unified.exec import Execute, ExecuteMode, ExecuteRegisterResult, ExecuteResponse, Option, register_registry
from raidkon.unified.exec.execute import ExecuteSpecCompiler
from raidkon.unified.exec.process import ExecuteProcess, ProcessPipes, _ReaderStream, _WriterStream
from raidkon.unified.exec.registry import clear_registries
from raidkon.unified.fs.backend import Fs
from raidkon.unified.fs.entity import Entity, EntityInfo
from raidkon.unified.fs.host import HostEntityInfo, HostFs, LocalFileStream
from raidkon.unified.fs.options import HashOption, PathType, ReadOption
from raidkon.unified.fs.path import Path
from raidkon.unified.fs.registry import fs_registry
from raidkon.unified.fs.ufsr import UfsrFs
from tests.fs.ufsr.fixtures import build_empty_image
from raidkon.unified.service_bridge.client import Client
from raidkon.unified.service_bridge.framed import FramedConn
from raidkon.unified.service_bridge.options import ClientOption, ServerOption
from raidkon.unified.service_bridge.protocol import OP_CONN_HELLO, OP_CONN_HELLO_ACK
from raidkon.unified.service_bridge.server import EventNewCall, Server
from raidkon.unified.stream import ProxyStream, SocketProxyStream, SocketStreamInterface, StreamInterface
from raidkon.unified.stream.enums import CryptoMethod


class _BareSocketStream(SocketStreamInterface):
    def __init__(self) -> None:
        self._closed = False

    async def read(self, length: int) -> bytes:
        return b""

    async def write(self, data: bytes) -> int:
        return len(data)

    def close(self) -> None:
        self._closed = True

    def isClosed(self) -> bool:
        return self._closed

    def eof(self) -> bool:
        return True


@pytest.mark.asyncio
async def test_local_file_stream_read_write_and_close(tmp_path) -> None:
    fp = open(tmp_path / "s.bin", "w+b")
    stream = LocalFileStream(fp, "/s.bin")
    assert await stream.read(0) == b""
    assert await stream.write(b"abc") == 3
    assert stream.seek(1) == 1
    assert stream.tell() == 1
    stream.close()
    assert stream.isClosed() is True
    stream.close()
    assert await stream.read(10) == b""
    assert await stream.write(b"x") == 0


def test_host_entity_info_special_types() -> None:
    def _info(mode: int) -> HostEntityInfo:
        st = SimpleNamespace(st_mode=mode, st_size=0)
        return HostEntityInfo(path="/x", st=st, lst=None)

    assert _info(stat.S_IFIFO).getType() == PathType.Fifo
    assert _info(stat.S_IFCHR).getType() == PathType.Char
    assert _info(stat.S_IFBLK).getType() == PathType.Block
    assert _info(stat.S_IFSOCK).getType() == PathType.Socket
    assert _info(stat.S_IFLNK).getType() == PathType.Link
    assert _info(stat.S_IFDIR).getType() == PathType.Dir
    assert _info(0).getType() == PathType.Unknown
    link = HostEntityInfo(
        path="/l",
        st=None,
        lst=SimpleNamespace(st_mode=stat.S_IFLNK),
    )
    assert link.isLink() is True
    assert link.getSize() is None
    assert link.getType() is None


def test_host_fs_file_scheme_root_and_error_paths(tmp_path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    f = root / "a.txt"
    f.write_text("hello", encoding="utf-8")
    fs = HostFs("/")
    assert fs.isOwn("/any") is True
    assert fs.getContent(f.as_posix()) == "hello"
    assert fs.getContent(f"file://{f.as_posix()}") == "hello"
    assert fs.hash(f.as_posix(), "md5", HashOption(offset=1, length=2)) is not None

    missing = (root / "missing").as_posix()
    info = fs.getInfo(missing)
    assert info.exists() is False

    broken = MagicMock()
    broken.stat.side_effect = OSError("stat")
    broken.lstat.side_effect = OSError("lstat")
    broken.as_posix.return_value = f.as_posix()
    monkeypatch.setattr(fs, "_to_real", lambda _p: broken)
    assert fs.getInfo(f.as_posix()).st is None

    open_mock = MagicMock()
    open_mock.parent.mkdir = MagicMock()
    open_mock.open.side_effect = OSError("open")
    open_mock.as_posix.return_value = f.as_posix()
    monkeypatch.setattr(fs, "_to_real", lambda _p: open_mock)
    assert fs.open(f.as_posix(), "r") is None

    fs2 = HostFs(root.as_posix())
    d = root / "empty"
    d.mkdir()
    assert fs2.rmdir(d.as_posix()) is True
    assert fs2.unlink(missing) is None
    assert fs2.renameTo(missing, (root / "x").as_posix()) is None

    monkeypatch.setattr(os, "link", lambda *_: (_ for _ in ()).throw(OSError()))
    assert fs2.linkTo(f.as_posix(), (root / "hl").as_posix()) is None
    monkeypatch.setattr(os, "symlink", lambda *_: (_ for _ in ()).throw(OSError()))
    assert fs2.symlinkTo((root / "sl").as_posix(), "t") is None

    bad_resolve = MagicMock()
    bad_resolve.resolve.side_effect = OSError("resolve")
    bad_resolve.as_posix.return_value = f.as_posix()
    monkeypatch.setattr(fs2, "_to_real", lambda _p: bad_resolve)
    assert fs2.realpath(f.as_posix()) is None

    bad_mkdir = MagicMock()
    bad_mkdir.mkdir.side_effect = OSError("mkdir")
    bad_mkdir.as_posix.return_value = (root / "nope").as_posix()
    monkeypatch.setattr(fs2, "_to_real", lambda _p: bad_mkdir)
    assert fs2.mkdir((root / "nope").as_posix()) is None

    monkeypatch.setattr("raidkon.unified.fs.host.shutil.copy2", lambda *_: (_ for _ in ()).throw(OSError()))
    assert fs2.copyTo(f.as_posix(), (root / "badcopy").as_posix()) is None


def test_entity_info_and_entity_delegates(isolated_registries, tmp_path) -> None:
    from tests.test_fs import DummyFs

    class RawInfo:
        pass

    pi = Path.of("/x")
    ei = EntityInfo(pi, RawInfo())
    assert ei.getPath() is pi
    assert ei.exists() is False
    assert ei.isFile() is False
    assert ei.isDir() is False
    assert ei.isLink() is False
    assert ei.getSize() is None
    assert ei.getType() is None
    assert ei.getStat() is None
    assert ei.getLstat() is None

    d = DummyFs()
    d.items["/hit"] = "data"
    fs_registry.register("/hit", d)
    ent = Path.of("/hit").entity()
    assert ent.exists() is True
    assert ent.isFile() is True
    assert ent.isDir() is False
    assert ent.isLink() is False
    assert ent.isReadable() is True
    assert ent.isWritable() is True
    assert ent.isExecutable() is False
    assert ent.hash("sha256") == __import__("hashlib").sha256(b"data").hexdigest()
    assert ent.isDir() is False
    assert ent.isLink() is False
    assert ent.isReadable() is True
    assert ent.isWritable() is True
    assert ent.isExecutable() is False

    d.hash = lambda *_a, **_k: None  # type: ignore[method-assign]
    assert ent.hash("md5") == __import__("hashlib").md5(b"data").hexdigest()
    d.hash = lambda *_a, **_k: "deadbeef"  # type: ignore[method-assign]
    assert ent.hash("md5") == "deadbeef"
    assert Path.of("/nohash").entity().hash("md5") is None
    chmod_file = tmp_path / "chmod-me"
    chmod_file.write_text("x", encoding="utf-8")
    assert Path.of(chmod_file.as_posix()).entity().setChmod(0o644) is True


def test_path_helpers_and_backend_defaults(isolated_registries, tmp_path) -> None:
    assert Path.normalize("") == "/"
    p = Path.of("rel.txt")
    p.toNormalize()
    assert p.getNormalize() == "/rel.txt"
    info = Path.of("name").getInfo()
    assert info.getPath().getPath() == "name"
    assert info.getExtension() is None
    assert info.getFilename() == "name"

    from tests.test_fs import DummyFs

    d = DummyFs()
    d.items["/p/f.txt"] = "z"
    fs_registry.register("/p", d)
    root = Path.of("/p")
    kids = root.entities()
    assert kids
    assert [str(e) for e in root.iterator()] == [str(e) for e in kids]
    file_path = Path.of("/p/f.txt")
    assert file_path.getContent() == "z"
    assert file_path.putContent("w") == 1

    d.clearCache("/x")
    d.initRegistryFiles(fs_registry)
    assert fs_registry.resolve("/unknown/outside") is fs_registry.native()
    from raidkon.unified.fs import Finder, FinderOption

    d = tmp_path / "find"
    d.mkdir()
    (d / ".hidden").write_text("x", encoding="utf-8")
    (d / "visible.txt").write_text("v", encoding="utf-8")

    f = Finder.create()
    assert f.getPattern() == ""
    f.setPattern("/abs/*.txt")
    f.setOptions(FinderOption().setRoot(Path.of(d.as_posix())).setBase(Path.of(d.as_posix())))
    assert f._resolve_glob().startswith("/abs")

    f2 = Finder.create().setPattern("**/*").setOptions(
        FinderOption().setBase(Path.of(d.as_posix())).setSkipDotDirs(True)
    )
    names = [e.toString() for e in f2.entities()]
    assert all(".hidden" not in n for n in names)
    assert any("visible.txt" in n for n in names)

    f3 = Finder.create().setPattern("**/*").setOptions(
        FinderOption()
        .setBase(Path.of(d.as_posix()))
        .setFilterCallback(lambda e: e.toString().endswith("visible.txt"))
    )
    assert len(f3.entities()) == 1

    nested = d / "nested" / ".dotdir"
    nested.mkdir(parents=True)
    (nested / "skip.txt").write_text("s", encoding="utf-8")
    dotfile = d / "plain" / ".local"
    dotfile.parent.mkdir(parents=True)
    dotfile.write_text("d", encoding="utf-8")
    f4 = Finder.create().setPattern("**/.local").setOptions(
        FinderOption().setBase(Path.of(d.as_posix())).setSkipDotDirs(True)
    )
    assert f4.entities() == []

    f5 = Finder.create().setPattern("**/*").setOptions(
        FinderOption()
        .setBase(Path.of(d.as_posix()))
        .setFilterCallback(lambda _e: False)
    )
    assert f5.entities() == []


def test_ufsr_write_enabled_paths(tmp_path) -> None:
    image = tmp_path / "pack.ufsr"
    build_empty_image(str(image))
    uw = UfsrFs(str(image), "/mnt", True)
    assert uw.putContent("/mnt/out.txt", "ok") == 2
    assert uw.copyTo("/mnt/out.txt", "/mnt/cpy.txt") is True
    assert uw.symlinkTo("/mnt/sl", "tgt") in (True, None)
    assert uw.unlink("/mnt/out.txt") is True
    assert uw.mkdir("/mnt/d") is True
    assert uw.rmdir("/mnt/d") is True
    assert uw.putContent("/mnt/ren_src.txt", "r") == 1
    assert uw.renameTo("/mnt/ren_src.txt", "/mnt/ren.txt") is True


@pytest.mark.asyncio
async def test_process_pipes_streams_and_close_sync() -> None:
    proc = await asyncio.create_subprocess_exec(
        "cat",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    ep = ExecuteProcess(proc, "cat")
    pipes = ep.getPipes()
    assert pipes is not None
    assert pipes.getStdout() is not None
    assert pipes.getStderr() is not None
    stdin = pipes.getStdin()
    assert stdin is not None
    assert await stdin.write(b"x") == 1

    bare_proc = await asyncio.create_subprocess_exec("true")
    bare = ExecuteProcess(bare_proc, "true")
    bare_stdin = bare.getPipes().getStdin() if bare.getPipes() else None
    assert (await bare_stdin.write(b"nope") if bare_stdin is not None else 0) == 0
    # Дождаться процесса: иначе BaseSubprocessTransport.__del__ сработает уже
    # после закрытия loop и уронит pytest ("Event loop is closed").
    await bare_proc.wait()

    writer = _WriterStream(proc.stdin, "proc://stdin")  # type: ignore[arg-type]
    assert await writer.read(1) == b""
    assert await writer.write(b"a") == 1
    writer.close()
    writer.close()
    assert writer.isClosed() is True
    assert writer.eof() is True
    assert writer.getUri() == "proc://stdin"

    reader = _ReaderStream(proc.stdout, "proc://stdout")  # type: ignore[arg-type]
    assert await reader.write(b"z") == 0
    reader.close()
    assert reader.isClosed() is True
    assert reader.getUri() == "proc://stdout"

    proc.kill()
    await proc.wait()


def test_process_close_without_running_loop(monkeypatch) -> None:
    class _FakeProc:
        def __init__(self) -> None:
            self.stdin = None
            self.stdout = None
            self.stderr = None
            self.returncode = None
            self.pid = 1

        def send_signal(self, _sig: int) -> None:
            return

        async def wait(self) -> int:
            self.returncode = 0
            return 0

    fake = _FakeProc()
    ep = ExecuteProcess(fake, "true")  # type: ignore[arg-type]
    assert ep.close() == 0


def test_process_close_with_idle_event_loop(monkeypatch) -> None:
    class _FakeProc:
        stdin = stdout = stderr = None
        pid = 1
        returncode = None

        async def wait(self) -> int:
            self.returncode = 0
            return 0

    # Loop не запускается: close() должен пойти в ветку asyncio.run().
    # Закрываем его через try/finally — незакрытый loop даёт unraisable
    # "Event loop is closed" при сборке мусора, что роняет pytest.
    idle = asyncio.new_event_loop()
    try:
        monkeypatch.setattr(asyncio, "get_running_loop", lambda: idle)
        idle.is_running = lambda: False  # type: ignore[method-assign]
        ep = ExecuteProcess(_FakeProc(), "true")  # type: ignore[arg-type]
        assert ep.close() == 0
    finally:
        idle.close()


@pytest.mark.asyncio
async def test_process_close_raises_inside_running_loop() -> None:
    proc = await asyncio.create_subprocess_exec("sleep", "5")
    ep = ExecuteProcess(proc, "sleep")
    with pytest.raises(RuntimeError, match="close_async"):
        ep.close()
    proc.kill()
    await ep.close_async()


@pytest.mark.asyncio
async def test_reader_stream_read_when_closed() -> None:
    reader = asyncio.StreamReader()
    reader.feed_data(b"abc")
    rs = _ReaderStream(reader, "u://r")
    assert await rs.read(2) == b"ab"
    rs.close()
    assert await rs.read(4) == b""


def test_execute_registry_mutate_and_oserror(monkeypatch) -> None:
    err = Execute.run(
        ExecuteSpecCompiler.fromString("python3 -c \"import sys; print('e', file=sys.stderr)\""),
        Option(captureStderr=True, stderrPrint=True),
    )
    assert "e" in err.stderr

    clear_registries()

    class Mutator:
        def prepareCommand(self, spec, option):
            new_spec = ExecuteSpecCompiler.fromArgv(["printf", "mutated"])
            new_opt = Option(mode=ExecuteMode.Direct, captureStdout=True)
            return ExecuteRegisterResult.with_(spec=new_spec, option=new_opt)

        def dispatchedCommand(self, spec, option, pipes):
            return

    register_registry(Mutator())
    out = Execute.run(ExecuteSpecCompiler.fromString("echo orig"), Option(captureStdout=True))
    assert "mutated" in out.stdout
    clear_registries()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", lambda *_a, **_k: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(asyncio, "create_subprocess_shell", lambda *_a, **_k: (_ for _ in ()).throw(OSError()))
    fail = Execute.run(ExecuteSpecCompiler.fromArgv(["/no/such/bin"]), Option())
    assert fail.exit_code == 1

    monkeypatch.setattr(os, "nice", lambda _v: None)
    assert Execute.setHostPriority(__import__("raidkon.unified.exec", fromlist=["SchedulerPriority"]).SchedulerPriority.Normal) is True


@pytest.mark.asyncio
async def test_promise_cancel_timeout_any_and_to_awaitable() -> None:
    from raidkon.unified.async_.promise import AggregateAsyncError, await_promise

    done = CallPromise()
    done.fulfill(1)
    done.cancel()

    pending = TransportPromise()
    raced = timeout(pending, 20)
    pending.reject(RuntimeError("late"))
    with pytest.raises(RuntimeError):
        await raced

    wrapped = timeout(TransportPromise(), 20)
    assert isinstance(wrapped, __import__("raidkon.unified.async_.promise", fromlist=["AwaitablePromise"]).AwaitablePromise)

    p1, p2 = TransportPromise(), TransportPromise()
    agg = promise_any([p1, p2])
    p1.reject(ValueError("a"))
    p2.reject(ValueError("b"))
    with pytest.raises(AggregateAsyncError):
        await agg

    win1, win2 = TransportPromise(), TransportPromise()
    first = promise_any([win1, win2])
    win1.fulfill("winner")
    assert await first == "winner"

    slow = TransportPromise()
    wrapped_slow = timeout(slow, 30)
    slow.reject(__import__("raidkon.unified.async_.promise", fromlist=["TimeoutError"]).TimeoutError("x"))
    with pytest.raises(__import__("raidkon.unified.async_.promise", fromlist=["TimeoutError"]).TimeoutError):
        await wrapped_slow

    bare = TransportPromise()
    converted = timeout(bare, 0)
    bare.reject(ValueError("converted"))
    with pytest.raises(ValueError):
        await converted

    from raidkon.unified.async_.promise import AwaitablePromise, _to_awaitable

    ap = AwaitablePromise()
    assert _to_awaitable(ap) is ap


@pytest.mark.asyncio
async def test_server_loop_zero_ms_and_bad_hello(tmp_path) -> None:
    from raidkon.unified.async_.promise import await_promise

    sock = os.fspath(tmp_path / "srv.sock")
    server = Server(ServerOption(socket=sock))
    loop_p = server.loop(0)
    task = asyncio.create_task(await_promise(loop_p))
    await asyncio.sleep(0.15)
    server.close()
    await task

    bad_sock = os.fspath(tmp_path / "badhello.sock")
    bad_server = Server(ServerOption(socket=bad_sock))
    bad_server.onEvent(lambda _e: None)
    await bad_server._ensure_listening()
    reader, writer = await asyncio.open_unix_connection(bad_sock)
    fc = FramedConn(reader, writer)
    await fc.write_envelope("wrong.op", "", 0, {})
    writer.close()
    await writer.wait_closed()
    await asyncio.sleep(0.1)
    bad_server.close()


@pytest.mark.asyncio
async def test_framed_conn_socket_closed() -> None:
    class DeadStream(StreamInterface):
        async def read(self, length: int) -> bytes:
            return b""

        async def write(self, data: bytes) -> int:
            return 0

        def close(self) -> None:
            return

        def isClosed(self) -> bool:
            return True

        def eof(self) -> bool:
            return True

    fc = FramedConn(DeadStream())
    with pytest.raises(ConnectionError):
        await fc.read_envelope()


@pytest.mark.asyncio
async def test_server_call_cancel_resolve_and_disconnect(tmp_path) -> None:
    sock = os.fspath(tmp_path / "call.sock")
    canceled: list[bool] = []

    server = Server(ServerOption(socket=sock))

    async def on_event(ev) -> None:
        if isinstance(ev, EventNewCall):
            if ev.data().get("wait"):
                await asyncio.sleep(0.2)
                canceled.append(ev.isCanceled())
                return
            ev.resolve("plain-result")

    def _sync(ev) -> None:
        asyncio.create_task(on_event(ev))

    server.onEvent(_sync)
    await server.loop(30)

    client = await Client.connect(ClientOption(socket=sock))
    got = await client.call({"wait": False})
    assert got == {"result": "plain-result"}

    pending = client.call({"wait": True})
    await asyncio.sleep(0.05)
    pending.cancel()
    await asyncio.sleep(0.25)
    assert canceled == [True]

    reader = client.getStream()
    client.close()
    await asyncio.sleep(0.1)
    server.close()


@pytest.mark.asyncio
async def test_client_get_stream(tmp_path) -> None:
    sock = os.fspath(tmp_path / "gs.sock")
    server = Server(ServerOption(socket=sock))
    server.onEvent(lambda _e: None)
    await server.loop(30)
    client = await Client.connect(ClientOption(socket=sock))
    assert client.getStream() is not None
    await client.aclose()
    server.close()


def test_socket_stream_interface_defaults() -> None:
    s = _BareSocketStream()
    assert s.getCryptoMeta() is None
    assert s.isCryptoEnabled() is False
    assert s.enableCrypto(True, CryptoMethod.TlsClient) is False


@pytest.mark.asyncio
async def test_proxy_stream_edge_branches() -> None:
    class Mem(StreamInterface):
        def __init__(self) -> None:
            self._closed = False
            self._eof = False

        async def read(self, length: int) -> bytes:
            return b""

        async def write(self, data: bytes) -> int:
            return len(data)

        def close(self) -> None:
            self._closed = True

        def isClosed(self) -> bool:
            return self._closed

        def eof(self) -> bool:
            return self._eof

    backing = Mem()
    proxy = ProxyStream.of(backing)

    async def zero_write(_data, _nxt):
        return 0

    proxy.overrideOnWrite(zero_write)
    assert await proxy.write(b"ab") == 0

    proxy.close()
    proxy.close()
    backing._eof = True
    assert proxy.eof() is True

    sock = _BareSocketStream()
    sp = SocketProxyStream.ofSocket(sock)
    assert sp.enableCrypto(False) is False


def test_host_entity_get_type_dir_and_read_option(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    sub = root / "sub"
    sub.mkdir()
    f = root / "a.txt"
    f.write_text("abcdef", encoding="utf-8")
    fs = HostFs(root.as_posix())
    assert fs.getInfo(sub.as_posix()).getType() == PathType.Dir
    assert fs.getContent(f.as_posix(), ReadOption(offset=1)) == "bcdef"

    link = root / "lnk"
    link.symlink_to(f)
    lst = fs.getInfo(link.as_posix())
    assert lst.isLink() is True


@pytest.mark.asyncio
async def test_process_stream_closed_and_eof_branches() -> None:
    reader = asyncio.StreamReader()
    rs = _ReaderStream(reader, "u://r")
    assert rs.eof() is False
    rs.close()

    mock_writer = MagicMock()
    ws = _WriterStream(mock_writer, "u://w")
    ws.close()
    assert await ws.write(b"x") == 0


@pytest.mark.asyncio
async def test_server_extracted_and_ping(tmp_path) -> None:
    from raidkon.unified.service_bridge.protocol import OP_PING

    extracted = Server(ServerOption(stream=object()))
    extracted._is_extracted_server = True
    await extracted._ensure_listening()

    sock = os.fspath(tmp_path / "ping.sock")
    server = Server(ServerOption(socket=sock))
    server.onEvent(lambda _e: None)
    await server.loop(30)
    client = await Client.connect(ClientOption(socket=sock))
    assert client._conn is not None
    await client._conn.write_envelope(OP_PING, client._conn_id, 1, {})
    await asyncio.sleep(0.1)
    await client.aclose()
    server.close()


def test_fs_dispatch_helpers(tmp_path, isolated_registries) -> None:
    from raidkon.unified.fs import dispatch
    from raidkon.unified.fs.registry import alias_registry, fs_registry

    root = tmp_path / "root"
    root.mkdir()
    f = root / "a.txt"
    f.write_text("data", encoding="utf-8")
    alias_registry.register("/app", f"file://{root}")
    fs_registry.register(f"file://{root}", HostFs(root.as_posix()))
    present = f"/app/{f.name}"
    assert dispatch.get_content(present) == "data"
    assert dispatch.put_content(present, "new") == 3
    assert dispatch.hash_path(present, "sha1") is not None
    assert dispatch.mkdir("/app/sub") is True
    assert list(dispatch.entities("/app"))
    stream = dispatch.open_stream(present, "r")
    assert stream is not None
    stream.close()
    assert dispatch.unlink(present) is True


def test_host_fs_extended_backend(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    f = root / "a.txt"
    f.write_text("x", encoding="utf-8")
    fs = HostFs(root.as_posix())
    assert fs.setChmod(f.as_posix(), 0o644) is True
    # chown/chgrp требуют CAP_CHOWN: под обычным пользователем os.chown()
    # возвращает EPERM, и метод честно отдаёт None. В CI runner не root,
    # поэтому проверяем «не False» (False = невалидный тип аргумента).
    assert fs.setChown(f.as_posix(), 1000) in (True, None)
    assert fs.setChgrp(f.as_posix(), 1000) in (True, None)
    assert fs.setChown(f.as_posix(), "nobody") is False
    assert fs.touch((root / "new.txt").as_posix()) is True
    assert fs.diskFreeSpace() is not False
    assert fs.diskTotalSpace() is not False
    assert fs.isBuffering() is False
    fs.startBuffering()
    fs.stopBuffering()
    with pytest.raises(RuntimeError):
        fs.initRegistryFiles(object())


def test_hook_execute_registry() -> None:
    from raidkon.unified.exec.registry import HookExecuteRegistry
    from raidkon.unified.exec.execute import Option

    spec = ExecuteSpecCompiler.fromArgv(["echo"])
    called = {"n": 0}

    def prepare(s, o):
        called["n"] += 1
        return ExecuteRegisterResult.pass_()

    reg = HookExecuteRegistry(prepare=prepare, dispatched=lambda *_: None)
    assert reg.prepareCommand(spec, Option()).captured is False
    reg.dispatchedCommand(spec, Option(), MagicMock())
    assert called["n"] == 1


def test_ufsr_extended_read_write_and_meta(tmp_path) -> None:
    from tests.fs.ufsr.fixtures import build_example_image

    image = tmp_path / "ex.ufsr"
    build_example_image(str(image))
    ro = UfsrFs.fromFile(str(image))
    mount = ro.PACK_MOUNT
    assert ro.hash(f"{mount}/hello.txt", "md5") is not None
    assert ro.realpath(f"{mount}/hello.txt") == f"{mount}/hello.txt"
    info = ro.getInfo(f"{mount}/hello.txt")
    assert info.isExecutable() is False
    assert info.getStat() is not None
    assert ro.diskTotalSpace() is not False
    assert ro.diskFreeSpace() is not False

    empty = tmp_path / "w.ufsr"
    build_empty_image(str(empty))
    rw = UfsrFs(str(empty), "/mnt", True)
    rw.startBuffering()
    assert rw.isBuffering() is True
    assert rw.putContent("/mnt/staged.txt", "staged") == 6
    rw.stopBuffering()
    assert rw.getContent("/mnt/staged.txt") == "staged"
    assert rw.touch("/mnt/t.txt") is True
    assert rw.setChmod("/mnt/staged.txt", 0o600) is True
    stream = rw.open("/mnt/staged.txt", "r")
    assert stream is not None
    assert rw.open("/mnt/missing", "w") is not None


@pytest.mark.asyncio
async def test_socket_stream_crypto_disable(tmp_path) -> None:
    from raidkon.unified.stream import SocketStream

    sock = os.fspath(tmp_path / "s.sock")

    async def handle(reader, writer):
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_unix_server(handle, path=sock)
    stream = await SocketStream.connect_unix(sock)
    stream.enableCrypto(True, CryptoMethod.TlsClient)
    stream.enableCrypto(False)
    assert stream.isCryptoEnabled() is False
    stream.close()
    server.close()
    await server.wait_closed()


def test_ufsr_wire_encode_and_child_patch(tmp_path) -> None:
    from raidkon.unified.fs.ufsr.child_record import ChildRecord
    from raidkon.unified.fs.ufsr.clusters import ClustersBlock
    from raidkon.unified.fs.ufsr.image import Image
    from raidkon.unified.fs.ufsr.pages import PageLayout

    clusters = ClustersBlock.from_string(b"1.4;2.4")
    blob = ChildRecord.encode(clusters, 1, 0o644, 0, 0, "n", 1, 0, 1, 100)
    assert len(blob) > 0
    image_path = tmp_path / "c.ufsr"
    build_empty_image(str(image_path))
    image = Image(str(image_path), writable=True)
    image.write(200, blob)
    ChildRecord.read(image, clusters, 200)
    ChildRecord.patch_deleted(image, 200, True)
    ChildRecord.patch_times(image, 200, mtime=1, atime=2, ctime=3)
    ChildRecord.patch_mode_owner(image, 200, mode=0o777)
    ChildRecord.patch_payload_meta(image, clusters, 200, 5, 0, 1, 300)
    page = PageLayout.encode_continuation_page(10, clusters, 1, 0, 0, b"x")
    assert len(page) == clusters.page_size_bytes(1, 0)
    image.close()
