# raidkon-unified/sdk/py

Python SDK (`raidkon-unified`), asyncio, backend-only.

Документация SDK: [`docs/README.md`](docs/README.md).

## Layout (`src/raidkon/unified/`)

| Namespace | Package | Содержимое |
|-----------|---------|------------|
| `service_bridge` | `service_bridge/` | Client, Server, protocol |
| `async` | `async_/` | `TransportPromise`, `CallPromise` — реализация `PromiseInterface` / `CallPromiseInterface` |
| `stream` | `stream/` | placeholder |
| `deprecated` | `deprecated/` | алиасы; `socket_bridge/` — shim |

```bash
cd ext/raidkon-unified/sdk/py
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
PYTHONPATH=src .venv/bin/pytest tests/ -v
```
