from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.main import create_app
from app.models import ImportOrigin, Job, JobStatus, Project, SourceVideo


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _seed_failed_job(db_session: AsyncSession) -> Job:
    project = Project(title="Retry me")
    video = SourceVideo(project=project, origin=ImportOrigin.UPLOAD, file_path="uploads/a.mp4")
    job = Job(
        project=project,
        kind="process",
        status=JobStatus.FAILED,
        error="ffmpeg exploded",
        params={"discovery_mode": "generous", "background_blur": 80, "audio_cleanup": "strong"},
    )
    db_session.add_all([project, video, job])
    await db_session.commit()
    return job


def _client(db_session: AsyncSession) -> httpx.AsyncClient:
    app = create_app()

    async def _override():
        yield db_session

    app.dependency_overrides[get_db_session] = _override
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_retry_failed_job_reuses_original_params(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = await _seed_failed_job(db_session)
    dispatched: list[dict] = []
    monkeypatch.setattr(
        "app.api.jobs.dispatch_process",
        lambda job_id, video_id, params: dispatched.append(params) or "task-123",
    )

    async with _client(db_session) as client:
        resp = await client.post(f"/api/jobs/{job.id}/retry")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] != str(job.id)
    assert body["status"] == "queued"
    assert dispatched == [job.params]


async def test_retry_rejects_running_and_non_process_jobs(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = Project(title="Not retryable")
    video = SourceVideo(project=project, origin=ImportOrigin.UPLOAD, file_path="uploads/b.mp4")
    running = Job(project=project, kind="process", status=JobStatus.RUNNING)
    rerender = Job(project=project, kind="rerender", status=JobStatus.FAILED)
    db_session.add_all([project, video, running, rerender])
    await db_session.commit()
    monkeypatch.setattr(
        "app.api.jobs.dispatch_process",
        lambda *args: pytest.fail("must not dispatch"),
    )

    async with _client(db_session) as client:
        assert (await client.post(f"/api/jobs/{running.id}/retry")).status_code == 422
        assert (await client.post(f"/api/jobs/{rerender.id}/retry")).status_code == 422
