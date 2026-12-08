from __future__ import annotations

import gc

import pytest

from raidkon.unified.fs.registry import alias_registry, fs_registry


@pytest.fixture
def isolated_registries():
    alias_registry.clear()
    fs_registry.clear()
    yield
    alias_registry.clear()
    fs_registry.clear()


@pytest.fixture(autouse=True)
def _collect_before_loop_close():
    """Собрать мусор, пока event loop ещё жив.

    asyncio-транспорты (subprocess, unix-socket) освобождаются в `__del__`,
    который обращается к loop через call_soon. Если объект доживает до
    закрытия loop, `__del__` падает с RuntimeError('Event loop is closed'),
    pytest поднимает это как PytestUnraisableExceptionWarning и роняет джобу.

    Принудительный gc.collect() сразу после теста гарантирует, что такие
    объекты освобождаются при живом loop. Это устраняет целый класс
    случайных падений, а не конкретный тест.
    """
    yield
    gc.collect()
