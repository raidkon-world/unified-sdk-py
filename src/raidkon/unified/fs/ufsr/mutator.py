from __future__ import annotations

import time
from typing import Callable

from . import constants as C
from . import wire as W
from .child_record import ChildRecord
from .clusters import ClustersBlock
from .directory import DirectoryReader
from .directory_writer import DirectoryWriter
from .freelist import FreeListAllocator, SidecarLocks
from .image import Image
from .index_writer import IndexWriter
from .pages import PageLayout
from .paths import InternalPath
from .payload_writer import PayloadPlan, PayloadWriter
from .resolver import PathResolver, ResolvedEntry
from .superblock import Superblock


class ImageMutator:
    def __init__(self, image: Image, superblock: Superblock, clusters: ClustersBlock) -> None:
        self._image = image
        self._superblock = superblock
        self._clusters = clusters

    def superblock(self) -> Superblock:
        return self._superblock

    def clusters(self) -> ClustersBlock:
        return self._clusters

    def refresh(self) -> None:
        self._superblock = Superblock.read(self._image)
        self._clusters = ClustersBlock.from_image(self._image, self._superblock)

    def _with_image_lock(self, fn: Callable[[], None]) -> None:
        import fcntl

        for attempt in range(40):
            if self._image.flock(fcntl.LOCK_EX | fcntl.LOCK_NB):
                try:
                    fn()
                    self._image.sync()
                    return
                finally:
                    self._image.flock(fcntl.LOCK_UN)
                    SidecarLocks.cleanup_locks(self._image, self._clusters, self._superblock)
                    self.refresh()
            time.sleep(min(0.05 * (2**attempt), 2.0))
            self.refresh()
        raise RuntimeError("cannot lock UFSR image")

    def _allocate_payload_page(
        self,
        parent_page: int,
        list_type: str,
        need_bytes: int,
        exclude_start: int,
        exclude_end: int,
    ) -> int:
        for _ in range(8):
            offset = FreeListAllocator.allocate(
                self._image, self._clusters, self._superblock, list_type, need_bytes
            )
            if offset + need_bytes <= exclude_start or offset >= exclude_end:
                return offset
            tail = self._superblock.size
            self._superblock = FreeListAllocator.grow_image(
                self._image, self._clusters, self._superblock, list_type, need_bytes
            )
            return tail
        raise RuntimeError("cannot allocate payload outside directory children")

    def create_entry(
        self,
        internal_path: str,
        child_type: int,
        mode: int,
        uid: int,
        gid: int,
        payload: bytes,
    ) -> None:
        def _run() -> None:
            name = InternalPath.basename(internal_path)
            parent_page = DirectoryWriter.parent_page_for_internal(
                self._image, self._superblock, self._clusters, internal_path
            )
            child_size = ChildRecord.size_bytes(self._clusters, child_type, name)
            dir_header = DirectoryReader.read_header(self._image, self._clusters, parent_page)
            exclude_start = dir_header.children_start
            exclude_end = dir_header.end_offset + child_size

            page_type = (
                C.PAGE_TYPE_DIR
                if child_type == C.CHILD_TYPE_DIR
                else C.PAGE_TYPE_SYMLINK
                if child_type == C.CHILD_TYPE_SYMLINK
                else C.PAGE_TYPE_FILE
            )

            if child_type == C.CHILD_TYPE_DIR:
                parent_path_b = internal_path.encode()
                header_size = PageLayout.header_size(C.PAGE_TYPE_DIR, self._clusters, False)
                dir_header_bytes = (
                    W.pack_u64le(len(parent_path_b)) + parent_path_b + W.pack_u64le(0)
                )
                cluster_type = self._clusters.pick_dir_cluster(len(dir_header_bytes), header_size)
                page_size = self._clusters.page_size_bytes(C.PAGE_TYPE_DIR, cluster_type)
                content_offset = self._allocate_payload_page(
                    parent_page, "dir", page_size, exclude_start, exclude_end
                )
                end_offset = content_offset + header_size + 16 + len(parent_path_b)
                dir_header_bytes = (
                    W.pack_u64le(len(parent_path_b)) + parent_path_b + W.pack_u64le(end_offset)
                )
                page = PageLayout.encode_first_page(
                    C.PAGE_TYPE_DIR, cluster_type, self._clusters, 0, dir_header_bytes
                )
                self._image.write(content_offset, page)
                payload_plan = PayloadPlan(cluster_type, C.PAGE_TYPE_DIR, 1, 0, [content_offset])
            else:
                payload_plan = PayloadWriter.allocate_and_write(
                    self._image,
                    self._clusters,
                    self._superblock,
                    page_type,
                    payload,
                    exclude_start,
                    exclude_end,
                )

            child_offset = DirectoryWriter.reserve_child(
                self._image,
                self._clusters,
                self._superblock,
                parent_page,
                child_size,
            )
            encoded = ChildRecord.encode(
                self._clusters,
                child_type,
                mode,
                uid,
                gid,
                name,
                len(payload),
                payload_plan.cluster_type,
                payload_plan.pages,
                payload_plan.page_offsets[0],
            )
            DirectoryWriter.write_bytes(
                self._image,
                self._clusters,
                self._superblock,
                parent_page,
                child_offset,
                encoded,
            )
            self._superblock = IndexWriter.insert(
                self._image,
                self._clusters,
                self._superblock,
                internal_path,
                parent_page,
                child_offset,
                payload_plan.page_offsets[0],
            )

        self._with_image_lock(_run)

    def rewrite_file(self, internal_path: str, entry: ResolvedEntry, payload: bytes) -> None:
        def _run() -> None:
            PayloadWriter.rewrite_existing(
                self._image, self._clusters, self._superblock, entry, payload
            )
            ChildRecord.patch_times(
                self._image,
                entry.child_offset,
                mtime=int(time.time()),
                atime=int(time.time()),
                ctime=int(time.time()),
            )

        self._with_image_lock(_run)

    def delete_entry(self, internal_path: str, entry: ResolvedEntry) -> None:
        def _run() -> None:
            if entry.is_dir():
                children = DirectoryWriter.list_active_child_names(
                    self._image, self._clusters, entry.content_offset
                )
                if children:
                    raise RuntimeError("ENOTEMPTY")
            child = ChildRecord.read(self._image, self._clusters, entry.child_offset)
            page_type = (
                C.PAGE_TYPE_DIR
                if entry.is_dir()
                else C.PAGE_TYPE_SYMLINK
                if entry.is_symlink()
                else C.PAGE_TYPE_FILE
            )
            FreeListAllocator.release_chain(
                self._image,
                self._clusters,
                self._superblock,
                entry.content_offset,
                child.pages,
                page_type,
                child.cluster_type,
            )
            ChildRecord.patch_deleted(self._image, entry.child_offset, True)
            self._superblock = IndexWriter.remove(
                self._image, self._clusters, self._superblock, internal_path
            )

        self._with_image_lock(_run)

    def ensure_directory(
        self, internal_path: str, mode: int, uid: int = 0, gid: int = 0, recursive: bool = False
    ) -> None:
        if internal_path == "":
            return
        existing, _ = PathResolver.resolve(
            self._image, self._superblock, self._clusters, internal_path, True, True
        )
        if existing is not None:
            if not existing.is_dir():
                raise RuntimeError("EEXIST")
            return
        if recursive:
            parent = InternalPath.dirname(internal_path)
            if parent:
                self.ensure_directory(parent, mode, uid, gid, True)
        self.create_entry(internal_path, C.CHILD_TYPE_DIR, mode, uid, gid, b"")

    def mutate_metadata(
        self,
        entry: ResolvedEntry,
        mode: int | None = None,
        uid: int | None = None,
        gid: int | None = None,
        mtime: int | None = None,
        atime: int | None = None,
    ) -> None:
        def _run() -> None:
            ChildRecord.patch_mode_owner(
                self._image, entry.child_offset, mode=mode, uid=uid, gid=gid
            )
            ChildRecord.patch_times(
                self._image,
                entry.child_offset,
                mtime=mtime,
                atime=atime,
                ctime=int(time.time()),
            )

        self._with_image_lock(_run)
