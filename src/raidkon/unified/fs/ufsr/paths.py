from __future__ import annotations


class InternalPath:
    @staticmethod
    def norm(path: str) -> str:
        path = path.replace("\\", "/").strip("/")
        if path in ("", "."):
            return ""
        segments: list[str] = []
        for segment in path.split("/"):
            if segment in ("", "."):
                continue
            if segment == "..":
                if segments:
                    segments.pop()
                continue
            segments.append(segment)
        return "/".join(segments)

    @staticmethod
    def to_internal(mount_path: str, canonical_path: str) -> str | None:
        mount = mount_path.rstrip("/")
        if canonical_path == mount:
            return ""
        prefix = mount + "/"
        if not canonical_path.startswith(prefix):
            return None
        return InternalPath.norm(canonical_path[len(prefix) :])

    @staticmethod
    def from_internal(mount_path: str, internal: str) -> str:
        mount = mount_path.rstrip("/")
        return mount if internal == "" else f"{mount}/{internal}"

    @staticmethod
    def dirname(internal: str) -> str:
        if internal == "":
            return ""
        pos = internal.rfind("/")
        return "" if pos < 0 else internal[:pos]

    @staticmethod
    def basename(internal: str) -> str:
        if internal == "":
            return ""
        pos = internal.rfind("/")
        return internal if pos < 0 else internal[pos + 1 :]

    @staticmethod
    def join(parent: str, name: str) -> str:
        return name if parent == "" else f"{parent}/{name}"

    @staticmethod
    def depth(internal: str) -> int:
        return 0 if internal == "" else internal.count("/") + 1

    @staticmethod
    def segments(internal: str) -> list[str]:
        return [] if internal == "" else internal.split("/")
