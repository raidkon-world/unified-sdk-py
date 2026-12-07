from __future__ import annotations

import pytest

from raidkon.unified.fs.ufsr import constants as C
from raidkon.unified.fs.ufsr import wire as W
from raidkon.unified.fs.ufsr.clusters import ClustersBlock
from raidkon.unified.fs.ufsr.path_hasher import PathHasher
from raidkon.unified.fs.ufsr.superblock import Superblock
from tests.fs.ufsr.fixtures import HELLO_HASH, PATH_HASH_SEED, build_example_image


def test_wire_primitives() -> None:
    raw = W.pack_u8(0xAB) + W.pack_u16le(0x1234) + W.pack_u32le(0xDEADBEEF) + W.pack_u64le(0x10203)
    assert W.u8(raw, 0) == 0xAB
    assert W.u16le(raw, 1) == 0x1234
    assert W.u32le(raw, 3) == 0xDEADBEEF
    assert W.u64le(raw, 7) == 0x10203
    assert W.pack_u(3, 5) == b"\x05"


def test_clusters_block_parse() -> None:
    clusters = ClustersBlock.from_string(b"1.4;2.4")
    assert clusters.dir_sizes_kib == [1, 4]
    assert clusters.file_sizes_kib == [2, 4]
    assert clusters.page_size_bytes(C.PAGE_TYPE_DIR, 0) == 1024
    assert clusters.page_size_bytes(C.PAGE_TYPE_FILE, 0) == 2048


def test_path_hash_example() -> None:
    assert PathHasher.hash("hello.txt", PATH_HASH_SEED) == HELLO_HASH


def test_superblock_roundtrip(tmp_path) -> None:
    image_path = tmp_path / "sb.ufsr"
    image_path.write_bytes(b"\0" * 128)
    from raidkon.unified.fs.ufsr.image import Image

    image = Image(str(image_path), writable=True)
    sb = Superblock(10, 20, 7, 63, 100, 200)
    sb.write(image)
    read_back = Superblock.read(image)
    assert read_back.root_page_offset == 10
    assert read_back.clusters_length == 7
    image.close()


def test_example_image_read(tmp_path) -> None:
    image_path = tmp_path / "example.ufsr"
    build_example_image(str(image_path))
    from raidkon.unified.fs.ufsr.ufsr_fs import UfsrFs

    fs = UfsrFs.fromFile(str(image_path))
    mount = fs.PACK_MOUNT
    assert fs.getContent(f"{mount}/hello.txt") == "Hi\n"
    info = fs.getInfo(f"{mount}/hello.txt")
    assert info.exists() is True
    assert info.isFile() is True
    assert info.getSize() == 3
    children = list(fs.entities(mount))
    assert f"{mount}/hello.txt" in children
