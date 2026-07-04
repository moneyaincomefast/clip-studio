"""Local-filesystem storage under DATA_DIR."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

from app.config import get_settings
from app.core.errors import NotFoundError


class LocalStorage:
    """Keys are paths relative to the data directory, e.g. 'uploads/<id>.mp4'."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or get_settings().resolve_data_dir()).resolve()

    def path_for(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"storage key escapes data dir: {key!r}")
        return path

    async def write_stream(self, key: str, chunks: AsyncIterator[bytes]) -> int:
        path = self.path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        total = 0
        tmp = path.with_suffix(path.suffix + ".part")
        try:
            with tmp.open("wb") as f:
                async for chunk in chunks:
                    f.write(chunk)
                    total += len(chunk)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return total

    def exists(self, key: str) -> bool:
        return self.path_for(key).exists()

    def delete(self, key: str) -> None:
        self.path_for(key).unlink(missing_ok=True)

    def size(self, key: str) -> int:
        path = self.path_for(key)
        if not path.exists():
            raise NotFoundError(f"no stored file for key {key!r}")
        return path.stat().st_size


def get_storage() -> LocalStorage:
    return LocalStorage()
