"""Translated captions (and optional offline dub) for a rendered clip."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from app.config import get_settings
from app.core.db_sync import sync_session
from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.models import CaptionSource, CaptionTrack, Clip, Export, SourceVideo
from app.pipeline.captions.ass_writer import write_ass
from app.pipeline.captions.themes import DEFAULT_THEME, get_theme
from app.pipeline.export.composer import RenderSpec, render_clip
from app.pipeline.schemas import CaptionWord, EditPlan
from app.pipeline.translate.nllb import NllbTranslator
from app.services.progress import JobProgressReporter

logger = get_logger(__name__)


def run_translation(job_id: uuid.UUID, clip_id: uuid.UUID, language: str, dub: bool) -> None:
    reporter = JobProgressReporter(job_id)
    reporter.start()
    try:
        _translate(clip_id, language, dub, reporter)
        reporter.succeed()
    except Exception as exc:
        logger.exception("translate_failed", clip_id=str(clip_id))
        reporter.fail(str(exc))
        raise


def _translate(clip_id: uuid.UUID, language: str, dub: bool, reporter: JobProgressReporter) -> None:
    settings = get_settings()
    with sync_session() as session:
        clip = session.get(Clip, clip_id)
        if clip is None:
            raise NotFoundError("clip not found")
        video = session.get(SourceVideo, clip.source_video_id)
        source = Path(video.file_path)
        source_size = (video.width, video.height) if video.width and video.height else None
        work_dir = Path(clip.artifacts.get("work_dir", ""))
        theme_name = clip.artifacts.get("captions_theme", DEFAULT_THEME)

    if not work_dir.exists():
        raise NotFoundError("clip artifacts missing — reprocess the video")

    words = [
        CaptionWord.model_validate(w) for w in json.loads((work_dir / "captions.json").read_text())
    ]
    edit_plan = EditPlan.model_validate_json((work_dir / "edit_plan.json").read_text())
    theme = get_theme(theme_name)

    translator = NllbTranslator()
    progress = reporter.stage_scope("translate", 5, 55)
    translated = translator.translate_captions(words, "en", language, theme, progress)
    translator.unload()

    from app.pipeline.export.composer import CANVASES, DEFAULT_RATIO

    ass_file = work_dir / f"captions-{language}.ass"
    write_ass(
        translated,
        theme,
        ass_file,
        total_duration=edit_plan.edited_duration,
        canvas=CANVASES.get(clip.artifacts.get("aspect_ratio", "9:16"), CANVASES[DEFAULT_RATIO]),
    )
    (work_dir / f"captions-{language}.json").write_text(
        json.dumps([w.model_dump() for w in translated])
    )

    reporter.update("render", 65, f"rendering {language} version")
    output = settings.exports_dir / str(clip.source_video_id) / f"{clip_id}-{language}.mp4"
    spec = RenderSpec(
        source=source,
        output=output,
        edit_plan=edit_plan,
        ass_file=ass_file,
        zooms=edit_plan.zooms,
        aspect_ratio=clip.artifacts.get("aspect_ratio", "9:16"),
        background=clip.artifacts.get("background", "blur"),
        source_size=source_size,
    )
    render_clip(spec, work_dir)

    if dub:
        reporter.update("dub", 85, "synthesizing dub")
        from app.pipeline.translate.dub import mix_dub_into_clip, synthesize_dub_track

        dub_wav = synthesize_dub_track(
            translated,
            settings.models.tts.voice,
            edit_plan.edited_duration,
            work_dir,
        )
        dubbed = output.with_name(f"{clip_id}-{language}-dub.mp4")
        mix_dub_into_clip(output, dub_wav, dubbed)
        output = dubbed

    with sync_session() as session:
        session.add(
            CaptionTrack(
                clip_id=clip_id,
                language=language,
                source=CaptionSource.TRANSLATED,
                theme=theme.name,
                artifact_path=str(ass_file),
            )
        )
        session.add(
            Export(
                clip_id=clip_id,
                preset=f"vertical-1080x1920-{language}" + ("-dub" if dub else ""),
                file_path=str(output),
                size_bytes=output.stat().st_size,
            )
        )
