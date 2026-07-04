"""Re-render a clip from cached artifacts with new options (no ML work).

Used by the clip editor: caption theme changes, toggling edits, manual trims
from the timeline editor. Cached crop path / edit plan / caption words are
reused; only the ffmpeg render is redone.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from app.config import get_settings
from app.core.db_sync import sync_session
from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.models import Clip, ClipStatus, Export, SourceVideo
from app.pipeline.captions.ass_writer import write_ass
from app.pipeline.captions.themes import DEFAULT_THEME, get_theme
from app.pipeline.export.composer import RenderSpec, render_clip
from app.pipeline.schemas import CaptionWord, EditPlan, SpeechRegion
from app.services.progress import JobProgressReporter

logger = get_logger(__name__)


def run_rerender(job_id: uuid.UUID, clip_id: uuid.UUID, params: dict) -> None:
    reporter = JobProgressReporter(job_id)
    reporter.start()
    try:
        _rerender(clip_id, params, reporter)
        reporter.succeed()
    except Exception as exc:
        logger.exception("rerender_failed", clip_id=str(clip_id))
        reporter.fail(str(exc))
        raise


def _rerender(clip_id: uuid.UUID, params: dict, reporter: JobProgressReporter) -> None:
    settings = get_settings()
    with sync_session() as session:
        clip = session.get(Clip, clip_id)
        if clip is None:
            raise NotFoundError("clip not found")
        video = session.get(SourceVideo, clip.source_video_id)
        source = Path(video.file_path)
        source_size = (video.width, video.height) if video.width and video.height else None
        work_dir = Path(clip.artifacts.get("work_dir", ""))
        stored_ratio = clip.artifacts.get("aspect_ratio", "9:16")
        stored_background = clip.artifacts.get("background", "blur")
        stored_background_blur = clip.artifacts.get("background_blur", 50)
        stored_audio_cleanup = clip.artifacts.get("audio_cleanup", "standard")
        clip.status = ClipStatus.RENDERING

    if not work_dir.exists():
        raise NotFoundError("clip artifacts missing — reprocess the video")

    edit_plan = EditPlan.model_validate_json((work_dir / "edit_plan.json").read_text())
    words = [
        CaptionWord.model_validate(w) for w in json.loads((work_dir / "captions.json").read_text())
    ]

    # Manual trim from the timeline editor: keep-segments in source time.
    if manual_keep := params.get("keep_segments"):
        edit_plan = EditPlan(
            keep=[SpeechRegion(s=k["s"], e=k["e"]) for k in manual_keep],
            zooms=edit_plan.zooms,
        )
        from app.pipeline.orchestrator import build_caption_words
        from app.pipeline.schemas import TranscriptData

        source_work = settings.work_dir / str(clip.source_video_id)
        transcript = TranscriptData.model_validate_json(
            (source_work / "transcript.json").read_text()
        )
        words = build_caption_words(transcript, edit_plan)
        # Persist so later re-renders (theme/ratio changes) keep the trim.
        (work_dir / "edit_plan.json").write_text(edit_plan.model_dump_json())
        (work_dir / "captions.json").write_text(json.dumps([w.model_dump() for w in words]))

    aspect_ratio = params.get("aspect_ratio") or stored_ratio
    background = params.get("background") or stored_background
    background_blur = params.get("background_blur")
    if background_blur is None:
        background_blur = stored_background_blur
    audio_cleanup = params.get("audio_cleanup") or stored_audio_cleanup
    if params.get("enhance_audio") is False:
        audio_cleanup = "off"

    # Unless explicitly toggled, keep the clip's original captions/zooms —
    # fast-mode clips have neither, and bulk re-renders must not add them.
    # Older clips lack the artifact flag; burned captions imply an ASS file.
    want_captions = params.get("captions")
    if want_captions is None:
        want_captions = clip.artifacts.get("captions_burned")
    if want_captions is None:
        want_captions = (work_dir / "captions.ass").exists()
    want_zooms = params.get("zooms")
    if want_zooms is None:
        want_zooms = clip.artifacts.get("zooms_rendered", True)

    reporter.update("render", 20, "rendering clip")
    theme_name = params.get("caption_theme", clip.artifacts.get("captions_theme", DEFAULT_THEME))
    theme = get_theme(theme_name)
    ass_file = None
    if want_captions:
        from app.pipeline.export.composer import CANVASES, DEFAULT_RATIO

        ass_file = write_ass(
            words,
            theme,
            work_dir / "captions.ass",
            total_duration=edit_plan.edited_duration,
            canvas=CANVASES.get(aspect_ratio, CANVASES[DEFAULT_RATIO]),
        )

    output = settings.exports_dir / str(clip.source_video_id) / f"{clip_id}.mp4"
    spec = RenderSpec(
        source=source,
        output=output,
        edit_plan=edit_plan,
        ass_file=ass_file,
        zooms=edit_plan.zooms if want_zooms else [],
        enhance_audio=params.get("enhance_audio", True),
        aspect_ratio=aspect_ratio,
        background=background,
        background_blur=background_blur,
        audio_cleanup=audio_cleanup,
        hardware_encode=params.get("hardware_encode", True),
        source_size=source_size,
    )
    render_clip(spec, work_dir)

    with sync_session() as session:
        clip = session.get(Clip, clip_id)
        clip.status = ClipStatus.READY
        clip.artifacts = {
            **clip.artifacts,
            "captions_theme": theme.name,
            "captions_burned": bool(want_captions),
            "zooms_rendered": bool(want_zooms),
            "aspect_ratio": aspect_ratio,
            "background": background,
            "background_blur": background_blur,
            "audio_cleanup": audio_cleanup,
        }
        if manual_keep:
            # Trimmed/extended: keep the clip's stored bounds in sync.
            clip.start_s = min(k["s"] for k in manual_keep)
            clip.end_s = max(k["e"] for k in manual_keep)
        export = (
            session.query(Export).filter_by(clip_id=clip_id, preset="vertical-1080x1920").first()
        )
        if export:
            export.size_bytes = output.stat().st_size
    reporter.update("render", 100, "done")
