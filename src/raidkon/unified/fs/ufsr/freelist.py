from __future__ import annotations

import glob as globmod
import os
import re
import time
from dataclasses import dataclass

from . import constants as C
from . import wire as W
from .clusters import ClustersBlock
from .image import Image
from .pages import PageLayout
from .superblock import Superblock


@dataclass(slots=True)
class FreeRange:
    start: int
    end: int

    @property
    def length(self) -> int:
        return self.end - self.start


class FreeRangeList:
    @staticmethod
    def read(image: Image, clusters: ClustersBlock, free_cluster_offset: int) -> list[FreeRange]:
        ranges: list[FreeRange] = []
        cursor = free_cluster_offset
        while cursor != 0:
            page = PageLayout.read(image, clusters, cursor)
            content = image.read(page.content_offset, page.content_size)
            pos = 0
            while pos + C.FREE_RANGE_SIZE <= len(content):
                start = W.u64le(content, pos)
                end = W.u64le(content, pos + 8)
                if start == 0 and end == 0:
                    pos += C.FREE_RANGE_SIZE
                    continue
                if start < end:
                    ranges.append(FreeRange(start, end))
                pos += C.FREE_RANGE_SIZE
            cursor = page.next_offset
        return ranges

    @staticmethod
    def write(image: Image, clusters: ClustersBlock, free_cluster_offset: int, ranges: list[FreeRange]) -> None:
        from .index import IndexBuckets

        blob = b"".join(W.pack_u64le(r.start) + W.pack_u64le(r.end) for r in ranges)
        page_type = C.PAGE_TYPE_FILE
        cluster_type = 0
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        max_pages = max(1, C.FREE_LIST_REGION_SIZE) // max(1, page_size)
        need_pages = IndexBuckets.sequential_page_count(
            clusters, page_type, cluster_type, 0, len(blob)
        )
        if need_pages > max_pages:
            raise RuntimeError("free list exceeds slot capacity")
        IndexBuckets.write_chain_sequential(
            image, clusters, page_type, cluster_type, free_cluster_offset, b"", blob
        )

    @staticmethod
    def append(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        list_type: str,
        free_range: FreeRange,
    ) -> None:
        offset = (
            superblock.free_dirs_cluster_offset
            if list_type == "dir"
            else superblock.free_files_cluster_offset
        )
        ranges = FreeRangeList.read(image, clusters, offset)
        ranges.append(free_range)
        FreeRangeList.write(image, clusters, offset, ranges)

    @staticmethod
    def read_ranges(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        list_type: str,
    ) -> list[FreeRange]:
        offset = (
            superblock.free_dirs_cluster_offset
            if list_type == "dir"
            else superblock.free_files_cluster_offset
        )
        return FreeRangeList.read(image, clusters, offset)

    @staticmethod
    def total_free_bytes(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
    ) -> int:
        total = 0
        for list_type in ("dir", "file"):
            for fr in FreeRangeList.read_ranges(image, clusters, superblock, list_type):
                total += fr.length
        return total


class SidecarLocks:
    @staticmethod
    def base_path(image: Image) -> str:
        return image.path()

    @staticmethod
    def dirent_lock_path(image: Image, parent_offset: int) -> str:
        return f"{SidecarLocks.base_path(image)}.dirent.{parent_offset}.lock"

    @staticmethod
    def freelist_lock_path(image: Image, lock_type: str, range_start: int) -> str:
        return f"{SidecarLocks.base_path(image)}.freelist.{lock_type}.{range_start}.lock"

    @staticmethod
    def reserved_prefixes(image: Image, lock_type: str) -> list[dict[str, int]]:
        pattern = f"{SidecarLocks.base_path(image)}.freelist.{lock_type}.*.lock"
        reserved: list[dict[str, int]] = []
        for path in globmod.glob(pattern):
            m = re.search(rf"\.freelist\.{re.escape(lock_type)}\.(\d+)\.lock$", path)
            if not m:
                continue
            start = int(m.group(1))
            try:
                with open(path, "rb") as fp:
                    raw = fp.read()
            except OSError:
                raw = b""
            length = W.u64le(raw, 0) if len(raw) >= 8 else 0
            if length > 0:
                reserved.append({"start": start, "end": start + length})
        return reserved

    @staticmethod
    def overlaps_reserved(start: int, length: int, reserved: list[dict[str, int]]) -> bool:
        end = start + length
        for item in reserved:
            if start < item["end"] and end > item["start"]:
                return True
        return False

    @staticmethod
    def acquire_dirent_lock(image: Image, parent_offset: int, attempts: int = 40) -> bool:
        import fcntl

        path = SidecarLocks.dirent_lock_path(image, parent_offset)
        for i in range(attempts):
            try:
                with open(path, "w+b") as fp:
                    try:
                        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        return True
                    except OSError:
                        pass
            except OSError:
                pass
            time.sleep(min(0.05 * (2**i), 2.0))
        return False

    @staticmethod
    def release_dirent_lock(image: Image, parent_offset: int) -> None:
        path = SidecarLocks.dirent_lock_path(image, parent_offset)
        try:
            os.unlink(path)
        except OSError:
            pass

    @staticmethod
    def acquire_freelist_lock(
        image: Image,
        lock_type: str,
        range_start: int,
        reserved_bytes: int,
        attempts: int = 40,
    ) -> bool:
        import fcntl

        path = SidecarLocks.freelist_lock_path(image, lock_type, range_start)
        for i in range(attempts):
            try:
                with open(path, "w+b") as fp:
                    try:
                        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except OSError:
                        time.sleep(min(0.05 * (2**i), 2.0))
                        continue
                    fp.seek(0, os.SEEK_END)
                    if fp.tell() > 0:
                        fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
                        time.sleep(0.05)
                        continue
                    fp.write(W.pack_u64le(reserved_bytes))
                    fp.flush()
                    fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
                    return True
            except OSError:
                pass
            time.sleep(min(0.05 * (2**i), 2.0))
        return False

    @staticmethod
    def release_freelist_lock(image: Image, lock_type: str, range_start: int) -> None:
        path = SidecarLocks.freelist_lock_path(image, lock_type, range_start)
        try:
            os.unlink(path)
        except OSError:
            pass

    @staticmethod
    def cleanup_locks(image: Image, clusters: ClustersBlock, superblock: Superblock) -> None:
        import fcntl

        if not image.flock(fcntl.LOCK_EX | fcntl.LOCK_NB):
            return
        base = SidecarLocks.base_path(image)
        for path in globmod.glob(f"{base}.freelist.*.lock"):
            SidecarLocks._consume_freelist_lock(image, clusters, superblock, path)
        for path in globmod.glob(f"{base}.dirent.*.lock"):
            try:
                os.unlink(path)
            except OSError:
                pass
        image.flock(fcntl.LOCK_UN)

    @staticmethod
    def _consume_freelist_lock(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        path: str,
    ) -> None:
        import fcntl

        m = re.search(r"\.freelist\.(dir|files)\.(\d+)\.lock$", path)
        if not m:
            return
        try:
            with open(path, "r+b") as fp:
                try:
                    fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    return
                raw = fp.read()
                fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            return
        list_type = "dir" if m.group(1) == "dir" else "file"
        start = int(m.group(2))
        reserved = W.u64le(raw, 0) if len(raw) >= 8 else 0
        if reserved <= 0:
            try:
                os.unlink(path)
            except OSError:
                pass
            return
        list_offset = (
            superblock.free_dirs_cluster_offset
            if list_type == "dir"
            else superblock.free_files_cluster_offset
        )
        ranges = FreeRangeList.read(image, clusters, list_offset)
        new_ranges: list[FreeRange] = []
        for fr in ranges:
            if fr.start == start and fr.length >= reserved:
                new_start = fr.start + reserved
                if new_start < fr.end:
                    new_ranges.append(FreeRange(new_start, fr.end))
                continue
            new_ranges.append(fr)
        FreeRangeList.write(image, clusters, list_offset, new_ranges)
        try:
            os.unlink(path)
        except OSError:
            pass


class FreeListAllocator:
    @staticmethod
    def allocate(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        list_type: str,
        need_bytes: int,
    ) -> int:
        for _ in range(40):
            superblock = Superblock.read(image)
            offset = FreeListAllocator._try_allocate(
                image, clusters, superblock, list_type, need_bytes
            )
            if offset is not None:
                return offset
            superblock = FreeListAllocator.grow_image(
                image, clusters, superblock, list_type, need_bytes
            )
        raise RuntimeError("cannot allocate UFSR range")

    @staticmethod
    def _try_allocate(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        list_type: str,
        need_bytes: int,
    ) -> int | None:
        lock_type = "dir" if list_type == "dir" else "files"
        list_offset = (
            superblock.free_dirs_cluster_offset
            if list_type == "dir"
            else superblock.free_files_cluster_offset
        )
        reserved = SidecarLocks.reserved_prefixes(image, lock_type)
        for fr in FreeRangeList.read(image, clusters, list_offset):
            if fr.length < need_bytes:
                continue
            if SidecarLocks.overlaps_reserved(fr.start, need_bytes, reserved):
                continue
            if not SidecarLocks.acquire_freelist_lock(
                image, lock_type, fr.start, need_bytes
            ):
                continue
            return fr.start
        return None

    @staticmethod
    def grow_image(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        list_type: str,
        need_bytes: int,
    ) -> Superblock:
        import fcntl

        for attempt in range(40):
            if image.flock(fcntl.LOCK_EX | fcntl.LOCK_NB):
                try:
                    current = Superblock.read(image)
                    old_size = current.size
                    new_size = max(int(old_size * 1.3), old_size + need_bytes + 4096)
                    if new_size <= old_size:
                        new_size = old_size + need_bytes + 4096
                    image.truncate(new_size)
                    updated = current.with_size(new_size)
                    updated.write(image)
                    FreeRangeList.append(
                        image, clusters, updated, list_type, FreeRange(old_size, new_size)
                    )
                    SidecarLocks.cleanup_locks(image, clusters, updated)
                    image.sync()
                    return updated
                finally:
                    image.flock(fcntl.LOCK_UN)
            time.sleep(min(0.05 * (2**attempt), 2.0))
        raise RuntimeError("cannot grow UFSR image")

    @staticmethod
    def page_chain_ranges(
        image: Image,
        clusters: ClustersBlock,
        content_offset: int,
        pages: int,
        page_type: int,
        cluster_type: int,
    ) -> list[FreeRange]:
        ranges: list[FreeRange] = []
        cursor = content_offset
        for _ in range(pages):
            if cursor == 0:
                break
            page = PageLayout.read(image, clusters, cursor)
            ranges.append(FreeRange(cursor, cursor + page.page_size_bytes))
            cursor = page.next_offset
        return ranges

    @staticmethod
    def release_chain(
        image: Image,
        clusters: ClustersBlock,
        superblock: Superblock,
        content_offset: int,
        pages: int,
        page_type: int,
        cluster_type: int,
    ) -> None:
        list_type = "dir" if page_type == C.PAGE_TYPE_DIR else "file"
        for fr in FreeListAllocator.page_chain_ranges(
            image, clusters, content_offset, pages, page_type, cluster_type
        ):
            FreeRangeList.append(image, clusters, superblock, list_type, fr)
