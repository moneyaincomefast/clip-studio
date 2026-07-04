"""Typed artifacts exchanged between pipeline stages."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.enums import ClipCategory

# ---------------------------------------------------------------------- probe


class ProbeResult(BaseModel):
    duration_s: float
    width: int
    height: int
    fps: float
    size_bytes: int
    has_audio: bool
    video_codec: str | None = None


# ----------------------------------------------------------------- transcribe


class Word(BaseModel):
    w: str
    s: float  # start seconds
    e: float  # end seconds


class Segment(BaseModel):
    id: int
    s: float
    e: float
    text: str
    words: list[Word] = Field(default_factory=list)
    speaker: str | None = None


class TranscriptData(BaseModel):
    language: str
    text: str
    segments: list[Segment]

    def words_between(self, start: float, end: float) -> list[Word]:
        return [
            w
            for seg in self.segments
            if seg.e >= start and seg.s <= end
            for w in seg.words
            if w.s >= start and w.e <= end
        ]

    def text_between(self, start: float, end: float) -> str:
        parts = [seg.text.strip() for seg in self.segments if seg.s < end and seg.e > start]
        return " ".join(parts)


# ------------------------------------------------------------------------ vad


class SpeechRegion(BaseModel):
    s: float
    e: float


class VadResult(BaseModel):
    regions: list[SpeechRegion]

    def silences(self, total: float, min_gap: float = 0.0) -> list[SpeechRegion]:
        out: list[SpeechRegion] = []
        cursor = 0.0
        for r in self.regions:
            if r.s - cursor >= min_gap:
                out.append(SpeechRegion(s=cursor, e=r.s))
            cursor = max(cursor, r.e)
        if total - cursor >= min_gap:
            out.append(SpeechRegion(s=cursor, e=total))
        return out


# -------------------------------------------------------------------- diarize


class SpeakerTurn(BaseModel):
    s: float
    e: float
    speaker: str


class DiarizationResult(BaseModel):
    turns: list[SpeakerTurn]
    num_speakers: int


# -------------------------------------------------------------------- analyze


class ClipPlan(BaseModel):
    start_s: float
    end_s: float
    duration_target: int  # 15/30/45/60/90
    category: ClipCategory
    virality_score: float  # 0-100
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    rationale: str
    hook_text: str = ""
    excerpt: str = ""
    source: str = "llm"

    @property
    def duration(self) -> float:
        return self.end_s - self.start_s


class AnalyzeResult(BaseModel):
    clips: list[ClipPlan]


# -------------------------------------------------------------------- reframe


class CropKeyframe(BaseModel):
    t: float  # seconds relative to clip start
    cx: float  # crop-center x in source pixels


class CropPath(BaseModel):
    keyframes: list[CropKeyframe]
    crop_w: int  # crop width in source pixels (9:16 of source height)
    crop_h: int


# ----------------------------------------------------------------------- edit


class Cut(BaseModel):
    s: float
    e: float
    reason: str  # "silence" | "filler"


class ZoomEvent(BaseModel):
    t: float  # seconds (in edited timeline)
    dur: float
    factor: float  # e.g. 1.08


class EditPlan(BaseModel):
    """Edit decisions relative to the clip's source time range."""

    keep: list[SpeechRegion]  # segments of source time to keep, ordered
    cuts: list[Cut] = Field(default_factory=list)
    zooms: list[ZoomEvent] = Field(default_factory=list)

    @property
    def edited_duration(self) -> float:
        return sum(k.e - k.s for k in self.keep)


# -------------------------------------------------------------------- captions


class CaptionWord(BaseModel):
    w: str
    s: float  # seconds in edited clip timeline
    e: float
    speaker: str | None = None


class CaptionTrackData(BaseModel):
    language: str
    words: list[CaptionWord]


# ------------------------------------------------------------------- metadata


class PlatformMetadata(BaseModel):
    youtube_title: str = ""
    tiktok_title: str = ""
    instagram_caption: str = ""
    linkedin_caption: str = ""
    x_post: str = ""
    seo_description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    thumbnail_text: str = ""
    suggested_upload_times: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------- broll


class BrollInsert(BaseModel):
    t: float  # seconds in edited timeline
    dur: float
    asset_path: str
    concept: str
