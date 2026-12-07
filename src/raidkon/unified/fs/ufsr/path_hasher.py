from __future__ import annotations

import xxhash


class PathHasher:
    @staticmethod
    def hash(internal_path: str, seed: int) -> int:
        hex_val = xxhash.xxh3_64(internal_path.encode(), seed=seed).hexdigest()
        return int(hex_val[:15], 16)
