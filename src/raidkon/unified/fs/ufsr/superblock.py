from __future__ import annotations

from dataclasses import dataclass

from . import constants as C
from .image import Image
from . import wire as W


@dataclass(slots=True)
class Superblock:
    root_page_offset: int
    index_page_offset: int
    clusters_length: int
    free_dirs_cluster_offset: int
    free_files_cluster_offset: int
    size: int

    @classmethod
    def read(cls, image: Image) -> "Superblock":
        raw = image.read(0, C.SUPERBLOCK_SIZE)
        if len(raw) != C.SUPERBLOCK_SIZE or raw[:4] != C.MAGIC:
            raise RuntimeError("invalid UFSR superblock")
        if W.u32le(raw, 4) != C.FORMAT_VERSION:
            raise RuntimeError("unsupported UFSR format version")
        return cls(
            root_page_offset=W.u64le(raw, 8),
            index_page_offset=W.u64le(raw, 16),
            clusters_length=W.u64le(raw, 24),
            free_dirs_cluster_offset=W.u64le(raw, 32),
            free_files_cluster_offset=W.u64le(raw, 40),
            size=W.u64le(raw, 48),
        )

    def write(self, image: Image) -> None:
        raw = (
            C.MAGIC
            + W.pack_u32le(C.FORMAT_VERSION)
            + W.pack_u64le(self.root_page_offset)
            + W.pack_u64le(self.index_page_offset)
            + W.pack_u64le(self.clusters_length)
            + W.pack_u64le(self.free_dirs_cluster_offset)
            + W.pack_u64le(self.free_files_cluster_offset)
            + W.pack_u64le(self.size)
        )
        image.write(0, raw)

    def data_region_start(self) -> int:
        return C.CLUSTERS_OFFSET + self.clusters_length + (2 * C.FREE_LIST_REGION_SIZE)

    def with_index_page_offset(self, offset: int) -> "Superblock":
        return Superblock(
            self.root_page_offset,
            offset,
            self.clusters_length,
            self.free_dirs_cluster_offset,
            self.free_files_cluster_offset,
            self.size,
        )

    def with_size(self, size: int) -> "Superblock":
        return Superblock(
            self.root_page_offset,
            self.index_page_offset,
            self.clusters_length,
            self.free_dirs_cluster_offset,
            self.free_files_cluster_offset,
            size,
        )
