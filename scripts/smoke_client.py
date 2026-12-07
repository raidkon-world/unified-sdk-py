#!/usr/bin/env python3
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from raidkon.unified.service_bridge import Client, ClientOption


async def main() -> None:
    sock = sys.argv[1]
    client = await Client.connect(ClientOption(socket=sock))
    res = await client.call({"ping": 1})
    if res.get("lang") != "py":
        raise SystemExit(f"bad response: {res}")
    await client.close()
    print("ok")


if __name__ == "__main__":
    asyncio.run(main())
