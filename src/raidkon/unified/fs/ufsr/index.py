from __future__ import annotations

from dataclasses import dataclass

from . import constants as C
from . import wire as W
from .clusters import ClustersBlock
from .image import Image
from .pages import PageLayout


@dataclass(slots=True)
class IndexHeader:
    type_index: int
    path_hash_seed: int
    bucket_count: int
    min_hash: int
    max_hash: int
    bucket_table_offset: int


@dataclass(slots=True)
class IndexRecord:
    offset: int
    hash: int
    path: str
    parent_offset: int
    inner_parent_offset: int
    content_offset: int


class IndexBuckets:
    @staticmethod
    def first_region_bytes(page: PageView) -> int:
        return page.content_size - C.INDEX_HEADER_SIZE

    @staticmethod
    def data_byte_offset(
        image: Image,
        clusters: ClustersBlock,
        index_page_offset: int,
        data_byte_offset: int,
    ) -> int:
        cursor = index_page_offset
        first = True
        while True:
            page = PageLayout.read(image, clusters, cursor)
            region_start = page.content_offset + C.INDEX_HEADER_SIZE if first else page.content_offset
            region_bytes = IndexBuckets.first_region_bytes(page) if first else page.content_size
            first = False
            if data_byte_offset < region_bytes:
                return region_start + data_byte_offset
            data_byte_offset -= region_bytes
            if page.next_offset == 0:
                raise RuntimeError("index bucket offset out of range")
            cursor = page.next_offset

    @staticmethod
    def read_at(
        image: Image,
        clusters: ClustersBlock,
        index_page_offset: int,
        bucket_index: int,
    ) -> dict[str, int]:
        abs_offset = IndexBuckets.data_byte_offset(
            image, clusters, index_page_offset, bucket_index * C.BUCKET_SIZE
        )
        raw = image.read(abs_offset, C.BUCKET_SIZE)
        return {"hash": W.u64le(raw, 0), "record_offset": W.u64le(raw, 8)}

    @staticmethod
    def read_all(
        image: Image,
        clusters: ClustersBlock,
        index_page_offset: int,
        count: int,
    ) -> list[dict[str, int]]:
        return [
            IndexBuckets.read_at(image, clusters, index_page_offset, i) for i in range(count)
        ]

    @staticmethod
    def write_all(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        index_page_offset: int,
        buckets: list[dict[str, int]],
    ) -> Superblock:
        blob = b"".join(
            W.pack_u64le(b["hash"]) + W.pack_u64le(b["record_offset"]) for b in buckets
        )
        return IndexBuckets._write_blob(image, clusters, superblock, index_page_offset, blob)

    @staticmethod
    def sequential_page_count(
        clusters: ClustersBlock,
        page_type: int,
        cluster_type: int,
        first_page_prefix_len: int,
        blob_len: int,
    ) -> int:
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        header_size = PageLayout.header_size(page_type, clusters, False)
        cont_header = PageLayout.header_size(page_type, clusters, True)
        first_cap = page_size - header_size - first_page_prefix_len
        cont_cap = page_size - cont_header
        blob = b"\0" * blob_len if blob_len > 0 else b""
        return len(IndexBuckets._split_blob(blob, first_cap, cont_cap))

    @staticmethod
    def write_chain_sequential(
        image: Image,
        clusters: ClustersBlock,
        page_type: int,
        cluster_type: int,
        cursor: int,
        first_page_prefix: bytes,
        blob: bytes,
    ) -> tuple[int, int]:
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        header_size = PageLayout.header_size(page_type, clusters, False)
        cont_header = PageLayout.header_size(page_type, clusters, True)
        first_cap = page_size - header_size - len(first_page_prefix)
        cont_cap = page_size - cont_header
        chunks = IndexBuckets._split_blob(blob, first_cap, cont_cap)
        offsets = [cursor]
        for i in range(1, len(chunks)):
            offsets.append(offsets[i - 1] + page_size)
        IndexBuckets._encode_chain(
            image, clusters, page_type, cluster_type, offsets, chunks, first_page_prefix
        )
        return cursor, offsets[-1] + page_size

    @staticmethod
    def plan_record_chunks(
        clusters: ClustersBlock,
        page_type: int,
        cluster_type: int,
        first_page_prefix: bytes,
        records: list[bytes],
    ) -> list[bytes]:
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        header_size = PageLayout.header_size(page_type, clusters, False)
        cont_header = PageLayout.header_size(page_type, clusters, True)
        first_cap = page_size - header_size - len(first_page_prefix)
        cont_cap = page_size - cont_header
        max_record = max((len(r) for r in records), default=0)
        if max_record > cont_cap:
            raise RuntimeError("directory child record exceeds page capacity")
        blob_chunks: list[bytes] = []
        current = b""
        capacity = first_cap
        for record in records:
            if not record:
                continue
            if len(current) + len(record) > capacity:
                if current:
                    blob_chunks.append(current)
                current = record
                capacity = cont_cap
                continue
            current += record
        if current:
            blob_chunks.append(current)
        return blob_chunks or [b""]

    @staticmethod
    def packed_chain_children_end_offset(
        clusters: ClustersBlock,
        page_type: int,
        cluster_type: int,
        page_offset: int,
        first_page_prefix_len: int,
        record_chunks: list[bytes],
    ) -> int:
        header_size = PageLayout.header_size(page_type, clusters, False)
        if not record_chunks or (record_chunks == [b""] and record_chunks[0] == b""):
            return page_offset + header_size + first_page_prefix_len
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        last_idx = len(record_chunks) - 1
        last_chunk = record_chunks[last_idx]
        if last_idx == 0:
            return page_offset + header_size + first_page_prefix_len + len(last_chunk)
        last_page_offset = page_offset + last_idx * page_size
        cont_header = PageLayout.header_size(page_type, clusters, True)
        return last_page_offset + cont_header + len(last_chunk)

    @staticmethod
    def write_record_chain_sequential(
        image: Image,
        clusters: ClustersBlock,
        page_type: int,
        cluster_type: int,
        cursor: int,
        first_page_prefix: bytes,
        records: list[bytes],
    ) -> tuple[int, int]:
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        blob_chunks = IndexBuckets.plan_record_chunks(
            clusters, page_type, cluster_type, first_page_prefix, records
        )
        offsets = [cursor]
        for i in range(1, len(blob_chunks)):
            offsets.append(offsets[i - 1] + page_size)
        IndexBuckets._encode_chain(
            image, clusters, page_type, cluster_type, offsets, blob_chunks, first_page_prefix
        )
        return cursor, offsets[-1] + page_size

    @staticmethod
    def _write_blob(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        index_page_offset: int,
        bucket_blob: bytes,
    ) -> Superblock:
        from .freelist import FreeListAllocator, FreeRange, FreeRangeList

        first_page = PageLayout.read(image, clusters, index_page_offset)
        header_prefix = image.read(first_page.content_offset, C.INDEX_HEADER_SIZE)
        old_continuations = IndexBuckets._collect_continuation_offsets(
            image, clusters, index_page_offset
        )
        page_type = C.PAGE_TYPE_FILE
        cluster_type = first_page.cluster_type
        page_size = first_page.page_size_bytes
        header_size = PageLayout.header_size(page_type, clusters, False)
        cont_header = PageLayout.header_size(page_type, clusters, True)
        first_cap = page_size - header_size - C.INDEX_HEADER_SIZE
        cont_cap = page_size - cont_header
        chunks = IndexBuckets._split_blob(bucket_blob, first_cap, cont_cap)
        need_pages = len(chunks)
        have_pages = 1 + len(old_continuations)
        offsets = [index_page_offset]
        if need_pages > have_pages:
            for i in range(1, have_pages):
                offsets.append(old_continuations[i - 1])
            last_offset = offsets[-1]
            last_page = PageLayout.read(image, clusters, last_offset)
            for _ in range(need_pages - have_pages):
                new_page_offset = last_offset + last_page.page_size_bytes
                if new_page_offset + last_page.page_size_bytes > superblock.size:
                    superblock = FreeListAllocator.grow_image(
                        image, clusters, superblock, "file", last_page.page_size_bytes
                    )
                offsets.append(new_page_offset)
                last_offset = new_page_offset
        elif need_pages <= len(old_continuations):
            for i in range(1, need_pages):
                offsets.append(old_continuations[i - 1])
            for i in range(need_pages - 1, len(old_continuations)):
                off = old_continuations[i]
                page = PageLayout.read(image, clusters, off)
                FreeRangeList.append(
                    image,
                    clusters,
                    superblock,
                    "file",
                    FreeRange(off, off + page.page_size_bytes),
                )
        else:
            for i in range(1, need_pages):
                offsets.append(old_continuations[i - 1])
        IndexBuckets._encode_chain(
            image, clusters, page_type, cluster_type, offsets, chunks, header_prefix
        )
        return superblock

    @staticmethod
    def _collect_continuation_offsets(
        image: Image, clusters: ClustersBlock, index_page_offset: int
    ) -> list[int]:
        out: list[int] = []
        page = PageLayout.read(image, clusters, index_page_offset)
        cursor = page.next_offset
        while cursor != 0:
            out.append(cursor)
            cursor = PageLayout.read(image, clusters, cursor).next_offset
        return out

    @staticmethod
    def _split_blob(blob: bytes, first_cap: int, cont_cap: int) -> list[bytes]:
        if not blob:
            return [b""]
        chunks = [blob[:first_cap]]
        rest = blob[len(chunks[0]) :]
        while rest:
            chunk = rest[:cont_cap]
            chunks.append(chunk)
            rest = rest[len(chunk) :]
        return chunks

    @staticmethod
    def _encode_chain(
        image: Image,
        clusters: ClustersBlock,
        page_type: int,
        cluster_type: int,
        offsets: list[int],
        chunks: list[bytes],
        header_prefix: bytes,
    ) -> None:
        for i, chunk in enumerate(chunks):
            next_off = offsets[i + 1] if i + 1 < len(chunks) else 0
            if i == 0:
                content = header_prefix + chunk
                page = PageLayout.encode_first_page(
                    page_type, cluster_type, clusters, next_off, content
                )
            else:
                page = PageLayout.encode_continuation_page(
                    offsets[0], clusters, page_type, cluster_type, next_off, chunk
                )
            image.write(offsets[i], page)


class IndexReader:
    @staticmethod
    def read_header(image: Image, clusters: ClustersBlock, index_page_offset: int) -> IndexHeader:
        page = PageLayout.read(image, clusters, index_page_offset)
        content = image.read(page.content_offset, min(page.content_size, C.INDEX_HEADER_SIZE))
        return IndexHeader(
            type_index=W.u8(content, 0) & 0x0F,
            path_hash_seed=W.u64le(content, 4),
            bucket_count=W.u64le(content, 12),
            min_hash=W.u64le(content, 20),
            max_hash=W.u64le(content, 28),
            bucket_table_offset=page.content_offset + C.INDEX_HEADER_SIZE,
        )

    @staticmethod
    def find_record_offset(
        image: Image,
        clusters: ClustersBlock,
        index_page_offset: int,
        hash_value: int,
    ) -> int | None:
        header = IndexReader.read_header(image, clusters, index_page_offset)
        if header.type_index != C.TYPE_INDEX_SORTED_HASH:
            return None
        if hash_value < header.min_hash or hash_value > header.max_hash or header.bucket_count == 0:
            return None
        low = 0
        high = header.bucket_count - 1
        while low <= high:
            mid = (low + high) // 2
            bucket = IndexBuckets.read_at(image, clusters, index_page_offset, mid)
            bucket_hash = bucket["hash"]
            if bucket_hash == hash_value:
                return bucket["record_offset"]
            if bucket_hash < hash_value:
                low = mid + 1
            else:
                high = mid - 1
        return None

    @staticmethod
    def read_record(image: Image, record_offset: int) -> IndexRecord:
        prefix = image.read(record_offset, 16)
        hash_value = W.u64le(prefix, 0)
        path_size = W.u64le(prefix, 8)
        full = image.read(record_offset, 40 + path_size)
        path = full[16 : 16 + path_size].decode("utf-8", errors="replace")
        base = 16 + path_size
        return IndexRecord(
            offset=record_offset,
            hash=hash_value,
            path=path,
            parent_offset=W.u64le(full, base),
            inner_parent_offset=W.u64le(full, base + 8),
            content_offset=W.u64le(full, base + 16),
        )


from .pages import PageLayout, PageView  # noqa: E402
from .superblock import Superblock  # noqa: E402
