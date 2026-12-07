# raidkon-unified/sdk/py — документация SDK

Python SDK (`raidkon-unified`): **asyncio**, backend-only. Контракты API, wire и кросс-языковая семантика — в [общей документации](../../../docs/README.md).

## Документы

| Документ | Описание |
|----------|----------|
| [asyncio.md](asyncio.md) | Маппинг `async_` на контракт [`async/`](../../../docs/async/README.md) |
| [polyfill.md](polyfill.md) | Целевая архитектура asyncio-адаптеров |
| [migrate.md](migrate.md) | Статус соответствия глобальным контрактам |
| [drop.md](drop.md) | Статус соответствия (legacy снят) |

## Namespace (`src/raidkon/unified/`)

| Раздел | Пакет | Статус |
|--------|-------|--------|
| Socket bridge | `service_bridge/` | ✅ wire v2, Client/Server, BLOB, events |
| Async | `async_/` | ✅ Promise, timeout, sleep, комбинаторы |
| Stream | `stream/` | ✅ `StreamInterface`, `SocketStream`, proxy, asyncio |
| FS | `fs/` | ✅ Path, Entity, Finder, dispatch, HostFs |
| UFSR | `fs/ufsr/` | ✅ wire 0.0.1, read/write, packer (PHP + native), cross-read |
| Exec | `exec/` | ✅ Execute, pipes, `HookExecuteRegistry` |

## Сборка и тесты

```bash
cd ext/raidkon-unified/sdk/py
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest tests/ -v --cov=src/raidkon
```

**Зависимости:** `msgpack`, `xxhash` (UFSR path hash).

Cross-fixtures: `tests/fs/ufsr/test_php_fixture.py` (env `RAIDKON_UFSR_FIXTURE`, 12 `php-crypt/tests/*/stub-ufsr/app.ufsr`).
