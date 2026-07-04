"""Clip endpoints: detail, re-render, translate, thumbnail selection, themes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.db import get_db_session
from app.core.errors import ConflictError, NotFoundError
from app.models import Clip, ClipStatus
from app.pipeline.captions.themes import load_themes
from app.schemas.api import (
    ClipOut,
    JobOut,
    RerenderRequest,
    SelectThumbnailRequest,
    ThemeOut,
    TranslateRequest,
)
from app.services.jobs import create_job, dispatch_rerender, dispatch_translate

router = APIRouter(prefix="/clips", tags=["clips"])


async def _load_clip(session: AsyncSession, clip_id: uuid.UUID) -> Clip:
    result = await session.execute(
        select(Clip)
        .where(Clip.id == clip_id)
        .options(
            selectinload(Clip.thumbnails),
            selectinload(Clip.exports),
            selectinload(Clip.caption_tracks),
        )
    )
    clip = result.scalar_one_or_none()
    if clip is None:
        raise NotFoundError("clip not found")
    return clip


@router.get("/themes", response_model=list[ThemeOut])
async def list_themes() -> list[ThemeOut]:
    return [ThemeOut.model_validate(t.model_dump()) for t in load_themes().values()]


@router.get("/{clip_id}", response_model=ClipOut)
async def get_clip(clip_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)) -> ClipOut:
    from app.api.projects import clip_to_out

    return clip_to_out(await _load_clip(session, clip_id))


@router.post("/{clip_id}/rerender", response_model=JobOut)
async def rerender(
    clip_id: uuid.UUID,
    request: RerenderRequest,
    session: AsyncSession = Depends(get_db_session),
) -> JobOut:
    clip = await _load_clip(session, clip_id)
    if clip.status == ClipStatus.RENDERING:
        raise ConflictError("clip is already rendering")

    params = request.model_dump(exclude_none=True)
    job = await create_job(session, project_id=clip.project_id, kind="rerender", params=params)
    await session.commit()
    job.celery_task_id = dispatch_rerender(job.id, clip_id, params)
    await session.commit()
    return JobOut.model_validate(job)


@router.post("/{clip_id}/translate", response_model=JobOut)
async def translate(
    clip_id: uuid.UUID,
    request: TranslateRequest,
    session: AsyncSession = Depends(get_db_session),
) -> JobOut:
    clip = await _load_clip(session, clip_id)
    job = await create_job(
        session,
        project_id=clip.project_id,
        kind="translate",
        params=request.model_dump(),
    )
    await session.commit()
    job.celery_task_id = dispatch_translate(job.id, clip_id, request.language, request.dub)
    await session.commit()
    return JobOut.model_validate(job)


@router.post("/{clip_id}/thumbnail", response_model=ClipOut)
async def select_thumbnail(
    clip_id: uuid.UUID,
    request: SelectThumbnailRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ClipOut:
    from app.api.projects import clip_to_out

    clip = await _load_clip(session, clip_id)
    found = False
    for thumb in clip.thumbnails:
        thumb.selected = thumb.id == request.thumbnail_id
        found = found or thumb.selected
    if not found:
        raise NotFoundError("thumbnail not found on this clip")
    await session.commit()
    return clip_to_out(clip)


@router.delete("/{clip_id}", status_code=204)
async def reject_clip(clip_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)) -> None:
    clip = await _load_clip(session, clip_id)
    clip.status = ClipStatus.REJECTED
    await session.commit()
