from __future__ import annotations

from dataclasses import dataclass

from . import constants as C
from . import wire as W
from .clusters import ClustersBlock
from .image import Image


@dataclass(slots=True)
class ChildRecord:
    offset: int
    type: int
    deleted: bool
    create_at: int
    last_update_at: int
    atime: int
    ctime: int
    mode: int
    uid: int
    gid: int
    name: str
    size: int
    cluster_type: int
    pages: int
    content_offset: int

    def is_dir(self) -> bool:
        return self.type == C.CHILD_TYPE_DIR

    def is_file(self) -> bool:
        return self.type == C.CHILD_TYPE_FILE

    def is_symlink(self) -> bool:
        return self.type == C.CHILD_TYPE_SYMLINK

    @classmethod
    def read(cls, image: Image, clusters: ClustersBlock, offset: int) -> "ChildRecord":
        prefix = image.read(offset, 37)
        flags = W.u8(prefix, 0)
        child_type = flags & 3
        deleted = ((flags >> 2) & 1) == 1
        type_bytes = clusters.dir_type_bytes() if child_type == C.CHILD_TYPE_DIR else clusters.file_type_bytes()
        total_prefix = C.CHILD_FIXED_SIZE + type_bytes
        body = image.read(offset, total_prefix)
        name_size = W.u32le(body, 25)
        if name_size > 4096:
            raise RuntimeError("invalid child name size")
        full = image.read(offset, total_prefix + name_size)
        name = full[total_prefix:].decode("utf-8", errors="replace")
        bits = clusters.dun_bits if child_type == C.CHILD_TYPE_DIR else clusters.fun_bits
        return cls(
            offset=offset,
            type=child_type,
            deleted=deleted,
            create_at=W.u32le(body, 1),
            last_update_at=W.u32le(body, 5),
            atime=W.u32le(body, 9),
            ctime=W.u32le(body, 13),
            mode=W.u32le(body, 17),
            uid=W.u16le(body, 21),
            gid=W.u16le(body, 23),
            name=name,
            size=W.u64le(body, 29),
            cluster_type=W.u_le(body, 37, bits),
            pages=W.u16le(body, 37 + type_bytes),
            content_offset=W.u64le(body, 39 + type_bytes),
        )

    @staticmethod
    def size_bytes(clusters: ClustersBlock, child_type: int, name: str) -> int:
        type_bytes = clusters.dir_type_bytes() if child_type == C.CHILD_TYPE_DIR else clusters.file_type_bytes()
        return C.CHILD_FIXED_SIZE + type_bytes + len(name.encode())

    @classmethod
    def encode(
        cls,
        clusters: ClustersBlock,
        child_type: int,
        mode: int,
        uid: int,
        gid: int,
        name: str,
        size: int,
        cluster_type: int,
        pages: int,
        content_offset: int,
        now: int | None = None,
    ) -> bytes:
        import time

        now = int(time.time()) if now is None else now
        type_bytes = clusters.dir_type_bytes() if child_type == C.CHILD_TYPE_DIR else clusters.file_type_bytes()
        bits = clusters.dun_bits if child_type == C.CHILD_TYPE_DIR else clusters.fun_bits
        name_b = name.encode()
        return (
            W.pack_u8(child_type & 3)
            + W.pack_u32le(now)
            + W.pack_u32le(now)
            + W.pack_u32le(now)
            + W.pack_u32le(now)
            + W.pack_u32le(mode)
            + W.pack_u16le(uid)
            + W.pack_u16le(gid)
            + W.pack_u32le(len(name_b))
            + W.pack_u64le(size)
            + W.pack_u(bits, cluster_type)
            + W.pack_u16le(pages)
            + W.pack_u64le(content_offset)
            + name_b
        )

    @classmethod
    def encode_state(cls, clusters: ClustersBlock, child: "ChildRecord", deleted: bool = False) -> bytes:
        flags = (child.type & 3) | (4 if deleted else 0)
        type_bytes = clusters.dir_type_bytes() if child.type == C.CHILD_TYPE_DIR else clusters.file_type_bytes()
        bits = clusters.dun_bits if child.type == C.CHILD_TYPE_DIR else clusters.fun_bits
        name_b = child.name.encode()
        return (
            W.pack_u8(flags)
            + W.pack_u32le(child.create_at)
            + W.pack_u32le(child.last_update_at)
            + W.pack_u32le(child.atime)
            + W.pack_u32le(child.ctime)
            + W.pack_u32le(child.mode)
            + W.pack_u16le(child.uid)
            + W.pack_u16le(child.gid)
            + W.pack_u32le(len(name_b))
            + W.pack_u64le(child.size)
            + W.pack_u(bits, child.cluster_type)
            + W.pack_u16le(child.pages)
            + W.pack_u64le(child.content_offset)
            + name_b
        )

    @classmethod
    def patch_deleted(cls, image: Image, offset: int, deleted: bool) -> None:
        flags = W.u8(image.read(offset, 1), 0)
        flags = flags | 4 if deleted else flags & ~4
        image.write(offset, W.pack_u8(flags))

    @classmethod
    def patch_times(
        cls,
        image: Image,
        offset: int,
        mtime: int | None = None,
        atime: int | None = None,
        ctime: int | None = None,
    ) -> None:
        if mtime is not None:
            image.write(offset + 5, W.pack_u32le(mtime))
        if atime is not None:
            image.write(offset + 9, W.pack_u32le(atime))
        if ctime is not None:
            image.write(offset + 13, W.pack_u32le(ctime))

    @classmethod
    def patch_mode_owner(
        cls,
        image: Image,
        offset: int,
        mode: int | None = None,
        uid: int | None = None,
        gid: int | None = None,
    ) -> None:
        if mode is not None:
            image.write(offset + 17, W.pack_u32le(mode))
        if uid is not None:
            image.write(offset + 21, W.pack_u16le(uid))
        if gid is not None:
            image.write(offset + 23, W.pack_u16le(gid))

    @classmethod
    def patch_payload_meta(
        cls,
        image: Image,
        clusters: ClustersBlock,
        offset: int,
        size: int,
        cluster_type: int,
        pages: int,
        content_offset: int,
    ) -> None:
        import time

        child = cls.read(image, clusters, offset)
        updated = cls(
            offset=child.offset,
            type=child.type,
            deleted=child.deleted,
            create_at=child.create_at,
            last_update_at=int(time.time()),
            atime=child.atime,
            ctime=int(time.time()),
            mode=child.mode,
            uid=child.uid,
            gid=child.gid,
            name=child.name,
            size=size,
            cluster_type=cluster_type,
            pages=pages,
            content_offset=content_offset,
        )
        image.write(offset, cls.encode_state(clusters, updated, child.deleted))
