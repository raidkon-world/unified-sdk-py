from __future__ import annotations

import os
import random
import shutil
import subprocess
import tempfile
from dataclasses import dataclass

from . import constants as C
from . import wire as W
from .child_record import ChildRecord
from .clusters import ClustersBlock
from .directory import DirectoryReader
from .image import Image
from .index import IndexBuckets
from .pages import PageLayout
from .path_hasher import PathHasher
from .payload_writer import PayloadWriter
from .paths import InternalPath
from .superblock import Superblock


@dataclass(slots=True)
class PackSession:
    active: bool = True
    staged: dict[str, bytes] | None = None

    def __post_init__(self) -> None:
        if self.staged is None:
            self.staged = {}

    def isActive(self) -> bool:
        return self.active

    def stage(self, internal_path: str, data: bytes) -> None:
        assert self.staged is not None
        self.staged[internal_path] = data

    def sortedPaths(self) -> list[str]:
        assert self.staged is not None
        return sorted(self.staged.keys())

    def take(self, internal_path: str) -> bytes:
        assert self.staged is not None
        return self.staged[internal_path]

    def close(self) -> None:
        self.active = False
        self.staged = {}


def _php_bootstrap_path() -> str | None:
    candidates = [
        os.path.normpath(
            os.path.join(
                os.path.dirname(__file__),
                "..",
                "..",
                "..",
                "..",
                "..",
                "php",
                "tests",
                "ufsr",
                "bootstrap.php",
            )
        ),
        "/var/www/zetep/zetep-workspace/server/module-data-bridge/ext/raidkon-unified/sdk/php/tests/ufsr/bootstrap.php",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def pack_via_php(image_path: str, registry: object) -> Superblock | None:
    bootstrap = _php_bootstrap_path()
    if bootstrap is None or shutil.which("php") is None:
        return None
    entries = registry.all() if hasattr(registry, "all") else []
    lines = [
        "<?php require " + repr(bootstrap) + ";",
        "use raidkon\\unified\\fs\\RegistryFiles;",
        "use raidkon\\unified\\fs\\provider\\ufsr\\UfsrFs;",
        f"$fs = UfsrFs::fromFile({image_path!r}, allowWrite: true);",
        "$r = new RegistryFiles();",
    ]
    for entry in entries:
        path = entry.getPath().replace("'", "\\'")
        if entry.isDir():
            lines.append(f"$r->addDir({path!r}, {entry.getUid()}, {entry.getGid()}, {entry.getMode():o});")
        else:
            lines.append(
                f"$r->addFile({path!r}, {entry.getUid()}, {entry.getGid()}, {entry.getMode():o}, {entry.getSizeBytes()});"
            )
    lines.append("$fs->initRegistryFiles($r);")
    script_dir = os.path.dirname(image_path) or "."
    script = os.path.join(script_dir, "pack.php")
    try:
        with open(script, "w", encoding="utf-8") as fp:
            fp.write("\n".join(lines))
        out = subprocess.run(
            ["php", script],
            capture_output=True,
            text=True,
            check=False,
        )
        if out.returncode != 0:
            return None
        image = Image(image_path, writable=True)
        sb = Superblock.read(image)
        image.close()
        return sb
    except OSError:
        return None
    finally:
        try:
            os.unlink(script)
        except OSError:
            pass


class ImagePacker:
    @staticmethod
    def pack(image: Image, registry: object) -> Superblock:
        sb = pack_via_php(image.path(), registry)
        if sb is not None:
            image.refresh_size()
            return Superblock.read(image)
        clusters = ClustersBlock.from_string(C.DEFAULT_CLUSTERS.encode())
        seed = random.getrandbits(64)
        packer = ImagePacker(image, clusters, seed)
        packer.ingest(registry)
        packer.write_image()
        return Superblock.read(image)

    def __init__(self, image: Image, clusters: ClustersBlock, path_hash_seed: int) -> None:
        self._image = image
        self._clusters = clusters
        self._path_hash_seed = path_hash_seed
        self._nodes: dict[str, dict] = {}

    def ingest(self, registry: object) -> None:
        self._nodes[""] = {
            "dir": True,
            "mode": 0o755,
            "uid": 0,
            "gid": 0,
            "size": 0,
            "data": b"",
        }
        entries = registry.all() if hasattr(registry, "all") else []
        entries = sorted(
            entries,
            key=lambda e: (
                InternalPath.depth(e.getPath()),
                0 if e.isDir() else 1,
                e.getPath(),
            ),
        )
        for entry in entries:
            path = InternalPath.norm(entry.getPath())
            if path == "":
                continue
            self._ensure_parent_dirs(path)
            self._nodes[path] = {
                "dir": entry.isDir(),
                "mode": entry.getMode(),
                "uid": entry.getUid(),
                "gid": entry.getGid(),
                "size": 0 if entry.isDir() else entry.getSizeBytes(),
                "data": b"",
            }

    def _ensure_parent_dirs(self, path: str) -> None:
        parent = InternalPath.dirname(path)
        if parent and parent not in self._nodes:
            self._ensure_parent_dirs(parent)
            self._nodes[parent] = {
                "dir": True,
                "mode": 0o755,
                "uid": 0,
                "gid": 0,
                "size": 0,
                "data": b"",
            }

    def _sorted_paths(self) -> list[str]:
        paths = list(self._nodes.keys())
        paths.sort(key=lambda p: (InternalPath.depth(p), p))
        return paths

    def write_image(self) -> None:
        clusters_raw = self._clusters.serialize()
        clusters_len = len(clusters_raw)
        free_dirs = C.CLUSTERS_OFFSET + clusters_len
        free_files = free_dirs + C.FREE_LIST_REGION_SIZE
        data_start = free_files + C.FREE_LIST_REGION_SIZE

        page_offsets: dict[str, int] = {}
        cursor = data_start

        for path in self._sorted_paths():
            node = self._nodes[path]
            if node["dir"]:
                page_offset, cursor = self._write_directory_page(path, cursor)
                page_offsets[path] = page_offset
            else:
                page_offset, cursor, pages, cluster_type = self._write_file_pages(path, cursor)
                page_offsets[path] = page_offset
                node["pages"] = pages
                node["cluster_type"] = cluster_type

        for path in self._sorted_paths():
            if not self._nodes[path]["dir"]:
                continue
            self._rewrite_directory_children(path, page_offsets)

        index_paths = [p for p in page_offsets if p != ""]
        index_page_offset, record_offsets, cursor = self._write_index(index_paths, page_offsets, cursor)
        for path, record_offset in record_offsets.items():
            self._write_index_record(record_offset, path, page_offsets)

        final_size = cursor
        self._write_free_list_slots(free_dirs, free_files)
        sb = Superblock(
            root_page_offset=page_offsets[""],
            index_page_offset=index_page_offset,
            clusters_length=clusters_len,
            free_dirs_cluster_offset=free_dirs,
            free_files_cluster_offset=free_files,
            size=final_size,
        )
        self._image.write(C.CLUSTERS_OFFSET, clusters_raw)
        sb.write(self._image)
        self._image.truncate(final_size)
        self._image.sync()

    def _write_directory_page(self, dir_path: str, cursor: int) -> tuple[int, int]:
        child_records = self._placeholder_child_records(dir_path)
        max_child_bytes = max((len(r) for r in child_records), default=0)
        parent_path_b = dir_path.encode()
        header_size = PageLayout.header_size(C.PAGE_TYPE_DIR, self._clusters, False)
        dir_header_size = 16 + len(parent_path_b)
        cluster_type = self._pick_dir_cluster_for_children(
            dir_header_size, max_child_bytes, child_records
        )
        dir_prefix_placeholder = (
            W.pack_u64le(len(parent_path_b)) + parent_path_b + W.pack_u64le(0)
        )
        chunks = IndexBuckets.plan_record_chunks(
            self._clusters,
            C.PAGE_TYPE_DIR,
            cluster_type,
            dir_prefix_placeholder,
            child_records,
        )
        end_offset = IndexBuckets.packed_chain_children_end_offset(
            self._clusters,
            C.PAGE_TYPE_DIR,
            cluster_type,
            cursor,
            len(dir_prefix_placeholder),
            chunks,
        )
        dir_prefix = W.pack_u64le(len(parent_path_b)) + parent_path_b + W.pack_u64le(end_offset)
        return IndexBuckets.write_record_chain_sequential(
            self._image,
            self._clusters,
            C.PAGE_TYPE_DIR,
            cluster_type,
            cursor,
            dir_prefix,
            child_records,
        )

    def _placeholder_child_records(self, dir_path: str) -> list[bytes]:
        records: list[bytes] = []
        for child_path in self._direct_children(dir_path):
            child_node = self._nodes[child_path]
            child_name = InternalPath.basename(child_path)
            child_type = C.CHILD_TYPE_DIR if child_node["dir"] else C.CHILD_TYPE_FILE
            records.append(
                ChildRecord.encode(
                    self._clusters,
                    child_type,
                    child_node["mode"],
                    child_node["uid"],
                    child_node["gid"],
                    child_name,
                    child_node["size"],
                    0,
                    1,
                    0,
                )
            )
        return records

    def _pick_dir_cluster_for_children(
        self, dir_header_size: int, max_child_bytes: int, child_records: list[bytes]
    ) -> int:
        total_children = sum(len(r) for r in child_records)
        header_size = PageLayout.header_size(C.PAGE_TYPE_DIR, self._clusters, False)
        cont_header = PageLayout.header_size(C.PAGE_TYPE_DIR, self._clusters, True)
        last = len(self._clusters.dir_sizes_kib) - 1
        for index in range(last + 1):
            page_size = self._clusters.page_size_bytes(C.PAGE_TYPE_DIR, index)
            first_cap = page_size - header_size - dir_header_size
            cont_cap = page_size - cont_header
            if max_child_bytes <= cont_cap and (first_cap >= max_child_bytes or total_children == 0):
                return index
        raise RuntimeError(f"directory children exceed cluster capacity: max child {max_child_bytes}")

    def _write_file_pages(self, path: str, cursor: int) -> tuple[int, int, int, int]:
        node = self._nodes[path]
        plan = PayloadWriter.plan_chain(self._clusters, C.PAGE_TYPE_FILE, node["size"])
        page_type = C.PAGE_TYPE_FILE
        cluster_type = plan["cluster_type"]
        page_size = self._clusters.page_size_bytes(page_type, cluster_type)
        pages = plan["pages"]
        offsets = [cursor + i * page_size for i in range(pages)]
        chain_start = offsets[0]
        for i in range(pages):
            next_off = offsets[i + 1] if i + 1 < pages else 0
            if i == 0:
                page = PageLayout.encode_first_page(
                    page_type, cluster_type, self._clusters, next_off, b""
                )
            else:
                page = PageLayout.encode_continuation_page(
                    chain_start, self._clusters, page_type, cluster_type, next_off, b""
                )
            self._image.write(offsets[i], page)
        return offsets[0], cursor + pages * page_size, pages, cluster_type

    def _rewrite_directory_children(self, dir_path: str, page_offsets: dict[str, int]) -> None:
        page_offset = page_offsets[dir_path]
        header = DirectoryReader.read_header(self._image, self._clusters, page_offset)
        first_page = PageLayout.read(self._image, self._clusters, page_offset)
        child_records = self._placeholder_child_records(dir_path)
        dir_prefix = (
            W.pack_u64le(len(header.parent_path.encode()))
            + header.parent_path.encode()
            + W.pack_u64le(header.end_offset)
        )
        chunks = IndexBuckets.plan_record_chunks(
            self._clusters,
            C.PAGE_TYPE_DIR,
            first_page.cluster_type,
            dir_prefix,
            child_records,
        )
        children = self._direct_children(dir_path)
        child_index = 0
        page_cursor = page_offset
        chunk_index = 0
        while page_cursor != 0 and child_index < len(children):
            page = PageLayout.read(self._image, self._clusters, page_cursor)
            region_start = header.children_start if chunk_index == 0 else page.content_offset
            chunk_len = len(chunks[chunk_index]) if chunk_index < len(chunks) else 0
            region_end = region_start + chunk_len
            offset = region_start
            while offset < region_end and child_index < len(children):
                child_path = children[child_index]
                child_node = self._nodes[child_path]
                child = ChildRecord.read(self._image, self._clusters, offset)
                pages = 1
                cluster_type = 0
                if child_node["dir"]:
                    dir_header_size = 16 + len(child_path.encode())
                    cluster_type = self._clusters.pick_dir_cluster(
                        dir_header_size,
                        PageLayout.header_size(C.PAGE_TYPE_DIR, self._clusters, False),
                    )
                else:
                    file_plan = PayloadWriter.plan_chain(
                        self._clusters, C.PAGE_TYPE_FILE, child_node["size"]
                    )
                    pages = file_plan["pages"]
                    cluster_type = file_plan["cluster_type"]
                encoded = ChildRecord.encode(
                    self._clusters,
                    child.type,
                    child.mode,
                    child.uid,
                    child.gid,
                    child.name,
                    child.size,
                    cluster_type,
                    pages,
                    page_offsets[child_path],
                )
                self._image.write(offset, encoded)
                offset += len(encoded)
                child_index += 1
            if child_index >= len(children):
                break
            if page.next_offset == 0:
                raise RuntimeError(
                    f"directory child does not fit during pack rewrite: {children[child_index]}"
                )
            page_cursor = page.next_offset
            chunk_index += 1
        if child_index < len(children):
            raise RuntimeError(f"directory children incomplete during pack rewrite: {dir_path}")

    def _write_index(
        self, paths: list[str], page_offsets: dict[str, int], cursor: int
    ) -> tuple[int, dict[str, int], int]:
        buckets = [{"hash": PathHasher.hash(path, self._path_hash_seed), "path": path} for path in paths]
        buckets.sort(key=lambda b: b["hash"])
        index_page_offset = cursor
        cluster_type = self._clusters.pick_file_cluster(
            C.INDEX_HEADER_SIZE + len(buckets) * C.BUCKET_SIZE,
            PageLayout.header_size(C.PAGE_TYPE_FILE, self._clusters, False),
        )
        index_page_size = self._clusters.page_size_bytes(C.PAGE_TYPE_FILE, cluster_type)
        index_pages = IndexBuckets.sequential_page_count(
            self._clusters,
            C.PAGE_TYPE_FILE,
            cluster_type,
            C.INDEX_HEADER_SIZE,
            len(buckets) * C.BUCKET_SIZE,
        )
        record_cursor = index_page_offset + index_pages * index_page_size
        record_offsets: dict[str, int] = {}
        for bucket in buckets:
            record_offsets[bucket["path"]] = record_cursor
            record_cursor += 40 + len(bucket["path"].encode())
        min_hash = buckets[0]["hash"] if buckets else 0
        max_hash = buckets[-1]["hash"] if buckets else 0
        index_header = (
            W.pack_u8(C.TYPE_INDEX_SORTED_HASH)
            + b"\0\0\0"
            + W.pack_u64le(self._path_hash_seed)
            + W.pack_u64le(len(buckets))
            + W.pack_u64le(min_hash)
            + W.pack_u64le(max_hash)
        )
        bucket_blob = b"".join(
            W.pack_u64le(b["hash"]) + W.pack_u64le(record_offsets[b["path"]]) for b in buckets
        )
        IndexBuckets.write_chain_sequential(
            self._image,
            self._clusters,
            C.PAGE_TYPE_FILE,
            cluster_type,
            index_page_offset,
            index_header,
            bucket_blob,
        )
        return index_page_offset, record_offsets, record_cursor

    def _write_index_record(
        self, record_offset: int, path: str, page_offsets: dict[str, int]
    ) -> None:
        parent = InternalPath.dirname(path)
        parent_offset = page_offsets[parent if parent != "" else ""]
        child = DirectoryReader.find_child(
            self._image, self._clusters, parent_offset, InternalPath.basename(path)
        )
        if child is None:
            raise RuntimeError(f"packed child missing for index record: {path}")
        path_b = path.encode()
        blob = (
            W.pack_u64le(PathHasher.hash(path, self._path_hash_seed))
            + W.pack_u64le(len(path_b))
            + path_b
            + W.pack_u64le(parent_offset)
            + W.pack_u64le(child.offset - parent_offset)
            + W.pack_u64le(page_offsets[path])
        )
        self._image.write(record_offset, blob)

    def _write_free_list_slots(self, free_dirs: int, free_files: int) -> None:
        dir_page = PageLayout.encode_first_page(C.PAGE_TYPE_FILE, 0, self._clusters, 0, b"")
        file_page = PageLayout.encode_first_page(C.PAGE_TYPE_FILE, 0, self._clusters, 0, b"")
        self._image.write(
            free_dirs, dir_page + b"\0" * (C.FREE_LIST_REGION_SIZE - len(dir_page))
        )
        self._image.write(
            free_files, file_page + b"\0" * (C.FREE_LIST_REGION_SIZE - len(file_page))
        )

    def _direct_children(self, dir_path: str) -> list[str]:
        prefix = f"{dir_path}/" if dir_path else ""
        children: list[str] = []
        for path in self._nodes:
            if path == dir_path:
                continue
            if dir_path == "":
                if "/" not in path:
                    children.append(path)
                continue
            if path.startswith(prefix) and "/" not in path[len(prefix) :]:
                children.append(path)
        children.sort()
        return children
