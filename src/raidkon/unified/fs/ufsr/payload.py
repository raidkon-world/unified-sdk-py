from __future__ import annotations

from .clusters import ClustersBlock
from .image import Image
from .pages import PageLayout


class PayloadReader:
    @staticmethod
    def read(
        image: Image,
        clusters: ClustersBlock,
        content_offset: int,
        logical_size: int,
    ) -> bytes:
        return PayloadReader.read_range(image, clusters, content_offset, logical_size, 0, logical_size)

    @staticmethod
    def read_range(
        image: Image,
        clusters: ClustersBlock,
        content_offset: int,
        logical_size: int,
        offset: int,
        length: int,
    ) -> bytes:
        if logical_size <= 0 or length <= 0 or offset >= logical_size:
            return b""
        length = min(length, logical_size - offset)
        skip = offset
        cursor = content_offset
        parts: list[bytes] = []

        while length > 0 and cursor != 0:
            page = PageLayout.read(image, clusters, cursor)
            page_bytes = page.content_size
            if skip >= page_bytes:
                skip -= page_bytes
                cursor = page.next_offset
                continue
            start = page.content_offset + skip
            available = page_bytes - skip
            take = min(length, available)
            parts.append(image.read(start, take))
            length -= take
            skip = 0
            cursor = page.next_offset

        return b"".join(parts)
