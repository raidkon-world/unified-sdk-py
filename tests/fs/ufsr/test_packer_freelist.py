from __future__ import annotations

import shutil

import pytest

from raidkon.unified.fs.ufsr.freelist import FreeListAllocator, FreeRange, FreeRangeList, SidecarLocks
from raidkon.unified.fs.ufsr.image import Image
from raidkon.unified.fs.ufsr.mutator import ImageMutator
from raidkon.unified.fs.ufsr.packer import ImagePacker, _php_bootstrap_path, pack_via_php
from raidkon.unified.fs.ufsr.superblock import Superblock
from raidkon.unified.fs.ufsr import constants as C
from tests.fs.ufsr.fixtures import build_empty_image


class _RegistryEntry:
    def __init__(self, path: str, *, dir_: bool = False, size: int = 0) -> None:
        self._path = path
        self._dir = dir_
        self._size = size

    def getPath(self) -> str:
        return self._path

    def isDir(self) -> bool:
        return self._dir

    def getMode(self) -> int:
        return 0o755 if self._dir else 0o644

    def getUid(self) -> int:
        return 0

    def getGid(self) -> int:
        return 0

    def getSizeBytes(self) -> int:
        return self._size


class _Registry:
    def __init__(self, entries: list[_RegistryEntry]) -> None:
        self._entries = entries

    def all(self) -> list[_RegistryEntry]:
        return self._entries


def test_freelist_grow_and_allocate(tmp_path) -> None:
    image_path = tmp_path / "fl.ufsr"
    build_empty_image(str(image_path))
    image = Image(str(image_path), writable=True)
    sb = Superblock.read(image)
    from raidkon.unified.fs.ufsr.clusters import ClustersBlock

    clusters = ClustersBlock.from_image(image, sb)
    offset = FreeListAllocator.allocate(image, clusters, sb, "file", 512)
    assert offset >= sb.data_region_start()
    grown = FreeListAllocator.grow_image(image, clusters, sb, "file", 1024)
    assert grown.size > sb.size
    image.close()


def test_sidecar_lock_acquire_release(tmp_path) -> None:
    image_path = tmp_path / "lock.ufsr"
    build_empty_image(str(image_path))
    image = Image(str(image_path), writable=True)
    assert SidecarLocks.acquire_dirent_lock(image, 4096) is True
    SidecarLocks.release_dirent_lock(image, 4096)
    assert SidecarLocks.acquire_freelist_lock(image, "files", 8192, 256) is True
    SidecarLocks.release_freelist_lock(image, "files", 8192)
    image.close()


def test_native_packer_builds_image(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "raidkon.unified.fs.ufsr.packer.pack_via_php",
        lambda *_a, **_k: None,
    )
    image_path = tmp_path / "pack.ufsr"
    build_empty_image(str(image_path))
    image = Image(str(image_path), writable=True)
    registry = _Registry(
        [
            _RegistryEntry("", dir_=True),
            _RegistryEntry("a.txt", size=3),
            _RegistryEntry("sub", dir_=True),
            _RegistryEntry("sub/b.txt", size=2),
        ]
    )
    sb = ImagePacker.pack(image, registry)
    image.close()
    assert sb.root_page_offset > 0
    assert sb.index_page_offset > 0


def test_mutator_create_delete_with_index(tmp_path) -> None:
    from raidkon.unified.fs.ufsr.ufsr_fs import UfsrFs

    image_path = tmp_path / "mut.ufsr"
    build_empty_image(str(image_path))
    fs = UfsrFs(str(image_path), "/mnt", True)
    registry = _Registry([_RegistryEntry("", dir_=True)])
    fs.initRegistryFiles(registry)
    assert fs.putContent("/mnt/hello.txt", "data") == 4
    assert fs.getContent("/mnt/hello.txt") == "data"
    assert fs.unlink("/mnt/hello.txt") is True
    assert fs.getContent("/mnt/hello.txt") is None


def test_content_stream_write_and_tell(tmp_path) -> None:
    from raidkon.unified.fs.ufsr.content_stream import ContentStream

    persisted: list[bytes] = []

    def persist(data: bytes) -> bool:
        persisted.append(data)
        return True

    stream = ContentStream(0, "w+", "/u", lambda _o, _n: b"", persist)
    import asyncio

    async def _run() -> None:
        assert await stream.write(b"abc") == 3
        assert stream.tell() == 3
        stream.close()

    asyncio.run(_run())
    assert persisted[-1] == b"abc"


def test_pack_via_php_when_available(tmp_path) -> None:
    image_path = tmp_path / "php-pack.ufsr"
    build_empty_image(str(image_path))
    sb = pack_via_php(str(image_path), _Registry([_RegistryEntry("", dir_=True)]))
    if shutil.which("php") and _php_bootstrap_path() is not None:
        assert sb is not None
        assert sb.root_page_offset > 0
    else:
        assert sb is None
