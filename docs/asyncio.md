# Asyncio и `async_`

Python реализует контракт [`raidkon.unified.async`](../../../docs/async/README.md) через пакет **`raidkon.unified.async_`**: имя `async` в Python — зарезервированное слово, поэтому в import path используется суффикс `_` (как зафиксировано в [async/README.md](../../../docs/async/README.md#namespace)).

Async-слой — **общий для всего SDK**: Service Bridge (`send`/`call`), Stream (async read/write), FS (async `open`/`finder`), Exec (ожидание процессов и pipes), UFSR (параллельная запись). Отдельного «bridge-only async» нет.

## Маппинг: interface → реализация

| Контракт (interface) | Реализация (polyfill) | Файл |
|----------------------|----------------------|------|
| `PromiseInterface<T>` | `TransportPromise` | `async_/promise.py` |
| `PromiseInterface<T>` (awaitable) | `AwaitablePromise` | наследник с `__await__` |
| `CallPromiseInterface<T>` | `CallPromise` | + `cancel()` / `set_cancel()` |
| `timeout(promise, ms?)` | `wait_for` → **`timeout`** | переименовать ([drop.md](drop.md)) |
| `sleep(ms)` | — | 📋 `asyncio.sleep` |
| `CallRejectedError` (bridge) | `RejectError` | в `async_`, не в иерархии `ServiceBridgeError` |

### TransportPromise → asyncio

`TransportPromise` — тонкая обёртка над `asyncio.Future` текущего running loop:

| Метод контракта | Реализация |
|-----------------|------------|
| `isPending()` / `isFulfilled()` / `isRejected()` | состояние `Future` |
| `data()` / `error()` | `result()` / `exception()` с guard |
| `fulfill()` / `reject()` | `set_result()` / `set_exception()` |
| ожидание settle | `await promise` через `AwaitablePromise` или `await timeout(promise)` |

```python
from raidkon.unified.async_ import CallPromise, wait_for

p: CallPromise = client.call({"id": 1})
result = await wait_for(p, 5000)   # целевое имя: timeout(p, 5000)
```

`wait_for` при `timeout_ms <= 0` делегирует в `await fut` без лимита; при `> 0` — `asyncio.wait_for(fut, seconds)`.

Вспомогательная `await_fut(fut, timeout_ms)` — утилита для «голых» `asyncio.Future`, не часть публичного контракта async-слоя.

## CallPromiseInterface и отмена

По [promise.md](../../../docs/async/promise.md) и [operations.md](../../../docs/socket-bridge/operations.md):

| Правило spec | Python сейчас | Целевое |
|--------------|---------------|---------|
| `cancel()` → `CallCancelledError` | `cancel()` отменяет внутренний `asyncio.Task` | reject `PromiseInterface` с `CallCancelledError` |
| повторный `cancel()` — no-op | частично | полное соответствие |
| wire `call.cancel` | `Client.call()` регистрирует coroutine через `set_cancel` | оставить; связать с `cancel()` |

Сейчас `Client` при `ClientOption.timeout > 0` автоматически планирует отправку `OP_CALL_CANCEL` по таймеру — это **не** эквивалент `timeout()` из async-слоя; целевое разделение: таймаут только через `timeout()`, опция Client — удалить ([drop.md](drop.md)).

## Исключения

| Spec | Python |
|------|--------|
| `AsyncError` | — |
| `TimeoutError` | `asyncio.TimeoutError` (не подкласс spec) |
| `CallCancelledError` | — |
| reject call на wire | `RejectError(code, message, meta?)` |

`RejectError` используется и Client (`OP_CALL_REJECT`), и Server (`CallEvent.reject`). В spec отклонение RPC — `CallRejectedError` из Service Bridge; при выравнивании — разделить слои.

## Комбинаторы

Контракты [`all`](../../../docs/async/combinators.md), `allSettled`, `any`, `race` — **не реализованы**. Целевое состояние:

- модуль `raidkon.unified.async_.combinators` (или re-export из `async_.__init__`);
- `all` при reject отменяет остальные `CallPromiseInterface` в наборе;
- реализация через `asyncio.gather` / `asyncio.wait` с адаптацией к `TransportPromise`, не к сырому `asyncio.Task`.

Комбинаторы понадобятся и вне bridge — например, параллельный `Finder` или несколько `Execute.run()` ([exec/api.md](../../../docs/exec/api.md)).

## Именование пакета

| Уровень | Имя |
|---------|-----|
| Документация / spec | `raidkon.unified.async` |
| `import` в Python | `raidkon.unified.async_` |
| PyPI / pyproject | пакет `raidkon-unified`, подпакет `raidkon.unified` |

В docstring пакета (`async_/__init__.py`) указано логическое имя `raidkon.unified.async` — это канон для кросс-языковых ссылок.

## Связь с Service Bridge

| Bridge API | Возвращаемый async-тип |
|------------|------------------------|
| `Client.send()` | `AwaitablePromise` → `PromiseInterface<boolean>` |
| `Client.call()` | `CallPromise` → `CallPromiseInterface` |
| `Client.await_sends()` | ожидание очереди send через `wait_for` (→ `timeout`) |

Детали wire и семантики send/call — [socket-bridge/](../../../docs/socket-bridge/README.md).

## Связь с FS, Stream, Exec

| Раздел | Использование async_ |
|--------|----------------------|
| [stream/](../../../docs/stream/README.md) | async `read`/`write` на `StreamInterface`; bridge L1 |
| [fs/](../../../docs/fs/README.md) | опциональные async-обёртки `Entity` / `Finder`; `open()` + stream |
| [exec/](../../../docs/exec/README.md) | `Execute.run()` как async; `timeout()` на долгие команды |
| [ufsr/](../../../docs/ufsr/README.md) | координация записи, lock sidecar |

Платформенный runtime — **asyncio**; отдельный polyfill EventLoop не нужен ([polyfill.md](polyfill.md)).

## План доделок (async_)

| # | Задача | Приоритет | Статус |
|---|--------|-----------|--------|
| 1 | Переименовать `wait_for` → `timeout` | P0 | 📋 |
| 2 | Добавить `sleep(ms)` | P1 | 📋 |
| 3 | `CallCancelledError` при `cancel()` | P1 | 📋 |
| 4 | Комбинаторы `all`, `allSettled`, `any`, `race` | P1 | 📋 |
| 5 | ABC/protocol `PromiseInterface`, `CallPromiseInterface` в `async_` | P2 | 📋 |
| 6 | Убрать `ClientOption.timeout` (таймаут только через `timeout()`) | P2 | 📋 |
