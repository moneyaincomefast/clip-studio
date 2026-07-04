"""Storage abstraction.

Local filesystem is the default; an S3-compatible backend can implement the
same protocol later without touching callers.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class Storage(Protocol):
    """Stores and retrieves media files by a storage-relative key."""

    def path_for(self, key: str) -> Path:
        """Absolute local path for a key (downloads remote objects if needed)."""
        ...

    async def write_stream(self, key: str, chunks: AsyncIterator[bytes]) -> int:
        """Persist a byte stream under `key`; returns total bytes written."""
        ...

    def exists(self, key: str) -> bool: ...

    def delete(self, key: str) -> None: ...

    def size(self, key: str) -> int: ...
