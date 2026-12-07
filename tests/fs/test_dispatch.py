from __future__ import annotations

import pytest

from raidkon.unified.fs import dispatch
from raidkon.unified.fs.host import HostFs
from raidkon.unified.fs.registry import AliasRegistry, FsRegistry


@pytest.fixture
def isolated_dispatch(monkeypatch):
    alias = AliasRegistry()
    fsreg = FsRegistry()
    monkeypatch.setattr("raidkon.unified.fs.dispatch.alias_registry", alias)
    monkeypatch.setattr("raidkon.unified.fs.dispatch.fs_registry", fsreg)
    return alias, fsreg


def test_dispatch_resolve_and_get_content(tmp_path, isolated_dispatch) -> None:
    alias, fsreg = isolated_dispatch
    root = tmp_path / "root"
    root.mkdir()
    f = root / "a.txt"
    f.write_text("payload", encoding="utf-8")
    alias.register("/app", f"file://{root}")
    fsreg.register(f"file://{root}", HostFs(root.as_posix()))
    content = dispatch.get_content("/app/a.txt")
    assert content == "payload"
