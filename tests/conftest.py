from __future__ import annotations

import pytest

from raidkon.unified.fs.registry import alias_registry, fs_registry


@pytest.fixture
def isolated_registries():
    alias_registry.clear()
    fs_registry.clear()
    yield
    alias_registry.clear()
    fs_registry.clear()
