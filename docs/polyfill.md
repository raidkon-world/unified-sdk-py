# Polyfill — целевое состояние

Документ описывает **конечное** устройство Python SDK, а не текущий код. PHP использует `raidkon\unified\polyfill\` для runtime без нативного ext; в Python опора — **stdlib** (`asyncio`, `pathlib`, `subprocess`), отдельный EventLoop-polyfill не нужен.

**Политика:** FS, UFSR, Stream, Exec — обязательные пакеты SDK, не «вне scope». Polyfill в Python — это **адаптеры и чистые Python-реализации** контрактов, а не отказ от раздела.

---

## Async (`raidkon.unified.async_`)

В контракте [`async/`](../../../docs/async/README.md) — **только интерфейсы** `PromiseInterface` / `CallPromiseInterface` (в Python: ABC/protocol, совместимые с контрактом). **Класса** `raidkon.unified.async.Promise` в spec нет.

| Слой | Модуль | Содержимое |
|------|--------|------------|
| Контракт | `async_` (логически `async`) | `timeout`, `sleep`, комбинаторы, исключения; ABC `PromiseInterface`, `CallPromiseInterface` |
| **Реализация (polyfill)** | `async_/promise.py` | `TransportPromise`, `CallPromise` на `asyncio.Future` |

| Задача | Целевое решение |
|--------|-----------------|
| Реализация `PromiseInterface` / `CallPromiseInterface` | `TransportPromise` / `CallPromise` — **единственная** публичная реализация |
| `timeout()` | публичная функция; `wait_for` — удалить ([drop.md](drop.md)) |
| `sleep()` | `async asyncio.sleep(ms / 1000)` |
| Комбинаторы | `all`, `allSettled`, `any`, `race` + `PromiseSettledResult` |
| Исключения | `AsyncError`, `TimeoutError`, `CallCancelledError` |
| `asyncio` | платформенный runtime (аналог PHP Fiber loop), **не** дублировать отдельным polyfill-каталогом |

### Интеграция с asyncio-приложением

- `Client.connect()`, `Server.loop()` — только внутри running loop (`asyncio.run` или существующий loop);
- `TransportPromise` создаёт `Future` лениво при первом `fulfill`/`reject`/`_ensure`, loop — `asyncio.get_running_loop()`;
- `AwaitablePromise` позволяет `await client.send()` / `await client.call()` без обёртки в `timeout()`.

---

## Stream (`raidkon.unified.stream`)

Сейчас — [placeholder](../src/raidkon/unified/stream/__init__.py). Целевое состояние по [stream/](../../../docs/stream/README.md):

| Контракт | Python-реализация |
|----------|-------------------|
| `StreamInterface` | ABC (`stream/interface.py`) + адаптеры `asyncio.StreamReader`/`StreamWriter` |
| `SocketStreamInterface` | обёртка unix socket / TCP (`asyncio.open_unix_connection`, `asyncio.open_connection`) |
| `ProxyStream` | tap read/write для отладки и inject stdin в exec |
| L1 Service Bridge | `ClientOption.stream` / `ServerOption.stream` принимают `StreamInterface`; unix path — default backend |
| FS `Entity.open()` | возврат `StreamInterface` (не сырой file handle) |
| Exec pipes | stdin/stdout/stderr как `StreamInterface` поверх `asyncio.subprocess` |

Service Bridge **не** владеет сокетом напрямую в spec ([transport.md](../../../docs/socket-bridge/transport.md)): целевой рефакторинг — вынести `FramedConn` на `StreamInterface.read`/`write`, а `asyncio.open_unix_connection` оставить одним из backends.

**Polyfill vs native:** отдельного «stream runtime» нет; polyfill — адаптеры `stream/asyncio_adapter.py`, `stream/file_adapter.py` (sync `io` + optional `asyncio.to_thread`).

---

## FS (`raidkon.unified.fs`)

Целевой пакет по [fs/](../../../docs/fs/README.md). Эталон поведения — PHP `php/src/inc/fs/` (интерфейсы, реестры, dispatch).

| Контракт | Целевое решение |
|----------|-----------------|
| `Path`, `Entity`, `EntityInfo` | чистый Python; canonical path normalization |
| `Finder` | glob по unified tree |
| `AliasRegistry`, `FsRegistry` | in-memory реестры mount → backend |
| `Fs` backend | ABC; default backend — host FS через `pathlib` / `os` |
| `Entity.open()` | → `StreamInterface` из `raidkon.unified.stream` |
| Present/stream paths | [architecture.md](../../../docs/fs/architecture.md) — dispatch без C ext |

**Polyfill-слой:** каталог `fs/polyfill/` (или `fs/_dispatch.py`) — маршрутизация вызовов к зарегистрированным backends, аналог PHP `polyfill/fs/dispatch.inc`. Нативного расширения в Python нет; вся логика — pure Python + опционально `mmap` для UFSR.

**Зависимости:** `stream` (open), `async_` (async API entity/finder при необходимости).

---

## UFSR (`raidkon.unified.fs.ufsr`)

Подпакет FS по [ufsr/](../../../docs/ufsr/README.md). Эталон: `php/src/inc/fs/provider/ufsr/`.

| Компонент | Целевое решение |
|-----------|-----------------|
| Формат v2 read/write | `struct`, `mmap`; порт `Wire`, `IndexReader`, clusters/pages |
| `UfsrFs` | реализует `Fs` ABC; mount через `FsRegistry` |
| `initRegistryFiles` / pack | CLI или `ImagePacker` — [packing.md](../../../docs/ufsr/packing.md) |
| Sidecar lock | `fcntl.flock` — [freelist.md](../../../docs/ufsr/freelist.md) |

**Polyfill:** не отдельный runtime; `UfsrFs` — backend внутри `fs`, без вызова через Service Bridge как замена локального API.

---

## Exec (`raidkon.unified.exec`)

Целевой пакет по [exec/](../../../docs/exec/README.md). Эталон: `php/src/inc/exec/`, `php/src/inc/polyfill/exec/`.

| Контракт | Целевое решение |
|----------|-----------------|
| `Execute`, `Option`, `ExecuteMode` | `asyncio.create_subprocess_exec` / `create_subprocess_shell` |
| `ExecuteResponse` | exit code + stdout/stderr как `bytes` или stream snapshot |
| `ExecuteProcess`, `ProcessPipes` | живой процесс; pipes → `StreamInterface` |
| `ExecuteRegistry` | хуки до/после spawn |
| `ExecuteSpecCompiler` | парсер shell vs argv (порт логики PHP `parser/`) |

**Polyfill:** `exec/polyfill/` — обёртки над `subprocess` / `asyncio.subprocess`, унифицирующие семантику с контрактом (не замена `asyncio`, а выравнивание API). `ProxyStream` из stream — inject stdin ([exec/registry.md](../../../docs/exec/registry.md)).

---

## Deprecated / socket_bridge

Целевое состояние — **отсутствие** shim-слоёв ([drop.md](drop.md)):

- нет пакета `raidkon.unified.socket_bridge`;
- нет `raidkon.unified.deprecated`;
- единственные пути: `service_bridge`, `async_`, `stream`, `fs`, `fs.ufsr`, `exec`.

Переходный период (до удаления): `socket_bridge` и `deprecated` — thin re-export с `DeprecationWarning`, без собственной логики.

---

## Целевая структура пакета

```text
raidkon/unified/
├── async_/           TransportPromise, timeout, sleep, combinators
├── stream/           StreamInterface, adapters
├── fs/               Path, Entity, Finder, registries
│   └── ufsr/         UfsrFs, format 0.0.1
├── exec/             Execute, ExecuteProcess, registry
└── service_bridge/   Client, Server (L2 поверх stream)
```

| Раздел | Нативный runtime Python | Polyfill / адаптер |
|--------|-------------------------|-------------------|
| Async | asyncio | не нужен (контрактные классы поверх Future) |
| Stream | asyncio streams, io | адаптеры в `stream/` |
| FS | pathlib, os | dispatch + host backend |
| UFSR | mmap, struct | pure Python backend |
| Exec | asyncio.subprocess | spec-aligned wrappers |
