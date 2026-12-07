from __future__ import annotations

import math
from dataclasses import dataclass

from . import constants as C
from .image import Image
from .superblock import Superblock


@dataclass(slots=True)
class ClustersBlock:
    dir_sizes_kib: list[int]
    file_sizes_kib: list[int]
    dun_bits: int
    fun_bits: int

    @classmethod
    def from_image(cls, image: Image, superblock: Superblock) -> "ClustersBlock":
        raw = image.read(C.CLUSTERS_OFFSET, superblock.clusters_length)
        return cls.from_string(raw)

    @classmethod
    def from_string(cls, raw: bytes) -> "ClustersBlock":
        parts = raw.split(b";", 1)
        dir_part = parts[0].decode("ascii", errors="replace") if parts else ""
        file_part = parts[1].decode("ascii", errors="replace") if len(parts) > 1 else ""
        dir_sizes = cls._parse_part(dir_part)
        file_sizes = cls._parse_part(file_part)
        return cls(
            dir_sizes,
            file_sizes,
            cls._bits_for_count(len(dir_sizes)),
            cls._bits_for_count(len(file_sizes)),
        )

    def serialize(self) -> bytes:
        return (
            self._format_part(self.dir_sizes_kib).encode()
            + b";"
            + self._format_part(self.file_sizes_kib).encode()
        )

    @staticmethod
    def _parse_part(part: str) -> list[int]:
        if not part:
            return []
        return [int(token) for token in part.split(".") if token]

    @staticmethod
    def _format_part(sizes: list[int]) -> str:
        return ".".join(str(v) for v in sizes)

    @staticmethod
    def _bits_for_count(count: int) -> int:
        if count <= 1:
            return 1
        return math.ceil(math.log2(count))

    def dir_type_bytes(self) -> int:
        return (self.dun_bits + 7) // 8

    def file_type_bytes(self) -> int:
        return (self.fun_bits + 7) // 8

    def page_size_bytes(self, page_type: int, cluster_type: int) -> int:
        sizes = self.dir_sizes_kib if page_type == C.PAGE_TYPE_DIR else self.file_sizes_kib
        if cluster_type < 0 or cluster_type >= len(sizes):
            raise RuntimeError("invalid cluster_type")
        return sizes[cluster_type] * 1024

    def pick_dir_cluster(self, need_content_bytes: int, header_bytes: int) -> int:
        return self._pick_cluster(self.dir_sizes_kib, need_content_bytes + header_bytes)

    def pick_file_cluster(self, payload_bytes: int, header_bytes: int) -> int:
        return self._pick_cluster(self.file_sizes_kib, payload_bytes + header_bytes)

    @staticmethod
    def _pick_cluster(sizes_kib: list[int], need_bytes: int) -> int:
        for index, kib in enumerate(sizes_kib):
            if kib * 1024 >= need_bytes:
                return index
        if not sizes_kib:
            raise RuntimeError("empty cluster list")
        return len(sizes_kib) - 1
