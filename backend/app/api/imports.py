"""Video import: local upload and link (yt-dlp) import."""

from __future__ import annotations

from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.errors import ValidationFailedError
from app.models import ImportOrigin, Project, SourceVideo
from app.pipeline.ingest.importers import YtDlpImporter
from app.schemas.api import (
    ImportResponse,
    JobOut,
    LinkImportRequest,
    LinkPreview,
    ProcessRequest,
    ProjectOut,
    SourceVideoOut,
)
from app.services.jobs import create_job, dispatch_process
from app.storage.local import get_storage

router = APIRouter(prefix="/imports", tags=["imports"])

ALLOWED_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mts", ".ts"}

YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}


async def _oembed_preview(url: str) -> LinkPreview | None:
    """YouTube oEmbed: title/author/thumbnail in ~300 ms, no API key."""
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            response = await client.get(
                "https://www.youtube.com/oembed", params={"url": url, "format": "json"}
            )
        if response.status_code != 200:
            return None
        data = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    return LinkPreview(
        title=data.get("title"),
        author=data.get("author_name"),
        thumbnail_url=data.get("thumbnail_url"),
        provider="oembed",
    )


@router.get("/link/preview", response_model=LinkPreview)
async def preview_link(url: str) -> LinkPreview:
    """Instant metadata for a pasted link (shown before Make clips)."""
    if not url.startswith(("http://", "https://")):
        raise ValidationFailedError("not a valid http(s) URL")

    host = (urlparse(url).hostname or "").lower()
    if host in YOUTUBE_HOSTS:
        preview = await _oembed_preview(url)
        if preview is not None:
            return preview

    # Non-YouTube links (or oEmbed hiccups): yt-dlp metadata, a few seconds.
    info = await run_in_threadpool(YtDlpImporter.probe_info, url)
    duration = info.get("duration")
    return LinkPreview(
        title=info.get("title"),
        author=info.get("uploader") or info.get("channel"),
        thumbnail_url=info.get("thumbnail"),
        duration_s=float(duration) if duration else None,
        provider="yt-dlp",
    )


def _project_out(project: Project, video: SourceVideo) -> ProjectOut:
    """Build the response without touching lazy relationships (async session)."""
    return ProjectOut(
        id=project.id,
        title=project.title,
        created_at=project.created_at,
        source_videos=[SourceVideoOut.model_validate(video)],
    )


async def _start_processing(
    session: AsyncSession,
    project: Project,
    video: SourceVideo,
    options: ProcessRequest,
) -> JobOut:
    params = options.model_dump()
    job = await create_job(session, project_id=project.id, kind="process", params=params)
    await session.commit()
    job.celery_task_id = dispatch_process(job.id, video.id, params)
    await session.commit()
    return JobOut.model_validate(job)


@router.post("/upload", response_model=ImportResponse)
async def upload_video(
    file: UploadFile,
    autostart: bool = True,
    aspect_ratio: str = "9:16",
    background: str = "blur",
    background_blur: int = 50,
    audio_cleanup: str = "standard",
    discovery_mode: str = "generous",
    target_clip_count: int | None = None,
    clip_style: str = "viral",
    fast: bool = True,
    session: AsyncSession = Depends(get_db_session),
) -> ImportResponse:
    filename = file.filename or "upload.mp4"
    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if suffix not in ALLOWED_SUFFIXES:
        raise ValidationFailedError(
            f"unsupported file type '{suffix}' — use one of {sorted(ALLOWED_SUFFIXES)}"
        )

    project = Project(title=filename.rsplit(".", 1)[0][:200])
    session.add(project)
    await session.flush()

    video = SourceVideo(
        project_id=project.id,
        origin=ImportOrigin.UPLOAD,
        original_filename=filename,
    )
    session.add(video)
    await session.flush()

    storage = get_storage()
    key = f"uploads/{video.id}/{filename}"

    async def chunks():
        while chunk := await file.read(4 * 1024 * 1024):
            yield chunk

    size = await storage.write_stream(key, chunks())
    if size == 0:
        raise ValidationFailedError("uploaded file is empty")
    video.file_path = str(storage.path_for(key))
    video.size_bytes = size
    await session.commit()

    ratio = aspect_ratio if aspect_ratio in ("9:16", "1:1", "16:9") else "9:16"
    bg = background if background in ("blur", "black") else "blur"
    blur = min(100, max(0, background_blur))
    allowed_audio = ("off", "light", "standard", "strong", "voice")
    audio = audio_cleanup if audio_cleanup in allowed_audio else "standard"
    mode = discovery_mode if discovery_mode in ("generous", "balanced", "strict") else "generous"
    allowed_styles = (
        "viral",
        "educational",
        "podcast",
        "sales",
        "motivational",
        "funny",
        "controversial",
        "highlights",
    )
    style = clip_style if clip_style in allowed_styles else "viral"
    target = target_clip_count if target_clip_count and 1 <= target_clip_count <= 100 else None
    options = (
        ProcessRequest.fast_preset(ratio, bg, blur, audio, mode, target, style)
        if fast
        else ProcessRequest(
            aspect_ratio=ratio,
            background=bg,
            background_blur=blur,
            audio_cleanup=audio,
            discovery_mode=mode,
            target_clip_count=target,
            clip_style=style,
        )
    )
    job = await _start_processing(session, project, video, options) if autostart else None
    return ImportResponse(project=_project_out(project, video), job=job)


@router.post("/link", response_model=ImportResponse)
async def import_link(
    request: LinkImportRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ImportResponse:
    url = str(request.url)
    title = (request.title or "").strip() or url
    project = Project(title=title[:200])
    session.add(project)
    await session.flush()

    video = SourceVideo(project_id=project.id, origin=ImportOrigin.YOUTUBE, source_url=url)
    session.add(video)
    await session.commit()

    # The pipeline's first stage downloads the video (with progress) so the
    # request returns instantly even for 3-hour sources.
    options = (
        ProcessRequest.fast_preset(
            request.aspect_ratio,
            request.background,
            request.background_blur,
            request.audio_cleanup,
            request.discovery_mode,
            request.target_clip_count,
            request.clip_style,
        )
        if request.fast
        else ProcessRequest(
            aspect_ratio=request.aspect_ratio,
            background=request.background,
            background_blur=request.background_blur,
            audio_cleanup=request.audio_cleanup,
            discovery_mode=request.discovery_mode,
            target_clip_count=request.target_clip_count,
            clip_style=request.clip_style,
        )
    )
    job = await _start_processing(session, project, video, options) if request.autostart else None
    return ImportResponse(project=_project_out(project, video), job=job)
