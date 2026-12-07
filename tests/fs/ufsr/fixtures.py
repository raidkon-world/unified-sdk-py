"""Build minimal UFSR 0.0.1 example image per docs/ufsr/example.md."""

from __future__ import annotations

from raidkon.unified.fs.ufsr import constants as C
from raidkon.unified.fs.ufsr import wire as W
from raidkon.unified.fs.ufsr.child_record import ChildRecord
from raidkon.unified.fs.ufsr.clusters import ClustersBlock
from raidkon.unified.fs.ufsr.pages import PageLayout
from raidkon.unified.fs.ufsr.path_hasher import PathHasher

PATH_HASH_SEED = 0x1234567890ABCDEF
HELLO_HASH = PathHasher.hash("hello.txt", PATH_HASH_SEED)


def build_empty_image(path: str, allow_write: bool = True) -> None:
    """Minimal valid UFSR with root dir only."""
    from raidkon.unified.fs.ufsr.image import Image
    from raidkon.unified.fs.ufsr.pages import PageLayout

    clusters = ClustersBlock.from_string(b"1.4;2.4")
    clusters_raw = clusters.serialize()
    clusters_len = len(clusters_raw)
    free_dirs = C.CLUSTERS_OFFSET + clusters_len
    free_files = free_dirs + C.FREE_LIST_REGION_SIZE
    data_start = free_files + C.FREE_LIST_REGION_SIZE
    root_offset = data_start
    image_size = root_offset + clusters.page_size_bytes(C.PAGE_TYPE_DIR, 0)

    with open(path, "wb") as fp:
        fp.truncate(image_size)

    image = Image(path, writable=allow_write)
    sb = (
        C.MAGIC
        + W.pack_u32le(C.FORMAT_VERSION)
        + W.pack_u64le(root_offset)
        + W.pack_u64le(0)
        + W.pack_u64le(clusters_len)
        + W.pack_u64le(free_dirs)
        + W.pack_u64le(free_files)
        + W.pack_u64le(image_size)
    )
    image.write(0, sb)
    image.write(C.CLUSTERS_OFFSET, clusters_raw)
    header_size = PageLayout.header_size(C.PAGE_TYPE_DIR, clusters, False)
    end_offset = root_offset + header_size + 16
    dir_header = W.pack_u64le(0) + W.pack_u64le(end_offset)
    root_page = PageLayout.encode_first_page(C.PAGE_TYPE_DIR, 0, clusters, 0, dir_header)
    image.write(root_offset, root_page)
    image.close()


def build_example_image(path: str) -> None:
    clusters = ClustersBlock.from_string(b"1.4;2.4")
    clusters_raw = clusters.serialize()
    clusters_len = len(clusters_raw)
    free_dirs = C.CLUSTERS_OFFSET + clusters_len
    free_files = free_dirs + C.FREE_LIST_REGION_SIZE
    data_start = free_files + C.FREE_LIST_REGION_SIZE

    root_offset = data_start
    file_offset = root_offset + clusters.page_size_bytes(C.PAGE_TYPE_DIR, 0)
    index_offset = file_offset + clusters.page_size_bytes(C.PAGE_TYPE_FILE, 0)
    record_offset = index_offset + clusters.page_size_bytes(C.PAGE_TYPE_FILE, 0)
    image_size = record_offset + 49

    with open(path, "wb") as fp:
        fp.truncate(image_size)

    from raidkon.unified.fs.ufsr.image import Image

    image = Image(path, writable=True)

    sb = (
        C.MAGIC
        + W.pack_u32le(C.FORMAT_VERSION)
        + W.pack_u64le(root_offset)
        + W.pack_u64le(index_offset)
        + W.pack_u64le(clusters_len)
        + W.pack_u64le(free_dirs)
        + W.pack_u64le(free_files)
        + W.pack_u64le(image_size)
    )
    image.write(0, sb)
    image.write(C.CLUSTERS_OFFSET, clusters_raw)

    child_offset = root_offset + PageLayout.header_size(C.PAGE_TYPE_DIR, clusters, False) + 16
    child_blob = ChildRecord.encode(
        clusters,
        C.CHILD_TYPE_FILE,
        0o644,
        0,
        0,
        "hello.txt",
        3,
        0,
        1,
        file_offset,
    )
    end_offset = child_offset + len(child_blob)
    dir_header = W.pack_u64le(0) + W.pack_u64le(end_offset) + child_blob
    root_page = PageLayout.encode_first_page(C.PAGE_TYPE_DIR, 0, clusters, 0, dir_header)
    image.write(root_offset, root_page)

    payload = b"Hi\n"
    file_page = PageLayout.encode_first_page(C.PAGE_TYPE_FILE, 0, clusters, 0, payload)
    image.write(file_offset, file_page)

    bucket_blob = W.pack_u64le(HELLO_HASH) + W.pack_u64le(record_offset)
    index_header = (
        W.pack_u8(C.TYPE_INDEX_SORTED_HASH)
        + b"\0\0\0"
        + W.pack_u64le(PATH_HASH_SEED)
        + W.pack_u64le(1)
        + W.pack_u64le(HELLO_HASH)
        + W.pack_u64le(HELLO_HASH)
        + bucket_blob
    )
    index_page = PageLayout.encode_first_page(C.PAGE_TYPE_FILE, 0, clusters, 0, index_header)
    image.write(index_offset, index_page)

    path_b = b"hello.txt"
    record = (
        W.pack_u64le(HELLO_HASH)
        + W.pack_u64le(len(path_b))
        + path_b
        + W.pack_u64le(root_offset)
        + W.pack_u64le(child_offset - root_offset)
        + W.pack_u64le(file_offset)
    )
    image.write(record_offset, record)
    image.close()
