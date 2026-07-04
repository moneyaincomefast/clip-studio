"""Job status endpoints (polling fallback; live updates come via WebSocket)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.errors import NotFoundError, ValidationFailedError
from app.models import Job, JobStatus, SourceVideo
from app.schemas.api import JobOut
from app.services.jobs import create_job, dispatch_process

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=list[JobOut])
async def list_jobs(
    project_id: uuid.UUID | None = None,
    limit: int = 50,
    session: AsyncSession = Depends(get_db_session),
) -> list[JobOut]:
    query = select(Job).order_by(Job.created_at.desc()).limit(min(limit, 200))
    if project_id is not None:
        query = query.where(Job.project_id == project_id)
    result = await session.execute(query)
    return [JobOut.model_validate(j) for j in result.scalars().all()]


@router.get("/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)) -> JobOut:
    job = await session.get(Job, job_id)
    if job is None:
        raise NotFoundError("job not found")
    return JobOut.model_validate(job)


@router.post("/{job_id}/retry", response_model=JobOut)
async def retry_job(job_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)) -> JobOut:
    """Re-run a failed process job as a new job with the original settings."""
    job = await session.get(Job, job_id)
    if job is None:
        raise NotFoundError("job not found")
    if job.kind != "process":
        raise ValidationFailedError("only process jobs can be retried — re-render the clip instead")
    if job.status not in (JobStatus.FAILED, JobStatus.CANCELLED):
        raise ValidationFailedError("only failed or cancelled jobs can be retried")

    result = await session.execute(
        select(SourceVideo).where(SourceVideo.project_id == job.project_id)
    )
    video = result.scalars().first()
    if video is None:
        raise NotFoundError("project has no source video")

    new_job = await create_job(
        session, project_id=job.project_id, kind="process", params=job.params
    )
    await session.commit()
    new_job.celery_task_id = dispatch_process(new_job.id, video.id, job.params)
    await session.commit()
    return JobOut.model_validate(new_job)
