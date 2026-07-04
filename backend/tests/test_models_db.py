from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Clip,
    ClipCategory,
    ClipStatus,
    ImportOrigin,
    Job,
    JobStatus,
    Project,
    SourceVideo,
    Transcript,
)


async def test_project_graph_roundtrip(db_session: AsyncSession) -> None:
    project = Project(title="My podcast episode")
    video = SourceVideo(
        project=project,
        origin=ImportOrigin.UPLOAD,
        file_path="uploads/abc.mp4",
        duration_s=5400.0,
        width=1920,
        height=1080,
        fps=29.97,
        size_bytes=6 * 1024**3,  # >2GB exercises BigInteger
    )
    transcript = Transcript(
        source_video=video,
        language="en",
        text="hello world",
        artifact_path="work/abc/transcribe.json",
    )
    clip = Clip(
        project=project,
        source_video=video,
        start_s=120.0,
        end_s=165.0,
        duration_target=45,
        category=ClipCategory.HOOK,
        virality_score=87.5,
        rationale="Strong opening question",
        artifacts={"crop_path": "work/abc/crop.json"},
    )
    job = Job(project=project, kind="process", params={"source_video_id": "abc"})

    db_session.add_all([project, video, transcript, clip, job])
    await db_session.commit()

    loaded = (
        await db_session.execute(select(Project).where(Project.title == "My podcast episode"))
    ).scalar_one()
    assert loaded.id == project.id

    loaded_video = (await db_session.execute(select(SourceVideo))).scalar_one()
    assert loaded_video.size_bytes == 6 * 1024**3
    assert loaded_video.origin is ImportOrigin.UPLOAD

    loaded_clip = (await db_session.execute(select(Clip))).scalar_one()
    assert loaded_clip.status is ClipStatus.CANDIDATE
    assert loaded_clip.artifacts["crop_path"] == "work/abc/crop.json"

    loaded_job = (await db_session.execute(select(Job))).scalar_one()
    assert loaded_job.status is JobStatus.QUEUED
    assert loaded_job.progress == 0.0


async def test_cascade_delete(db_session: AsyncSession) -> None:
    project = Project(title="temp")
    video = SourceVideo(project=project, origin=ImportOrigin.YOUTUBE, source_url="https://x")
    db_session.add_all([project, video])
    await db_session.commit()

    await db_session.delete(project)
    await db_session.commit()

    assert (await db_session.execute(select(SourceVideo))).scalar_one_or_none() is None
