"""Two-track link ingest: instant previews, info sidecars, download overlap."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.main import create_app
from app.pipeline.ingest.importers import read_info_sidecar, write_info_sidecar
from app.pipeline.orchestrator import _SourceHandle
from app.schemas.api import LinkPreview


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _client(db_session: AsyncSession) -> httpx.AsyncClient:
    app = create_app()

    async def _override():
        yield db_session

    app.dependency_overrides[get_db_session] = _override
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


# ------------------------------------------------------------- info sidecar


def test_info_sidecar_roundtrip(tmp_path: Path) -> None:
    write_info_sidecar(tmp_path, {"title": "Togi goes wild", "duration": 731.5, "junk": object})
    info = read_info_sidecar(tmp_path)
    assert info["title"] == "Togi goes wild"
    assert info["duration"] == 731.5
    assert "junk" not in info


def test_info_sidecar_missing_or_corrupt(tmp_path: Path) -> None:
    assert read_info_sidecar(tmp_path) == {}
    (tmp_path / "info.json").write_text("{not json")
    assert read_info_sidecar(tmp_path) == {}


# ------------------------------------------------------------ source handle


class _FakeImporter:
    def __init__(self, path: Path, delay: float = 0.05, error: Exception | None = None) -> None:
        self.path = path
        self.delay = delay
        self.error = error

    def supports(self, url: str) -> bool:
        return True

    def fetch(self, url: str, dest_dir: Path, progress) -> Path:
        progress(0.5, "downloading 50%")
        time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        progress(1.0, "download finished")
        self.path.write_bytes(b"video")
        return self.path

    def fetch_audio(self, url: str, dest_dir: Path, progress) -> Path:
        raise NotImplementedError


def test_source_handle_ready_returns_immediately(tmp_path: Path) -> None:
    handle = _SourceHandle.ready(tmp_path / "v.mp4")
    assert handle.wait(lambda f, m: None) == tmp_path / "v.mp4"


def test_source_handle_downloads_in_background(tmp_path: Path) -> None:
    importer = _FakeImporter(tmp_path / "v.mp4", delay=0.1)
    handle = _SourceHandle.downloading(importer, "https://x", tmp_path)
    # The caller thread is free while the download runs.
    assert handle.path is None
    events: list[tuple[float, str]] = []
    path = handle.wait(lambda f, m: events.append((f, m)))
    assert path.read_bytes() == b"video"
    assert events[-1] == (1.0, "video downloaded")
    # Second wait is a no-op.
    assert handle.wait(lambda f, m: pytest.fail("should not re-wait")) == path


def test_source_handle_propagates_download_error(tmp_path: Path) -> None:
    importer = _FakeImporter(tmp_path / "v.mp4", error=RuntimeError("network died"))
    handle = _SourceHandle.downloading(importer, "https://x", tmp_path)
    with pytest.raises(RuntimeError, match="network died"):
        handle.wait(lambda f, m: None)


def test_source_handle_wait_overlaps_other_work(tmp_path: Path) -> None:
    """wait() joins a download that finished while ML stages were running."""
    importer = _FakeImporter(tmp_path / "v.mp4", delay=0.05)
    handle = _SourceHandle.downloading(importer, "https://x", tmp_path)
    done = threading.Event()

    def ml_work() -> None:  # stand-in for transcribe/analyze
        time.sleep(0.15)
        done.set()

    worker = threading.Thread(target=ml_work)
    worker.start()
    worker.join()
    assert done.is_set()
    start = time.monotonic()
    handle.wait(lambda f, m: None)
    assert time.monotonic() - start < 0.05  # download already finished


# ------------------------------------------------------------- link preview


async def test_preview_uses_oembed_for_youtube(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_oembed(url: str) -> LinkPreview:
        return LinkPreview(title="Video title", author="Channel", provider="oembed")

    monkeypatch.setattr("app.api.imports._oembed_preview", fake_oembed)
    monkeypatch.setattr(
        "app.api.imports.YtDlpImporter.probe_info",
        staticmethod(lambda url: pytest.fail("yt-dlp fallback must not run")),
    )
    async with _client(db_session) as client:
        resp = await client.get(
            "/api/imports/link/preview", params={"url": "https://www.youtube.com/watch?v=abc"}
        )
    assert resp.status_code == 200
    assert resp.json() == {
        "title": "Video title",
        "author": "Channel",
        "thumbnail_url": None,
        "duration_s": None,
        "provider": "oembed",
    }


async def test_preview_falls_back_to_ytdlp(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.api.imports.YtDlpImporter.probe_info",
        staticmethod(
            lambda url: {"title": "VOD", "uploader": "togi", "duration": 4210, "thumbnail": "t.jpg"}
        ),
    )
    async with _client(db_session) as client:
        resp = await client.get(
            "/api/imports/link/preview", params={"url": "https://www.twitch.tv/videos/1"}
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["title"] == "VOD"
    assert body["author"] == "togi"
    assert body["duration_s"] == 4210.0
    assert body["provider"] == "yt-dlp"


async def test_preview_rejects_non_http(db_session: AsyncSession) -> None:
    async with _client(db_session) as client:
        resp = await client.get("/api/imports/link/preview", params={"url": "file:///etc/passwd"})
    assert resp.status_code == 422


async def test_import_link_uses_preview_title(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.imports.dispatch_process", lambda job_id, video_id, params: "t-1")
    async with _client(db_session) as client:
        resp = await client.post(
            "/api/imports/link",
            json={"url": "https://www.youtube.com/watch?v=abc", "title": "Named from preview"},
        )
    assert resp.status_code == 200
    assert resp.json()["project"]["title"] == "Named from preview"


async def test_import_link_without_title_keeps_url(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.imports.dispatch_process", lambda job_id, video_id, params: "t-1")
    async with _client(db_session) as client:
        resp = await client.post(
            "/api/imports/link", json={"url": "https://www.youtube.com/watch?v=abc"}
        )
    assert resp.status_code == 200
    assert resp.json()["project"]["title"].startswith("https://")
