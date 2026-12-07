from __future__ import annotations

import time
from dataclasses import dataclass

from . import constants as C
from .child_record import ChildRecord
from .clusters import ClustersBlock
from .directory import DirectoryReader
from .image import Image
from .index import IndexReader, IndexRecord
from .paths import InternalPath
from .path_hasher import PathHasher
from .superblock import Superblock


@dataclass(slots=True)
class ResolvedEntry:
    internal_path: str
    type: int
    mode: int
    uid: int
    gid: int
    atime: int
    mtime: int
    ctime: int
    size: int
    content_offset: int
    parent_page_offset: int
    child_offset: int
    symlink_target: str | None = None

    def is_dir(self) -> bool:
        return self.type == C.CHILD_TYPE_DIR

    def is_file(self) -> bool:
        return self.type == C.CHILD_TYPE_FILE

    def is_symlink(self) -> bool:
        return self.type == C.CHILD_TYPE_SYMLINK

    @classmethod
    def root(cls, root_page_offset: int) -> "ResolvedEntry":
        now = int(time.time())
        return cls(
            internal_path="",
            type=C.CHILD_TYPE_DIR,
            mode=0o755,
            uid=0,
            gid=0,
            atime=now,
            mtime=now,
            ctime=now,
            size=0,
            content_offset=root_page_offset,
            parent_page_offset=root_page_offset,
            child_offset=0,
        )

    @classmethod
    def from_child(cls, internal_path: str, child: ChildRecord, parent_page_offset: int) -> "ResolvedEntry":
        return cls(
            internal_path=internal_path,
            type=child.type,
            mode=child.mode,
            uid=child.uid,
            gid=child.gid,
            atime=child.atime,
            mtime=child.last_update_at,
            ctime=child.ctime,
            size=child.size,
            content_offset=child.content_offset,
            parent_page_offset=parent_page_offset,
            child_offset=child.offset,
        )


class PathResolver:
    @staticmethod
    def resolve(
        image: Image,
        superblock: Superblock,
        clusters: ClustersBlock,
        internal_path: str,
        index_trusted: bool,
        allow_write: bool,
    ) -> tuple[ResolvedEntry | None, bool]:
        internal_path = InternalPath.norm(internal_path)
        if internal_path == "":
            return ResolvedEntry.root(superblock.root_page_offset), index_trusted

        if index_trusted and superblock.index_page_offset != 0:
            via_index = PathResolver._resolve_via_index(image, superblock, clusters, internal_path)
            if via_index is not None:
                entry = PathResolver._hydrate_from_child(image, clusters, via_index)
                if entry is not None:
                    return entry, index_trusted
            index_trusted = PathResolver._invalidate_index(image, superblock, index_trusted, allow_write)

        entry = PathResolver._resolve_via_tree(image, superblock, clusters, internal_path)
        return entry, index_trusted

    @staticmethod
    def _resolve_via_index(
        image: Image,
        superblock: Superblock,
        clusters: ClustersBlock,
        internal_path: str,
    ) -> IndexRecord | None:
        header = IndexReader.read_header(image, clusters, superblock.index_page_offset)
        hash_value = PathHasher.hash(internal_path, header.path_hash_seed)
        record_offset = IndexReader.find_record_offset(
            image, clusters, superblock.index_page_offset, hash_value
        )
        if record_offset is None:
            return None
        record = IndexReader.read_record(image, record_offset)
        if record.path != internal_path or record.hash != hash_value:
            return None
        return record

    @staticmethod
    def _hydrate_from_child(
        image: Image,
        clusters: ClustersBlock,
        record: IndexRecord,
    ) -> ResolvedEntry | None:
        child_offset = record.parent_offset + record.inner_parent_offset
        child = ChildRecord.read(image, clusters, child_offset)
        if child.deleted or child.name != InternalPath.basename(record.path):
            return None
        return ResolvedEntry.from_child(record.path, child, record.parent_offset)

    @staticmethod
    def _resolve_via_tree(
        image: Image,
        superblock: Superblock,
        clusters: ClustersBlock,
        internal_path: str,
    ) -> ResolvedEntry | None:
        segments = InternalPath.segments(internal_path)
        dir_offset = superblock.root_page_offset
        current_path = ""
        for index, segment in enumerate(segments):
            child = DirectoryReader.find_child(image, clusters, dir_offset, segment)
            if child is None or child.deleted:
                return None
            current_path = InternalPath.join(current_path, segment)
            if index == len(segments) - 1:
                return ResolvedEntry.from_child(current_path, child, dir_offset)
            if not child.is_dir():
                return None
            dir_offset = child.content_offset
        return None

    @staticmethod
    def _invalidate_index(
        image: Image,
        superblock: Superblock,
        index_trusted: bool,
        allow_write: bool,
    ) -> bool:
        index_trusted = False
        if allow_write and superblock.index_page_offset != 0:
            superblock.with_index_page_offset(0).write(image)
        return index_trusted
