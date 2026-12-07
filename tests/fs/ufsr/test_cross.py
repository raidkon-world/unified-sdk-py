from __future__ import annotations

import json
from pathlib import Path

import pytest

from raidkon.unified.fs.registry import AliasRegistry, FsRegistry
from raidkon.unified.fs.ufsr.ufsr_fs import UfsrFs
from tests.fs.ufsr.fixtures import build_example_image


@pytest.fixture
def cross_fixture_dir() -> Path:
    # В монорепо fixtures живут в tests-cross/ родительского пакета.
    # В отдельном репозитории SDK такого каталога нет, поэтому ищем вверх,
    # а при отсутствии — создаём локальный, чтобы тест не зависел от layout.
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "tests-cross"
        if candidate.is_dir():
            root = candidate / "fixtures"
            root.mkdir(parents=True, exist_ok=True)
            return root

    local = Path(__file__).resolve().parents[1] / ".tests-cross" / "fixtures"
    local.mkdir(parents=True, exist_ok=True)
    return local


def test_cross_wire_manifest_and_ufsr_mount(tmp_path, cross_fixture_dir) -> None:
    image_path = tmp_path / "hello.ufsr"
    build_example_image(str(image_path))

    manifest = {
        "format": "ufsr-v2-example",
        "path_hash_seed": "0x1234567890ABCDEF",
        "hello_path": "hello.txt",
        "hello_content": "Hi\n",
        "hello_hash": hex(__import__("tests.fs.ufsr.fixtures", fromlist=["HELLO_HASH"]).HELLO_HASH),
    }
    manifest_path = cross_fixture_dir / "ufsr-hello.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    alias = AliasRegistry()
    fsreg = FsRegistry()
    mount = UfsrFs.PACK_MOUNT
    alias.register(mount, f"ufsr://{image_path}")
    fsreg.register(f"ufsr://{image_path}", UfsrFs.fromFile(str(image_path), mount))

    stream = alias.resolve(f"{mount}/hello.txt")
    backend = fsreg.resolve(stream)
    assert isinstance(backend, UfsrFs)
    assert backend.getContent("hello.txt") == manifest["hello_content"]
