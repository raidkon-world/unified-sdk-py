from __future__ import annotations

import hashlib
import time
from typing import Iterator

from raidkon.unified.fs.backend import Fs
from raidkon.unified.fs.options import DirOption, HashOption, OpenOption, ReadOption, WriteMode, WriteOption
from raidkon.unified.stream import StreamInterface

from . import constants as C
from .child_record import ChildRecord
from .clusters import ClustersBlock
from .content_stream import ContentStream
from .directory import DirectoryReader
from .entity_info import UfsrEntityInfo
from .freelist import FreeRangeList
from .image import Image
from .packer import ImagePacker, PackSession
from .paths import InternalPath
from .payload import PayloadReader
from .resolver import PathResolver, ResolvedEntry
from .superblock import Superblock


class UfsrFs(Fs):
    PACK_MOUNT = C.PACK_MOUNT

    def __init__(self, image_path: str, mountPath: str, allowWrite: bool) -> None:
        self._image_path = image_path
        self._mount_path = mountPath
        self._allow_write = allowWrite
        self._image = Image(image_path, writable=allowWrite)
        self._index_trusted = True
        self._pack_session: PackSession | None = None
        self._bootstrap()

    @classmethod
    def fromFile(
        cls, path: str, mount: str | None = None, allowWrite: bool = False
    ) -> "UfsrFs":
        return cls(path, mount or cls.PACK_MOUNT, allowWrite)

    def _bootstrap(self) -> None:
        self._superblock = Superblock.read(self._image)
        self._clusters = ClustersBlock.from_image(self._image, self._superblock)

    def _reload_layout(self) -> None:
        self._image.refresh_size()
        self._bootstrap()

    def getRootDir(self) -> str:
        return self._mount_path

    def getImagePath(self) -> str:
        return self._image_path

    def _stream_prefix(self) -> str:
        return f"ufsr://{self._image_path}"

    def isOwn(self, path: str) -> bool:
        mount = self._mount_path.rstrip("/")
        if path == mount or path.startswith(mount + "/"):
            return True
        prefix = self._stream_prefix()
        return path == prefix or path.startswith(prefix + "/")

    def _to_internal(self, path: str) -> str | None:
        internal = InternalPath.to_internal(self._mount_path, path)
        if internal is not None:
            return internal
        prefix = self._stream_prefix()
        if path == prefix:
            return ""
        if path.startswith(prefix + "/"):
            return InternalPath.norm(path[len(prefix) + 1 :])
        if path.startswith("/"):
            return None
        return InternalPath.norm(path)

    def _resolve(self, internal: str) -> ResolvedEntry | None:
        entry, self._index_trusted = PathResolver.resolve(
            self._image,
            self._superblock,
            self._clusters,
            internal,
            self._index_trusted,
            self._allow_write,
        )
        return entry

    def _resolve_path(self, path: str) -> ResolvedEntry | None:
        internal = self._to_internal(path)
        if internal is None:
            return None
        return self._resolve(internal)

    def _entity_info(self, path: str, entry: ResolvedEntry) -> UfsrEntityInfo:
        symlink_target = None
        if entry.is_symlink():
            symlink_target = PayloadReader.read(
                self._image, self._clusters, entry.content_offset, entry.size
            ).decode("utf-8", errors="replace")
        return UfsrEntityInfo(path, entry, symlink_target, self._allow_write)

    def entities(self, path: str) -> Iterator[str]:
        internal = self._to_internal(path)
        if internal is None:
            return iter(())
        entry = self._resolve(internal)
        if entry is None or not entry.is_dir():
            return iter(())
        children: list[str] = []

        def _consumer(child: ChildRecord) -> None:
            child_internal = InternalPath.join(internal, child.name)
            children.append(InternalPath.from_internal(self._mount_path, child_internal))

        DirectoryReader.each_child(self._image, self._clusters, entry.content_offset, _consumer)
        return iter(children)

    def clearCache(self, path: str | None = None) -> None:
        return

    def getInfo(self, path: str) -> UfsrEntityInfo:
        entry = self._resolve_path(path)
        if entry is None:
            return UfsrEntityInfo(path, ResolvedEntry.root(0), None, False)
        return self._entity_info(path, entry)

    def getContent(self, path: str, option: ReadOption | None = None) -> str | None:
        internal = self._to_internal(path)
        if internal is None:
            return None
        entry = self._resolve(internal)
        if entry is None or entry.is_dir():
            return None
        offset = option.offset if option and option.offset > 0 else 0
        if option and option.length is not None:
            raw = PayloadReader.read_range(
                self._image,
                self._clusters,
                entry.content_offset,
                entry.size,
                offset,
                option.length,
            )
        elif offset:
            raw = PayloadReader.read_range(
                self._image,
                self._clusters,
                entry.content_offset,
                entry.size,
                offset,
                entry.size - offset,
            )
        else:
            raw = PayloadReader.read(self._image, self._clusters, entry.content_offset, entry.size)
        return raw.decode("utf-8", errors="replace")

    def putContent(self, path: str, data: str, option: WriteOption | None = None) -> int | None:
        if not self._allow_write:
            return None
        internal = self._to_internal(path)
        if internal is None:
            return None
        option = option or WriteOption()
        payload = data.encode()
        if option.mode == WriteMode.Append:
            entry = self._resolve(internal)
            if entry is not None and (entry.is_file() or entry.is_symlink()):
                existing = PayloadReader.read(
                    self._image, self._clusters, entry.content_offset, entry.size
                )
                payload = existing + payload
        if self._pack_session is not None and self._pack_session.isActive():
            self._pack_session.stage(internal, payload)
            return len(payload)
        return self._put_content_internal(internal, payload)

    def _put_content_internal(self, internal: str, payload: bytes) -> int | None:
        from .mutator import ImageMutator

        mutator = ImageMutator(self._image, self._superblock, self._clusters)
        entry = self._resolve(internal)
        if entry is None:
            if not self._ensure_parent_dirs(internal):
                return None
            mutator.create_entry(internal, C.CHILD_TYPE_FILE, 0o644, 0, 0, payload)
        else:
            mutator.rewrite_file(internal, entry, payload)
        self._after_mutation(mutator)
        return len(payload)

    def _ensure_parent_dirs(self, internal: str) -> bool:
        from .mutator import ImageMutator

        parent = InternalPath.dirname(internal)
        if parent and self._resolve(parent) is None:
            if not self._ensure_parent_dirs(parent):
                return False
            mutator = ImageMutator(self._image, self._superblock, self._clusters)
            mutator.create_entry(parent, C.CHILD_TYPE_DIR, 0o755, 0, 0, b"")
            self._after_mutation(mutator)
        return True

    def _after_mutation(self, mutator: object) -> None:
        self._superblock = mutator.superblock()  # type: ignore[attr-defined]
        self._clusters = mutator.clusters()  # type: ignore[attr-defined]
        self._index_trusted = True
        self._reload_layout()

    def open(
        self, path: str, mode: str, option: OpenOption | None = None
    ) -> StreamInterface | None:
        internal = self._to_internal(path)
        if internal is None:
            return None
        entry = self._resolve(internal)
        if entry is not None and entry.is_dir():
            return None

        def read_range(offset: int, length: int) -> bytes:
            if entry is None:
                return b""
            return PayloadReader.read_range(
                self._image,
                self._clusters,
                entry.content_offset,
                entry.size,
                offset,
                length,
            )

        if ContentStream.is_read_only_mode(mode) or not self._allow_write:
            if entry is None:
                return None
            return ContentStream.read_only(entry.size, read_range, mode, path)

        persist = lambda payload: self.putContent(path, payload.decode("utf-8", errors="replace")) is not None
        if ContentStream.mode_truncates_on_open(mode):
            return ContentStream(0, mode, path, lambda o, n: b"", persist)
        if entry is None:
            if not self._ensure_parent_dirs(internal):
                return None
            return ContentStream(0, mode, path, lambda o, n: b"", persist)
        return ContentStream(entry.size, mode, path, read_range, persist)

    def hash(self, path: str, algorithm: str, option: HashOption | None = None) -> str | None:
        content = self.getContent(path)
        if content is None:
            return None
        return hashlib.new(algorithm, content.encode()).hexdigest()

    def setChmod(self, path: str, permissions: int) -> bool | None:
        return self._mutate_attr(path, mode=permissions & 0o7777)

    def setChown(self, path: str, user: int | str) -> bool | None:
        if not isinstance(user, int):
            return False
        return self._mutate_attr(path, uid=user)

    def setChgrp(self, path: str, group: int | str) -> bool | None:
        if not isinstance(group, int):
            return False
        return self._mutate_attr(path, gid=group)

    def touch(self, path: str, mtime: int | None = None, atime: int | None = None) -> bool | None:
        if not self._allow_write:
            return None
        internal = self._to_internal(path)
        if internal is None:
            return None
        mtime_ns = mtime if mtime is not None else int(time.time())
        atime_ns = atime if atime is not None else mtime_ns
        entry = self._resolve(internal)
        if entry is None:
            if not self._ensure_parent_dirs(internal):
                return False
            if self._put_content_internal(internal, b"") is None:
                return False
        return self._mutate_attr(path, mtime=mtime_ns, atime=atime_ns)

    def _mutate_attr(
        self,
        path: str,
        mode: int | None = None,
        uid: int | None = None,
        gid: int | None = None,
        mtime: int | None = None,
        atime: int | None = None,
    ) -> bool | None:
        if not self._allow_write:
            return None
        entry = self._resolve_path(path)
        if entry is None or entry.child_offset == 0:
            return None
        if mode is not None:
            ChildRecord.patch_mode_owner(self._image, entry.child_offset, mode=mode)
        if uid is not None or gid is not None:
            ChildRecord.patch_mode_owner(self._image, entry.child_offset, uid=uid, gid=gid)
        if mtime is not None or atime is not None:
            ChildRecord.patch_times(self._image, entry.child_offset, mtime=mtime, atime=atime, ctime=int(time.time()))
        return True

    def unlink(self, path: str, context: StreamInterface | None = None) -> bool | None:
        if not self._allow_write:
            return None
        entry = self._resolve_path(path)
        if entry is None or entry.is_dir():
            return None
        from .mutator import ImageMutator

        mutator = ImageMutator(self._image, self._superblock, self._clusters)
        try:
            mutator.delete_entry(self._to_internal(path) or "", entry)
            self._after_mutation(mutator)
            return True
        except RuntimeError:
            return False

    def mkdir(self, path: str, option: DirOption | None = None) -> bool | None:
        if not self._allow_write:
            return None
        internal = self._to_internal(path)
        if internal is None:
            return None
        option = option or DirOption()
        from .mutator import ImageMutator

        mutator = ImageMutator(self._image, self._superblock, self._clusters)
        try:
            mutator.ensure_directory(
                internal,
                (option.mode if hasattr(option, "mode") else 0o755) & 0o7777,
                recursive=option.recursive,
            )
            self._after_mutation(mutator)
            return self._resolve(internal) is not None
        except RuntimeError:
            return False

    def rmdir(self, path: str, context: StreamInterface | None = None) -> bool | None:
        if not self._allow_write:
            return None
        internal = self._to_internal(path)
        if internal is None or internal == "":
            return None
        entry = self._resolve(internal)
        if entry is None or not entry.is_dir():
            return None
        from .mutator import ImageMutator

        mutator = ImageMutator(self._image, self._superblock, self._clusters)
        try:
            mutator.delete_entry(internal, entry)
            self._after_mutation(mutator)
            return True
        except RuntimeError:
            return False

    def renameTo(
        self, path: str, destination: str, context: StreamInterface | None = None
    ) -> bool | None:
        if not self._allow_write:
            return None
        content = self.getContent(path)
        if content is None and self._resolve_path(path) is None:
            return None
        if self.unlink(destination) is False:
            return False
        if self.putContent(destination, content or "") is None:
            return False
        return self.unlink(path) is True

    def copyTo(
        self, path: str, destination: str, context: StreamInterface | None = None
    ) -> bool | None:
        if not self._allow_write:
            return None
        src = self._resolve_path(path)
        if src is None:
            return None
        if src.is_dir():
            return self.mkdir(destination, DirOption(recursive=False))
        content = self.getContent(path)
        return self.putContent(destination, content or "") is not None

    def linkTo(self, path: str, link: str, context: StreamInterface | None = None) -> bool | None:
        return False

    def symlinkTo(self, path: str, target: str) -> bool | None:
        if not self._allow_write:
            return None
        if not target:
            return False
        internal = self._to_internal(path)
        if internal is None or self._resolve(internal) is not None:
            return False
        if not self._ensure_parent_dirs(internal):
            return False
        from .mutator import ImageMutator

        mutator = ImageMutator(self._image, self._superblock, self._clusters)
        try:
            mutator.create_entry(internal, C.CHILD_TYPE_SYMLINK, 0o777, 0, 0, target.encode())
            self._after_mutation(mutator)
            return True
        except RuntimeError:
            return False

    def realpath(self, path: str) -> str | None:
        if not self.isOwn(path):
            return None
        internal = self._to_internal(path)
        if internal is None:
            return None
        return InternalPath.from_internal(self._mount_path, internal) if self._resolve(internal) else None

    def isUpload(self, path: str) -> bool:
        return False

    def moveUpload(self, from_: str, to: str) -> bool:
        return False

    def diskFreeSpace(self, path: str | None = None) -> int | float | bool:
        if path is not None and not self.isOwn(path):
            return False
        try:
            self._image.refresh_size()
            return float(FreeRangeList.total_free_bytes(self._image, self._clusters, self._superblock))
        except RuntimeError:
            return False

    def diskTotalSpace(self, path: str | None = None) -> int | float | bool:
        if path is not None and not self.isOwn(path):
            return False
        try:
            self._image.refresh_size()
            return float(self._superblock.size)
        except RuntimeError:
            return False

    def isBuffering(self) -> bool:
        return self._pack_session is not None and self._pack_session.isActive()

    def startBuffering(self) -> None:
        if self.isBuffering():
            return
        self._pack_session = PackSession()

    def stopBuffering(self) -> None:
        if self._pack_session is None or not self._pack_session.isActive():
            return
        session = self._pack_session
        self._pack_session = None
        for internal in session.sortedPaths():
            self._put_content_internal(internal, session.take(internal))
        session.close()

    def initRegistryFiles(self, registry: object) -> None:
        if not self._allow_write:
            raise RuntimeError("registry init requires write")
        self._superblock = ImagePacker.pack(self._image, registry)
        self._image.refresh_size()
        self._clusters = ClustersBlock.from_image(self._image, self._superblock)
        self._index_trusted = True

    def __del__(self) -> None:
        try:
            self._image.close()
        except Exception:
            pass
