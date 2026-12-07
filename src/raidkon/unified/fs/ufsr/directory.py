from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import wire as W
from .child_record import ChildRecord
from .clusters import ClustersBlock
from .image import Image
from .pages import PageLayout


@dataclass(slots=True)
class DirectoryHeader:
    parent_path: str
    end_offset: int
    children_start: int


class DirectoryReader:
    @staticmethod
    def read_header(image: Image, clusters: ClustersBlock, parent_page_offset: int) -> DirectoryHeader:
        page = PageLayout.read(image, clusters, parent_page_offset)
        content = image.read(page.content_offset, page.content_size)
        parent_path_size = W.u64le(content, 0)
        parent_path = content[8 : 8 + parent_path_size].decode("utf-8", errors="replace") if parent_path_size else ""
        end_offset = W.u64le(content, 8 + parent_path_size)
        children_start = page.content_offset + 16 + parent_path_size
        return DirectoryHeader(parent_path, end_offset, children_start)

    @staticmethod
    def each_child(
        image: Image,
        clusters: ClustersBlock,
        parent_page_offset: int,
        consumer: Callable[[ChildRecord], None],
    ) -> None:
        header = DirectoryReader.read_header(image, clusters, parent_page_offset)
        end_offset = header.end_offset
        page_cursor = parent_page_offset
        first = True

        while page_cursor != 0:
            page = PageLayout.read(image, clusters, page_cursor)
            region_start = header.children_start if first else page.content_offset
            content_end = page.content_offset + page.content_size
            offset = region_start

            while offset < content_end and offset < end_offset:
                if content_end - offset < 37:
                    break
                try:
                    child = ChildRecord.read(image, clusters, offset)
                except RuntimeError:
                    break
                if child.name == "":
                    break
                step = ChildRecord.size_bytes(clusters, child.type, child.name)
                if step <= 0 or offset + step > content_end:
                    break
                if not child.deleted:
                    consumer(child)
                offset += step

            first = False
            if page.next_offset == 0 or offset >= end_offset:
                break
            page_cursor = page.next_offset

    @staticmethod
    def find_child(
        image: Image,
        clusters: ClustersBlock,
        parent_page_offset: int,
        name: str,
    ) -> ChildRecord | None:
        found: ChildRecord | None = None

        def _consumer(child: ChildRecord) -> None:
            nonlocal found
            if not child.deleted and child.name == name:
                found = child

        DirectoryReader.each_child(image, clusters, parent_page_offset, _consumer)
        return found
