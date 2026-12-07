from __future__ import annotations

from dataclasses import dataclass

from .backend import Fs
from .host import HostFs


@dataclass(slots=True)
class _AliasEntry:
    mount: str
    destinations: list[str]
    default_dest: str


class AliasRegistry:
    def __init__(self) -> None:
        self._entries: dict[str, _AliasEntry] = {}

    def register(
        self,
        mount: str,
        dest: str | list[str],
        replace: bool = False,
        defaultDest: str | None = None,
    ) -> None:
        key = mount.rstrip("/") or "/"
        if key in self._entries and not replace:
            raise ValueError(f"mount already exists: {key}")
        values = [dest] if isinstance(dest, str) else list(dest)
        if not values:
            raise ValueError("dest must not be empty")
        default = defaultDest if defaultDest is not None else values[0]
        self._entries[key] = _AliasEntry(key, values, default)

    def unregister(self, mount: str) -> None:
        self._entries.pop(mount.rstrip("/") or "/", None)

    def clear(self) -> None:
        self._entries.clear()

    def has(self, mount: str) -> bool:
        return (mount.rstrip("/") or "/") in self._entries

    def list(self) -> list[str]:
        return sorted(self._entries.keys())

    def resolve(self, path: str) -> str:
        norm = path or "/"
        for mount in sorted(self._entries.keys(), key=len, reverse=True):
            if norm == mount or norm.startswith(mount + "/"):
                entry = self._entries[mount]
                suffix = norm[len(mount) :]
                return entry.default_dest.rstrip("/") + suffix
        return norm


class FsRegistry:
    def __init__(self) -> None:
        self._entries: dict[str, tuple[int, Fs]] = {}
        self._native = HostFs("/")

    def register(self, pathPrefix: str, handler: Fs, priority: int = 0) -> None:
        self._entries[pathPrefix] = (priority, handler)

    def unregister(self, handler: Fs) -> None:
        keys = [k for k, (_, h) in self._entries.items() if h is handler]
        for key in keys:
            self._entries.pop(key, None)

    def unregisterByPrefix(self, pathPrefix: str) -> None:
        self._entries.pop(pathPrefix, None)

    def clear(self) -> None:
        self._entries.clear()

    def has(self, pathPrefix: str) -> bool:
        return pathPrefix in self._entries

    def list(self) -> list[str]:
        return sorted(self._entries.keys())

    def get(self, pathPrefix: str) -> Fs | None:
        hit = self._entries.get(pathPrefix)
        return hit[1] if hit is not None else None

    def resolve(self, path: str) -> Fs:
        for prefix in sorted(self._entries.keys(), key=len, reverse=True):
            if path.startswith(prefix):
                return self._entries[prefix][1]
        return self._native

    def native(self) -> Fs:
        return self._native


alias_registry = AliasRegistry()
fs_registry = FsRegistry()
