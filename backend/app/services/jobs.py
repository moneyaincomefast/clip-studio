"""Job creation + task dispatch (called from API routes)."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job, JobStatus


async def create_job(
    session: AsyncSession,
    *,
    project_id: uuid.UUID,
    kind: str,
    params: dict | None = None,
) -> Job:
    job = Job(project_id=project_id, kind=kind, status=JobStatus.QUEUED, params=params or {})
    session.add(job)
    await session.flush()
    return job


def dispatch_process(job_id: uuid.UUID, source_video_id: uuid.UUID, params: dict) -> str:
    from app.workers.tasks import process_source

    result = process_source.delay(str(job_id), str(source_video_id), params)
    return result.id


def dispatch_rerender(job_id: uuid.UUID, clip_id: uuid.UUID, params: dict) -> str:
    from app.workers.tasks import rerender_clip

    result = rerender_clip.delay(str(job_id), str(clip_id), params)
    return result.id


def dispatch_translate(job_id: uuid.UUID, clip_id: uuid.UUID, language: str, dub: bool) -> str:
    from app.workers.tasks import translate_clip

    result = translate_clip.delay(str(job_id), str(clip_id), language, dub)
    return result.id
