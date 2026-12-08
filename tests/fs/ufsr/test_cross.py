from __future__ import annotations

import json
from pathlib import Path

import pytest

from raidkon.unified.fs.registry import AliasRegistry, FsRegistry
from raidkon.unified.fs.ufsr.ufsr_fs import UfsrFs
from tests.fs.ufsr.fixtures import build_example_image


@pytest.fixture
def cross_fixture_dir(tmp_path: Path) -> Path:
    """Каталог для cross-SDK фикстур.

    В монорепо fixtures живут в tests-cross/ родительского пакета — используем
    его, если он есть. В отдельном репозитории SDK такого каталога нет, поэтому
    пишем в tmp_path: pytest даёт изолированный каталог с правами текущего
    пользователя. Раньше здесь создавался .tests-cross внутри чекаута, что
    давало PermissionError под не-root (CI runner) и мусорило в репозитории.
    """
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "tests-cross"
        if candidate.is_dir():
            root = candidate / "fixtures"
            root.mkdir(parents=True, exist_ok=True)
            return root

    local = tmp_path / "tests-cross" / "fixtures"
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
