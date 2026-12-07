from __future__ import annotations

from . import wire as W
from .clusters import ClustersBlock
from .freelist import FreeListAllocator
from .image import Image
from .index import IndexBuckets, IndexReader
from .path_hasher import PathHasher
from .superblock import Superblock


class IndexWriter:
    @staticmethod
    def allocate_record(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        path: str,
    ) -> int:
        size = 40 + len(path.encode())
        return FreeListAllocator.allocate(image, clusters, superblock, "file", size)

    @staticmethod
    def write_record(
        image: Image,
        record_offset: int,
        path: str,
        seed: int,
        parent_offset: int,
        inner_parent_offset: int,
        content_offset: int,
    ) -> None:
        path_b = path.encode()
        hash_value = PathHasher.hash(path, seed)
        blob = (
            W.pack_u64le(hash_value)
            + W.pack_u64le(len(path_b))
            + path_b
            + W.pack_u64le(parent_offset)
            + W.pack_u64le(inner_parent_offset)
            + W.pack_u64le(content_offset)
        )
        image.write(record_offset, blob)

    @staticmethod
    def insert(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        path: str,
        parent_offset: int,
        child_offset: int,
        content_offset: int,
    ) -> Superblock:
        if superblock.index_page_offset == 0:
            return superblock
        header = IndexReader.read_header(image, clusters, superblock.index_page_offset)
        hash_value = PathHasher.hash(path, header.path_hash_seed)
        record_offset = IndexWriter.allocate_record(image, clusters, superblock, path)
        IndexWriter.write_record(
            image,
            record_offset,
            path,
            header.path_hash_seed,
            parent_offset,
            child_offset - parent_offset,
            content_offset,
        )
        buckets = IndexBuckets.read_all(
            image, clusters, superblock.index_page_offset, header.bucket_count
        )
        buckets.append({"hash": hash_value, "record_offset": record_offset})
        buckets.sort(key=lambda b: b["hash"])
        return IndexWriter._rewrite_buckets(image, clusters, superblock, buckets)

    @staticmethod
    def remove(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        path: str,
    ) -> Superblock:
        if superblock.index_page_offset == 0:
            return superblock
        header = IndexReader.read_header(image, clusters, superblock.index_page_offset)
        hash_value = PathHasher.hash(path, header.path_hash_seed)
        buckets = [
            b
            for b in IndexBuckets.read_all(
                image, clusters, superblock.index_page_offset, header.bucket_count
            )
            if b["hash"] != hash_value
        ]
        return IndexWriter._rewrite_buckets(image, clusters, superblock, buckets)

    @staticmethod
    def _rewrite_buckets(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        buckets: list[dict[str, int]],
    ) -> Superblock:
        superblock = IndexBuckets.write_all(
            image, clusters, superblock, superblock.index_page_offset, buckets
        )
        page = __import__(
            "raidkon.unified.fs.ufsr.pages", fromlist=["PageLayout"]
        ).PageLayout.read(image, clusters, superblock.index_page_offset)
        image.write(page.content_offset + 12, W.pack_u64le(len(buckets)))
        if not buckets:
            image.write(page.content_offset + 20, W.pack_u64le(0))
            image.write(page.content_offset + 28, W.pack_u64le(0))
            return superblock
        image.write(page.content_offset + 20, W.pack_u64le(buckets[0]["hash"]))
        image.write(page.content_offset + 28, W.pack_u64le(buckets[-1]["hash"]))
        return superblock
