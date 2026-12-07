from __future__ import annotations

from dataclasses import dataclass

from . import constants as C
from .child_record import ChildRecord
from .clusters import ClustersBlock
from .freelist import FreeListAllocator
from .image import Image
from .pages import PageLayout
from .resolver import ResolvedEntry
from .superblock import Superblock


@dataclass(slots=True)
class PayloadPlan:
    cluster_type: int
    page_type: int
    pages: int
    total_bytes: int
    page_offsets: list[int]


class PayloadWriter:
    @staticmethod
    def plan_chain(clusters: ClustersBlock, page_type: int, data_length: int) -> dict[str, int]:
        header_size = PageLayout.header_size(page_type, clusters, False)
        cont_header = PageLayout.header_size(page_type, clusters, True)
        list_type = clusters.dir_sizes_kib if page_type == C.PAGE_TYPE_DIR else clusters.file_sizes_kib
        cluster_type = 0
        for index, kib in enumerate(list_type):
            page_size = kib * 1024
            if page_size - header_size >= data_length:
                cluster_type = index
                break
            cluster_type = index
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        first_cap = page_size - header_size
        cont_cap = page_size - cont_header
        if data_length <= first_cap:
            return {"cluster_type": cluster_type, "pages": 1, "need_bytes": page_size}
        remaining = data_length - first_cap
        extra = (remaining + cont_cap - 1) // cont_cap
        return {
            "cluster_type": cluster_type,
            "pages": 1 + extra,
            "need_bytes": page_size * (1 + extra),
        }

    @staticmethod
    def allocate_and_write(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        page_type: int,
        data: bytes,
        exclude_start: int | None = None,
        exclude_end: int | None = None,
    ) -> PayloadPlan:
        plan = PayloadWriter.plan_chain(clusters, page_type, len(data))
        cluster_type = plan["cluster_type"]
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        offsets: list[int] = []
        for _ in range(plan["pages"]):
            offsets.append(
                PayloadWriter._allocate_page(
                    image,
                    clusters,
                    superblock,
                    "dir" if page_type == C.PAGE_TYPE_DIR else "file",
                    page_size,
                    exclude_start,
                    exclude_end,
                )
            )
        header_size = PageLayout.header_size(page_type, clusters, False)
        cont_header = PageLayout.header_size(page_type, clusters, True)
        chain_start = offsets[0]
        cursor = 0
        for i in range(plan["pages"]):
            offset = offsets[i]
            next_off = offsets[i + 1] if i + 1 < plan["pages"] else 0
            if i == 0:
                chunk = data[: page_size - header_size]
                page = PageLayout.encode_first_page(
                    page_type, cluster_type, clusters, next_off, chunk
                )
            else:
                chunk = data[cursor : cursor + page_size - cont_header]
                page = PageLayout.encode_continuation_page(
                    chain_start, clusters, page_type, cluster_type, next_off, chunk
                )
            image.write(offset, page)
            cursor += len(chunk)
        return PayloadPlan(cluster_type, page_type, plan["pages"], len(data), offsets)

    @staticmethod
    def _allocate_page(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        list_type: str,
        page_size: int,
        exclude_start: int | None,
        exclude_end: int | None,
    ) -> int:
        for _ in range(8):
            offset = FreeListAllocator.allocate(image, clusters, superblock, list_type, page_size)
            if (
                exclude_start is None
                or exclude_end is None
                or offset + page_size <= exclude_start
                or offset >= exclude_end
            ):
                return offset
            tail = superblock.size
            FreeListAllocator.grow_image(image, clusters, superblock, list_type, page_size)
            return tail
        raise RuntimeError("cannot allocate payload outside directory children")

    @staticmethod
    def write_in_place(
        image: Image,
        clusters: ClustersBlock,
        entry: ResolvedEntry,
        data: bytes,
    ) -> None:
        child = ChildRecord.read(image, clusters, entry.child_offset)
        cursor = entry.content_offset
        remaining = data
        while remaining and cursor != 0:
            page = PageLayout.read(image, clusters, cursor)
            take = min(len(remaining), page.content_size)
            chunk = remaining[:take]
            image.write(
                page.content_offset,
                chunk + b"\0" * (page.content_size - len(chunk)),
            )
            remaining = remaining[take:]
            cursor = page.next_offset
        ChildRecord.patch_payload_meta(
            image,
            clusters,
            entry.child_offset,
            len(data),
            child.cluster_type,
            child.pages,
            entry.content_offset,
        )

    @staticmethod
    def rewrite_existing(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        entry: ResolvedEntry,
        data: bytes,
    ) -> PayloadPlan:
        page_type = (
            C.PAGE_TYPE_DIR
            if entry.is_dir()
            else C.PAGE_TYPE_SYMLINK
            if entry.is_symlink()
            else C.PAGE_TYPE_FILE
        )
        child = ChildRecord.read(image, clusters, entry.child_offset)
        plan = PayloadWriter.plan_chain(clusters, page_type, len(data))
        if plan["pages"] == child.pages and plan["cluster_type"] == child.cluster_type:
            PayloadWriter.write_in_place(image, clusters, entry, data)
            return PayloadPlan(
                child.cluster_type, page_type, child.pages, len(data), [entry.content_offset]
            )
        page_size = clusters.page_size_bytes(page_type, child.cluster_type)
        header_size = PageLayout.header_size(page_type, clusters, False)
        if len(data) <= page_size - header_size and plan["pages"] == 1 and child.pages == 1:
            PayloadWriter.write_in_place(image, clusters, entry, data)
            return PayloadPlan(child.cluster_type, page_type, 1, len(data), [entry.content_offset])
        FreeListAllocator.release_chain(
            image,
            clusters,
            superblock,
            entry.content_offset,
            child.pages,
            page_type,
            child.cluster_type,
        )
        new_plan = PayloadWriter.allocate_and_write(
            image, clusters, superblock, page_type, data
        )
        ChildRecord.patch_payload_meta(
            image,
            clusters,
            entry.child_offset,
            len(data),
            new_plan.cluster_type,
            new_plan.pages,
            new_plan.page_offsets[0],
        )
        return new_plan
