"""Projects: listing, detail, delete, process trigger, transcript."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.core.db import get_db_session
from app.core.errors import NotFoundError, ValidationFailedError
from app.models import Clip, Project, SourceVideo, Transcript
from app.schemas.api import (
    ClipOut,
    JobOut,
    ProcessRequest,
    ProjectDetailOut,
    ProjectOut,
    SourceVideoOut,
)
from app.services.jobs import create_job, dispatch_process

router = APIRouter(prefix="/projects", tags=["projects"])


def clip_to_out(clip: Clip) -> ClipOut:
    out = ClipOut.model_validate(clip)
    for thumb, orm in zip(out.thumbnails, clip.thumbnails, strict=True):
        thumb.url = _media_url(orm.file_path)
    for export, orm in zip(out.exports, clip.exports, strict=True):
        export.url = _media_url(orm.file_path) if orm.file_path else ""
    return out


def _media_url(file_path: str) -> str:
    data_dir = get_settings().resolve_data_dir()
    try:
        rel = Path(file_path).resolve().relative_to(data_dir)
    except ValueError:
        return ""
    return f"/api/media/{rel}"


def _videos_out(videos: list[SourceVideo]) -> list[SourceVideoOut]:
    out = []
    for video in videos:
        item = SourceVideoOut.model_validate(video)
        if video.file_path:
            item.media_url = _media_url(video.file_path)
        out.append(item)
    return out


@router.get("", response_model=list[ProjectOut])
async def list_projects(session: AsyncSession = Depends(get_db_session)) -> list[ProjectOut]:
    result = await session.execute(
        select(Project)
        .options(selectinload(Project.source_videos))
        .order_by(Project.created_at.desc())
    )
    projects = []
    for project in result.scalars().all():
        out = ProjectOut.model_validate(project)
        out.source_videos = _videos_out(project.source_videos)
        projects.append(out)
    return projects


@router.get("/{project_id}", response_model=ProjectDetailOut)
async def get_project(
    project_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)
) -> ProjectDetailOut:
    result = await session.execute(
        select(Project)
        .where(Project.id == project_id)
        .options(
            selectinload(Project.source_videos),
            selectinload(Project.jobs),
            selectinload(Project.clips).selectinload(Clip.thumbnails),
            selectinload(Project.clips).selectinload(Clip.exports),
            selectinload(Project.clips).selectinload(Clip.caption_tracks),
        )
    )
    project = result.scalar_one_or_none()
    if project is None:
        raise NotFoundError("project not found")

    out = ProjectDetailOut.model_validate(project)
    out.source_videos = _videos_out(project.source_videos)
    out.clips = [clip_to_out(c) for c in project.clips]
    out.clips.sort(key=lambda c: c.virality_score or 0, reverse=True)
    out.jobs = sorted(
        (JobOut.model_validate(j) for j in project.jobs),
        key=lambda j: j.created_at,
        reverse=True,
    )
    return out


@router.delete("/{project_id}", status_code=204)
async def delete_project(
    project_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)
) -> None:
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError("project not found")

    settings = get_settings()
    result = await session.execute(select(SourceVideo).where(SourceVideo.project_id == project_id))
    for video in result.scalars():
        for folder in (
            settings.work_dir / str(video.id),
            settings.exports_dir / str(video.id),
            settings.uploads_dir / str(video.id),
        ):
            shutil.rmtree(folder, ignore_errors=True)
        if video.file_path:
            Path(video.file_path).unlink(missing_ok=True)

    await session.delete(project)
    await session.commit()


@router.post("/{project_id}/process", response_model=JobOut)
async def process_project(
    project_id: uuid.UUID,
    request: ProcessRequest,
    session: AsyncSession = Depends(get_db_session),
) -> JobOut:
    result = await session.execute(select(SourceVideo).where(SourceVideo.project_id == project_id))
    video = result.scalars().first()
    if video is None:
        raise NotFoundError("project has no source video")

    job = await create_job(
        session, project_id=project_id, kind="process", params=request.model_dump()
    )
    await session.commit()
    task_id = dispatch_process(job.id, video.id, request.model_dump())
    job.celery_task_id = task_id
    await session.commit()
    return JobOut.model_validate(job)


@router.get("/{project_id}/transcript")
async def get_transcript(
    project_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)
) -> dict:
    result = await session.execute(
        select(Transcript)
        .join(SourceVideo, Transcript.source_video_id == SourceVideo.id)
        .where(SourceVideo.project_id == project_id)
    )
    transcript = result.scalars().first()
    if transcript is None:
        raise NotFoundError("no transcript yet")
    path = Path(transcript.artifact_path)
    if not path.exists():
        raise ValidationFailedError("transcript artifact missing")
    return json.loads(path.read_text())
