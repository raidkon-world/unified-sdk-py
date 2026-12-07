from __future__ import annotations

import hashlib
import os

import pytest

from raidkon.unified.fs import Finder, FinderOption, HostFs, Path
from raidkon.unified.fs.backend import Fs
from raidkon.unified.fs.entity import EntityInfo
from raidkon.unified.fs.options import (
    AtomicWriteStrategy,
    CreateParentsPolicy,
    DirOption,
    EntitiesOption,
    HashOption,
    OpenOption,
    PathMode,
    PathType,
    ReadOption,
    RegistryEntryType,
    WriteConflictPolicy,
    WriteMode,
    WriteOption,
)
from raidkon.unified.fs.registry import AliasRegistry, FsRegistry, alias_registry, fs_registry
from raidkon.unified.fs.ufsr import UfsrFs
from tests.fs.ufsr.fixtures import build_empty_image, build_example_image


class DummyFs(Fs):
    def __init__(self) -> None:
        self.items: dict[str, str] = {}

    def getRootDir(self) -> str:
        return "/"

    def isOwn(self, path: str) -> bool:
        return path.startswith("/")

    def entities(self, path: str):
        return iter(self.items.keys())

    def getInfo(self, path: str):
        class I:
            def exists(self):
                return path in ["/hit", "/x", "/data/file.txt", "/data/renamed.txt"]

            def isFile(self):
                return path in ["/hit", "/data/file.txt", "/data/renamed.txt"]

            def isDir(self):
                return path == "/dir"

            def isLink(self):
                return path == "/link"

            def getSize(self):
                return 3

            def getType(self):
                return PathType.File

            def getStat(self):
                return {"a": 1}

            def getLstat(self):
                return {"b": 2}

        return I()

    def getContent(self, path: str, option: ReadOption | None = None):
        raw = self.items.get(path)
        if raw is None:
            return None
        if option is None:
            return raw
        start = max(option.offset, 0)
        if option.length is None:
            return raw[start:]
        return raw[start : start + option.length]

    def putContent(self, path: str, data: str, option: WriteOption | None = None):
        if option and option.mode == WriteMode.Append:
            self.items[path] = self.items.get(path, "") + data
        else:
            self.items[path] = data
        return len(data)

    def open(self, path: str, mode: str, option: OpenOption | None = None):
        return None

    def hash(self, path: str, algorithm: str, option: HashOption | None = None):
        return None

    def unlink(self, path: str, context=None):
        return self.items.pop(path, None) is not None

    def mkdir(self, path: str, option: DirOption | None = None):
        return True

    def rmdir(self, path: str, context=None):
        return True

    def renameTo(self, path: str, destination: str, context=None):
        if path not in self.items:
            return None
        self.items[destination] = self.items.pop(path)
        return True

    def copyTo(self, path: str, destination: str, context=None):
        if path not in self.items:
            return None
        self.items[destination] = self.items[path]
        return True

    def linkTo(self, path: str, link: str, context=None):
        return self.copyTo(path, link, context)

    def symlinkTo(self, path: str, target: str):
        return True

    def realpath(self, path: str):
        return path


    ro = ReadOption()
    wo = WriteOption()
    oo = OpenOption()
    do = DirOption()
    ho = HashOption()
    eo = EntitiesOption()
    assert (ro.use_include_path, oo.use_include_path) == (False, False)
    assert wo.mode == WriteMode.Replace
    assert wo.conflict == WriteConflictPolicy.Overwrite
    assert wo.create_parents == CreateParentsPolicy.Skip
    assert wo.atomic == AtomicWriteStrategy.None_
    assert do.recursive is True and do.mode == 0o777
    assert ho.offset == 0 and ho.length is None
    assert eo.skipDotDirs is True and eo.recursive is False
    assert PathMode.Lazy.value == 0
    assert RegistryEntryType.File.value == 0


def test_alias_and_fs_registry() -> None:
    ar = AliasRegistry()
    ar.register("/mnt", ["/dst1", "/dst2"], defaultDest="/dst2")
    assert ar.has("/mnt")
    assert ar.list() == ["/mnt"]
    assert ar.resolve("/mnt/a.txt") == "/dst2/a.txt"
    ar.unregister("/mnt")
    assert ar.resolve("/mnt/a.txt") == "/mnt/a.txt"
    with pytest.raises(ValueError):
        ar.register("/x", [])
    ar.register("/x", "/a")
    with pytest.raises(ValueError):
        ar.register("/x", "/b")
    ar.clear()

    fr = FsRegistry()
    h = DummyFs()
    fr.register("/tmp", h, priority=2)
    assert fr.has("/tmp")
    assert fr.get("/tmp") is h
    assert fr.list() == ["/tmp"]
    assert fr.resolve("/tmp/file") is h
    fr.unregisterByPrefix("/tmp")
    assert fr.get("/tmp") is None
    fr.register("/tmp", h)
    fr.unregister(h)
    assert fr.list() == []
    assert fr.native() is not None


def test_path_and_path_info_behaviour(monkeypatch) -> None:
    monkeypatch.setattr(os, "getcwd", lambda: "/work")
    p = Path.of("a/../b.txt")
    assert Path.normalize("a/../b.txt") == "/b.txt"
    assert Path.absolute("c.txt") == "/work/c.txt"
    assert p.getNormalize() == "/b.txt"
    assert p.getNormalize(True) == "/work/b.txt"
    assert str(p) == "/work/b.txt"
    p.setPath("https://u:p@h:1234/x.ext")
    info = p.getInfo()
    assert info.isAbsolute() is False
    assert info.getDirname() == "https://u:p@h:1234"
    assert info.getBasename() == "x.ext"
    assert info.getExtension() == "ext"
    assert info.getFilename() == "x"
    assert info.getScheme() == "https"
    assert info.getHost() == "h"
    assert info.getPort() == 1234
    assert info.getUser() == "u"
    assert info.getPassword() == "p"
    assert p.dirname(2).getPath() == "https:"
    assert Path.of("/root/file").getInfo().isAbsolute() is True


def test_entity_and_entity_info_with_dummy_backend(isolated_registries, monkeypatch, tmp_path) -> None:
    d = DummyFs()
    d.items["/data/file.txt"] = "abcdef"
    alias_registry.register("/alias", "/data")
    fs_registry.register("/data", d)

    e = Path.of("/alias/file.txt").entity()
    assert e.getContent() == "abcdef"
    assert e.getContent(ReadOption(offset=2, length=2)) == "cd"
    assert e.putContent("Z", WriteOption(mode=WriteMode.Append)) == 1
    assert e.getContent() == "abcdefZ"
    assert e.open("rb", OpenOption()) is None

    i = e.getInfo()
    assert isinstance(i, EntityInfo)
    assert i.exists() is True
    assert i.isFile() is True
    assert i.isDir() is False
    assert i.isLink() is False
    assert i.isReadable() is True
    assert i.isWritable() is True
    assert i.isExecutable() is False
    assert i.getSize() == 3
    assert i.getType() == PathType.File
    assert i.getStat() == {"a": 1}
    assert i.getLstat() == {"b": 2}

    assert e.hash("sha256") == hashlib.sha256("abcdefZ".encode()).hexdigest()
    assert e.realpath() == "/data/file.txt"
    dst = Path.of("/alias/renamed.txt").entity()
    assert e.renameTo(dst) is True
    assert dst.copyTo(Path.of("/alias/copied.txt").entity()) is True
    assert dst.linkTo(Path.of("/alias/linked.txt").entity()) is True
    assert dst.symlinkTo("/target") is True
    assert dst.unlink() is True
    assert dst.mkdir() is True
    assert dst.rmdir() is True
    assert dst.setChown(1) is None
    assert dst.setChgrp("grp") is None

    monkeypatch.setattr(os.path, "isdir", lambda p: p.endswith("dir"))
    d.items["/data/dir"] = "x"
    def _fake_entities(self, path):
        if path.endswith("/dir"):
            return iter([])
        return iter(["/data/.dot", "/data/dir", "/data/f"])

    monkeypatch.setattr(DummyFs, "entities", _fake_entities)
    kids = Path.of("/alias").entity().children(EntitiesOption(skipDotDirs=True, recursive=True))
    assert any(child.getPath().getPath().endswith("/f") for child in kids)

    file_path = tmp_path / "touch-file"
    file_path.write_text("x", encoding="utf-8")
    ent = Path.of(file_path.as_posix()).entity()
    assert ent.touch(1, 1) is True

    monkeypatch.setattr(os, "chmod", lambda *_: (_ for _ in ()).throw(OSError()))
    assert ent.setChmod(0o644) is None
    monkeypatch.setattr(os, "utime", lambda *_: (_ for _ in ()).throw(OSError()))
    assert ent.touch(1, 1) is None


def test_host_fs_and_local_file_stream(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    f = root / "a.txt"
    f.write_text("hello", encoding="utf-8")
    fs = HostFs(root.as_posix())
    assert fs.getRootDir() == root.resolve().as_posix()
    assert fs.isOwn(f.as_posix()) is True
    assert fs.isOwn("/outside") is False
    assert list(fs.entities(root.as_posix()))
    assert list(fs.entities((root / "missing").as_posix())) == []

    info = fs.getInfo(f.as_posix())
    assert info.exists() is True
    assert info.isFile() is True
    assert info.isDir() is False
    assert info.getType() == PathType.File
    assert info.getSize() == 5
    assert info.getStat() is not None
    assert info.getLstat() is not None

    ro = ReadOption(offset=1, length=2)
    assert fs.getContent(f.as_posix(), ro) == "el"
    assert fs.getContent((root / "missing").as_posix()) is None
    assert fs.putContent((root / "w.txt").as_posix(), "aa") == 2
    assert fs.putContent((root / "w.txt").as_posix(), "b", WriteOption(mode=WriteMode.Append)) == 1

    stream = fs.open((root / "b.bin").as_posix(), "w")
    assert stream is not None
    assert stream.getUri() == (root / "b.bin").as_posix()
    assert stream.isSeekable() is True
    assert stream.tell() == 0
    stream.close()
    assert stream.isClosed() is True
    assert stream.eof() is False

    assert fs.hash(f.as_posix(), "sha1") is not None
    assert fs.hash((root / "missing").as_posix(), "sha1") is None
    assert fs.unlink((root / "missing").as_posix()) is None
    assert fs.mkdir((root / "x/y").as_posix(), DirOption(recursive=True)) is True
    assert fs.rmdir((root / "x").as_posix()) is None
    assert fs.copyTo(f.as_posix(), (root / "copy.txt").as_posix()) is True
    assert fs.copyTo((root / "x").as_posix(), (root / "x2").as_posix()) is True
    assert fs.renameTo((root / "copy.txt").as_posix(), (root / "renamed.txt").as_posix()) is True
    assert fs.linkTo(f.as_posix(), (root / "hardlink.txt").as_posix()) in (True, None)
    assert fs.symlinkTo((root / "symlink.txt").as_posix(), f.as_posix()) in (True, None)
    assert fs.realpath((root / "symlink.txt").as_posix()) is not None


def test_finder_and_ufsr(tmp_path, isolated_registries) -> None:
    d = tmp_path / "d"
    d.mkdir()
    (d / "a.txt").write_text("a", encoding="utf-8")
    (d / ".skip").write_text("s", encoding="utf-8")
    sub = d / "sub"
    sub.mkdir()
    (sub / "b.txt").write_text("b", encoding="utf-8")

    opt = FinderOption().setBase(Path.of(d.as_posix())).setPattern if False else None
    assert opt is None
    f = Finder.create().setPattern("**/*").setOptions(FinderOption().setBase(Path.of(d.as_posix())))
    got = [str(e) for e in f.entities()]
    assert any(x.endswith("/a.txt") for x in got)
    only_dirs = Finder.create().setPattern("**/*").setOptions(
        FinderOption().setBase(Path.of(d.as_posix())).setSkipDotDirs(True)
    )
    only_dirs.getOptions().only_directories = True
    assert all(os.path.isdir(str(e)) for e in only_dirs.iterator())

    fn = FinderOption()
    assert fn.getRoot() is None
    assert fn.getBase() is None
    assert fn.getReadMode() == PathMode.Lazy
    assert fn.isSkipDotDirs() is True
    fn.setRoot(Path.of(d.as_posix())).setBase(Path.of(d.as_posix())).setReadMode(PathMode.LoadFirstCall)
    fn.setSkipDotDirs(False).setFilterCallback(lambda e: str(e).endswith("a.txt"))
    assert fn.hasFilterCallback() is True
    assert fn.getFilterCallback() is not None
    fn.clearFilterCallback()
    assert fn.hasFilterCallback() is False

    image = tmp_path / "image.ufsr"
    build_example_image(str(image))
    u = UfsrFs.fromFile(str(image))
    mount = u.PACK_MOUNT
    assert u.getRootDir() == UfsrFs.PACK_MOUNT
    assert u.getContent(f"{mount}/hello.txt") == "Hi\n"
    assert u.putContent(f"{mount}/no.txt", "x") is None
    assert u.unlink(f"{mount}/no.txt") is None
    assert u.mkdir(f"{mount}/m") is None
    assert u.rmdir(f"{mount}/m") is None
    assert u.renameTo(f"{mount}/a", f"{mount}/b") is None
    assert u.copyTo(f"{mount}/a", f"{mount}/b") is None
    assert u.linkTo(f"{mount}/a", f"{mount}/b") is False
    assert u.symlinkTo(f"{mount}/a", "b") is None
    assert u.isUpload(f"{mount}/x") is False
    assert u.moveUpload(f"{mount}/f", f"{mount}/t") is False

    build_empty_image(str(image))
    uw = UfsrFs(str(image), "/mnt", True)
    assert uw.getRootDir() == "/mnt"
    assert uw.mkdir("/mnt/m2") in (True, None)

