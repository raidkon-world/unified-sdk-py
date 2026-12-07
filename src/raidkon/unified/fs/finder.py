from __future__ import annotations

import glob
import os
from dataclasses import dataclass

from .entity import Entity
from .options import PathMode
from .path import Path


@dataclass(slots=True)
class FinderOption:
    mark_directories: bool = False
    sort_results: bool = True
    match_literal_when_no_wildcards: bool = True
    no_backslash_escape: bool = False
    only_directories: bool = False
    stop_on_read_error: bool = False
    expand_braces: bool = True
    root: Path | None = None
    base: Path | None = None
    read_mode: PathMode = PathMode.Lazy
    skip_dot_dirs: bool = True
    filter_callback: callable | None = None

    def setRoot(self, path: Path | None) -> "FinderOption":
        self.root = path
        return self

    def getRoot(self) -> Path | None:
        return self.root

    def setBase(self, path: Path | None) -> "FinderOption":
        self.base = path
        return self

    def getBase(self) -> Path | None:
        return self.base

    def setReadMode(self, mode: PathMode) -> "FinderOption":
        self.read_mode = mode
        return self

    def getReadMode(self) -> PathMode:
        return self.read_mode

    def setSkipDotDirs(self, skip: bool = True) -> "FinderOption":
        self.skip_dot_dirs = skip
        return self

    def isSkipDotDirs(self) -> bool:
        return self.skip_dot_dirs

    def setFilterCallback(self, fn) -> "FinderOption":
        self.filter_callback = fn
        return self

    def hasFilterCallback(self) -> bool:
        return self.filter_callback is not None

    def clearFilterCallback(self) -> "FinderOption":
        self.filter_callback = None
        return self

    def getFilterCallback(self):
        return self.filter_callback


class Finder:
    def __init__(self) -> None:
        self._pattern = ""
        self._options = FinderOption()

    @classmethod
    def create(cls) -> "Finder":
        return cls()

    def getPattern(self) -> str:
        return self._pattern

    def setPattern(self, pattern: str) -> "Finder":
        self._pattern = pattern
        return self

    def getOptions(self) -> FinderOption:
        return self._options

    def setOptions(self, options: FinderOption) -> "Finder":
        self._options = options
        return self

    def _resolve_glob(self) -> str:
        root = self._options.root.getNormalize(True) if self._options.root else "/"
        base = self._options.base.getNormalize(True) if self._options.base else root
        if os.path.isabs(self._pattern):
            return self._pattern
        return os.path.join(base, self._pattern)

    def entities(self) -> list[Entity]:
        pattern = self._resolve_glob()
        hits = glob.glob(pattern, recursive=True)
        if self._options.sort_results:
            hits.sort()
        out: list[Entity] = []
        for hit in hits:
            if self._options.skip_dot_dirs and any(part.startswith(".") for part in hit.split("/")):
                continue
            if self._options.only_directories and not os.path.isdir(hit):
                continue
            ent = Path.of(hit).entity()
            if self._options.filter_callback and not self._options.filter_callback(ent):
                continue
            out.append(ent)
        return out

    def iterator(self):
        for entity in self.entities():
            yield entity
