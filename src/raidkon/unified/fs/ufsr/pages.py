from __future__ import annotations

from dataclasses import dataclass

from . import constants as C
from . import wire as W
from .clusters import ClustersBlock
from .image import Image


@dataclass(slots=True)
class PageView:
    page_offset: int
    page_type: int
    cluster_type: int
    page_size_bytes: int
    content_offset: int
    content_size: int
    next_offset: int
    is_continuation: bool
    chain_start_offset: int


class PageLayout:
    @staticmethod
    def read(
        image: Image,
        clusters: ClustersBlock,
        page_offset: int,
    ) -> PageView:
        flags = W.u8(image.read(page_offset, 1), 0)
        page_continue = (flags >> 2) & 1
        if page_continue == 1:
            header = image.read(page_offset, 17)
            chain_start = W.u64le(header, 1)
            next_offset = W.u64le(header, 9)
            chain = PageLayout.read(image, clusters, chain_start)
            content_offset = page_offset + 17
            content_size = chain.page_size_bytes - 17
            return PageView(
                page_offset,
                chain.page_type,
                chain.cluster_type,
                chain.page_size_bytes,
                content_offset,
                content_size,
                next_offset,
                True,
                chain_start,
            )

        page_type = flags & 3
        type_bytes = clusters.dir_type_bytes() if page_type == C.PAGE_TYPE_DIR else clusters.file_type_bytes()
        header_size = 1 + type_bytes + 8
        header = image.read(page_offset, header_size)
        bits = clusters.dun_bits if page_type == C.PAGE_TYPE_DIR else clusters.fun_bits
        cluster_type = W.u_le(header, 1, bits)
        next_offset = W.u64le(header, 1 + type_bytes)
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        return PageView(
            page_offset,
            page_type,
            cluster_type,
            page_size,
            page_offset + header_size,
            page_size - header_size,
            next_offset,
            False,
            page_offset,
        )

    @staticmethod
    def header_size(page_type: int, clusters: ClustersBlock, continuation: bool) -> int:
        if continuation:
            return 17
        type_bytes = clusters.dir_type_bytes() if page_type == C.PAGE_TYPE_DIR else clusters.file_type_bytes()
        return 1 + type_bytes + 8

    @staticmethod
    def encode_continuation_page(
        chain_start_offset: int,
        clusters: ClustersBlock,
        page_type: int,
        cluster_type: int,
        next_offset: int,
        content: bytes,
    ) -> bytes:
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        header = W.pack_u8(4) + W.pack_u64le(chain_start_offset) + W.pack_u64le(next_offset)
        pad = b"\0" * (page_size - len(header) - len(content))
        return header + content + pad

    @staticmethod
    def encode_first_page(
        page_type: int,
        cluster_type: int,
        clusters: ClustersBlock,
        next_offset: int,
        content: bytes,
    ) -> bytes:
        type_bytes = clusters.dir_type_bytes() if page_type == C.PAGE_TYPE_DIR else clusters.file_type_bytes()
        bits = clusters.dun_bits if page_type == C.PAGE_TYPE_DIR else clusters.fun_bits
        page_size = clusters.page_size_bytes(page_type, cluster_type)
        header = (
            W.pack_u8(page_type & 3)
            + W.pack_u(bits, cluster_type)
            + W.pack_u64le(next_offset)
        )
        pad_len = page_size - len(header) - len(content)
        if pad_len < 0:
            raise RuntimeError("page content exceeds cluster capacity")
        return header + content + (b"\0" * pad_len)
