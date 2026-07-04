from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app.core.errors import NotFoundError
from app.storage.local import LocalStorage


async def _chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def test_write_read_delete(tmp_path: Path) -> None:
    storage = LocalStorage(root=tmp_path)

    written = await storage.write_stream("uploads/video.mp4", _chunks(b"abc", b"defg"))
    assert written == 7
    assert storage.exists("uploads/video.mp4")
    assert storage.size("uploads/video.mp4") == 7
    assert storage.path_for("uploads/video.mp4").read_bytes() == b"abcdefg"

    storage.delete("uploads/video.mp4")
    assert not storage.exists("uploads/video.mp4")


async def test_size_missing_raises(tmp_path: Path) -> None:
    storage = LocalStorage(root=tmp_path)
    with pytest.raises(NotFoundError):
        storage.size("nope.mp4")


def test_key_cannot_escape_root(tmp_path: Path) -> None:
    storage = LocalStorage(root=tmp_path)
    with pytest.raises(ValueError):
        storage.path_for("../../etc/passwd")
