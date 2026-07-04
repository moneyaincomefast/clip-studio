"""API request/response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.models.enums import ClipCategory, ClipStatus, ImportOrigin, JobStatus


class OrmModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------- requests


AspectRatio = Literal["9:16", "1:1", "16:9"]
Background = Literal["blur", "black"]
DiscoveryMode = Literal["generous", "balanced", "strict"]
ClipStyle = Literal[
    "viral",
    "educational",
    "podcast",
    "sales",
    "motivational",
    "funny",
    "controversial",
    "highlights",
]
# "voice" isolates dialogue: RNN speech denoiser strips non-speech audio.
AudioCleanup = Literal["off", "light", "standard", "strong", "voice"]


class LinkImportRequest(BaseModel):
    url: HttpUrl
    # Video title from the paste preview — names the project immediately.
    # The pipeline still fixes the title server-side if this is absent.
    title: str | None = None
    autostart: bool = True
    aspect_ratio: AspectRatio = "9:16"
    background: Background = "blur"
    background_blur: int = Field(default=50, ge=0, le=100)
    audio_cleanup: AudioCleanup = "standard"
    discovery_mode: DiscoveryMode = "generous"
    target_clip_count: int | None = Field(default=None, ge=1, le=100)
    clip_style: ClipStyle = "viral"
    # Fast mode: AI clip selection + framing only — no captions, thumbnails,
    # metadata, diarization, or edit effects. Much faster end to end.
    # Default ON: uploads should produce clips fast; opt into the full
    # professional pipeline per import when packaging matters.
    fast: bool = True


class ProcessRequest(BaseModel):
    caption_theme: str = "bold-pop"
    # Output canvas; the whole frame is fitted into it over the background.
    aspect_ratio: AspectRatio = "9:16"
    background: Background = "blur"
    background_blur: int = Field(default=50, ge=0, le=100)
    audio_cleanup: AudioCleanup = "standard"
    discovery_mode: DiscoveryMode = "generous"
    target_clip_count: int | None = Field(default=None, ge=1, le=100)
    clip_style: ClipStyle = "viral"
    captions: bool = True
    thumbnails: bool = True
    metadata: bool = True
    remove_fillers: bool = True
    tighten_pauses: bool = True
    zooms: bool = True
    enhance_audio: bool = True
    diarize: bool = True
    broll: bool = True
    # Hardware H.264 encoder (VideoToolbox) — ~10x faster than libx264 on
    # Apple Silicon at social-media quality.
    hardware_encode: bool = True

    @classmethod
    def fast_preset(
        cls,
        aspect_ratio: AspectRatio = "9:16",
        background: Background = "blur",
        background_blur: int = 50,
        audio_cleanup: AudioCleanup = "standard",
        discovery_mode: DiscoveryMode = "generous",
        target_clip_count: int | None = None,
        clip_style: ClipStyle = "viral",
    ) -> ProcessRequest:
        """Clips + background only: paste a link, get moments, nothing else."""
        return cls(
            aspect_ratio=aspect_ratio,
            background=background,
            background_blur=background_blur,
            audio_cleanup=audio_cleanup,
            discovery_mode=discovery_mode,
            target_clip_count=target_clip_count,
            clip_style=clip_style,
            captions=False,
            thumbnails=False,
            metadata=False,
            remove_fillers=False,
            tighten_pauses=False,
            zooms=False,
            diarize=False,
            broll=False,
            hardware_encode=True,
        )


class RerenderRequest(BaseModel):
    caption_theme: str | None = None
    aspect_ratio: AspectRatio | None = None  # None keeps the clip's current value
    background: Background | None = None
    background_blur: int | None = Field(default=None, ge=0, le=100)
    audio_cleanup: AudioCleanup | None = None
    # None keeps whatever the clip was originally rendered with (fast-mode
    # clips have no captions/zooms; bulk re-renders must not add them).
    captions: bool | None = None
    zooms: bool | None = None
    enhance_audio: bool = True
    keep_segments: list[dict] | None = None  # [{"s": ..., "e": ...}] source time


class TranslateRequest(BaseModel):
    language: str = Field(min_length=2, max_length=5)
    dub: bool = False


class SelectThumbnailRequest(BaseModel):
    thumbnail_id: uuid.UUID


# ------------------------------------------------------------------ responses


class JobOut(OrmModel):
    id: uuid.UUID
    project_id: uuid.UUID
    kind: str
    status: JobStatus
    stage: str | None
    progress: float
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class SourceVideoOut(OrmModel):
    id: uuid.UUID
    origin: ImportOrigin
    source_url: str | None
    original_filename: str | None
    duration_s: float | None
    width: int | None
    height: int | None
    fps: float | None
    size_bytes: int | None
    # Streamable URL of the source file (range requests supported) — used by
    # the instant aspect-ratio preview. Empty until the download finishes.
    media_url: str = ""


class ThumbnailOut(OrmModel):
    id: uuid.UUID
    style: str
    selected: bool
    url: str = ""


class ExportOut(OrmModel):
    id: uuid.UUID
    preset: str
    width: int
    height: int
    size_bytes: int | None
    platform_metadata: dict
    url: str = ""


class CaptionTrackOut(OrmModel):
    id: uuid.UUID
    language: str
    theme: str


class ClipOut(OrmModel):
    id: uuid.UUID
    project_id: uuid.UUID
    source_video_id: uuid.UUID
    start_s: float
    end_s: float
    duration_target: int | None
    category: ClipCategory | None
    virality_score: float | None
    rationale: str | None
    transcript_excerpt: str | None
    status: ClipStatus
    artifacts: dict
    thumbnails: list[ThumbnailOut] = []
    exports: list[ExportOut] = []
    caption_tracks: list[CaptionTrackOut] = []


class ProjectOut(OrmModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    source_videos: list[SourceVideoOut] = []


class ProjectDetailOut(ProjectOut):
    clips: list[ClipOut] = []
    jobs: list[JobOut] = []


class ImportResponse(BaseModel):
    project: ProjectOut
    job: JobOut | None = None


class LinkPreview(BaseModel):
    """Instant metadata shown as soon as a link is pasted."""

    title: str | None = None
    author: str | None = None
    thumbnail_url: str | None = None
    duration_s: float | None = None
    provider: Literal["oembed", "yt-dlp"]


class ThemeOut(BaseModel):
    name: str
    font: str
    text_color: str
    highlight_color: str
    uppercase: bool
