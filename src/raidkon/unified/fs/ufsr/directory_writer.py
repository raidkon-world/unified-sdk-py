from __future__ import annotations

from . import constants as C
from . import wire as W
from .child_record import ChildRecord
from .clusters import ClustersBlock
from .directory import DirectoryReader
from .freelist import FreeListAllocator, SidecarLocks
from .image import Image
from .pages import PageLayout
from .resolver import PathResolver
from .superblock import Superblock


class DirectoryWriter:
    @staticmethod
    def end_offset_field_abs(image: Image, clusters: ClustersBlock, parent_page_offset: int) -> int:
        header = DirectoryReader.read_header(image, clusters, parent_page_offset)
        page = PageLayout.read(image, clusters, parent_page_offset)
        parent_path_size = len(header.parent_path.encode())
        return page.content_offset + 8 + parent_path_size

    @staticmethod
    def reserve_child(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        parent_page_offset: int,
        child_size: int,
    ) -> int:
        if not SidecarLocks.acquire_dirent_lock(image, parent_page_offset):
            raise RuntimeError("dirent lock failed")
        try:
            field = DirectoryWriter.end_offset_field_abs(image, clusters, parent_page_offset)
            end_offset = W.u64le(image.read(field, 8), 0)
            child_offset = end_offset
            new_end = end_offset + child_size
            DirectoryWriter.ensure_children_capacity(
                image, clusters, superblock, parent_page_offset, new_end
            )
            image.write(field, W.pack_u64le(new_end))
            return child_offset
        finally:
            SidecarLocks.release_dirent_lock(image, parent_page_offset)

    @staticmethod
    def ensure_children_capacity(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        parent_page_offset: int,
        required_end_offset: int,
    ) -> None:
        while (
            DirectoryWriter.children_physical_end(image, clusters, parent_page_offset)
            < required_end_offset
        ):
            cursor = parent_page_offset
            last_offset = parent_page_offset
            while True:
                page = PageLayout.read(image, clusters, cursor)
                last_offset = cursor
                if page.next_offset == 0:
                    break
                cursor = page.next_offset
            last_page = PageLayout.read(image, clusters, last_offset)
            new_page_offset = last_offset + last_page.page_size_bytes
            if new_page_offset + last_page.page_size_bytes > superblock.size:
                superblock = FreeListAllocator.grow_image(
                    image, clusters, superblock, "dir", last_page.page_size_bytes
                )
            next_field_offset = (
                last_offset + 9
                if last_page.is_continuation
                else last_offset + 1 + clusters.dir_type_bytes()
            )
            image.write(next_field_offset, W.pack_u64le(new_page_offset))
            continuation = PageLayout.encode_continuation_page(
                parent_page_offset,
                clusters,
                C.PAGE_TYPE_DIR,
                last_page.cluster_type,
                0,
                b"",
            )
            image.write(new_page_offset, continuation)

    @staticmethod
    def children_physical_end(
        image: Image, clusters: ClustersBlock, parent_page_offset: int
    ) -> int:
        cursor = parent_page_offset
        end = 0
        first = True
        while True:
            page = PageLayout.read(image, clusters, cursor)
            if first:
                header = DirectoryReader.read_header(image, clusters, cursor)
                end = max(end, header.children_start)
                first = False
            end = max(end, page.content_offset + page.content_size)
            if page.next_offset == 0:
                break
            cursor = page.next_offset
        return end

    @staticmethod
    def write_bytes(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        parent_page_offset: int,
        absolute_offset: int,
        data: bytes,
    ) -> None:
        DirectoryWriter.ensure_children_capacity(
            image, clusters, superblock, parent_page_offset, absolute_offset + len(data)
        )
        cursor = parent_page_offset
        first = True
        remaining = data
        write_at = absolute_offset
        while remaining:
            page = PageLayout.read(image, clusters, cursor)
            region_start = (
                DirectoryReader.read_header(image, clusters, cursor).children_start
                if first
                else page.content_offset
            )
            region_end = page.content_offset + page.content_size
            first = False
            if write_at >= region_end:
                cursor = page.next_offset
                continue
            if write_at < region_start:
                write_at = region_start
            take = min(len(remaining), region_end - write_at)
            image.write(write_at, remaining[:take])
            remaining = remaining[take:]
            write_at += take
            if not remaining:
                break
            cursor = page.next_offset

    @staticmethod
    def list_active_child_names(
        image: Image, clusters: ClustersBlock, dir_page_offset: int
    ) -> list[str]:
        names: list[str] = []

        def _consumer(child: ChildRecord) -> None:
            names.append(child.name)

        DirectoryReader.each_child(image, clusters, dir_page_offset, _consumer)
        return names

    @staticmethod
    def parent_page_for_internal(
        image: Image,
        superblock: Superblock,
        clusters: ClustersBlock,
        internal_path: str,
    ) -> int:
        from .paths import InternalPath

        parent = InternalPath.dirname(internal_path)
        if parent == "":
            return superblock.root_page_offset
        entry, _ = PathResolver.resolve(
            image, superblock, clusters, parent, True, False
        )
        if entry is None or not entry.is_dir():
            raise RuntimeError("parent directory missing")
        return entry.content_offset
