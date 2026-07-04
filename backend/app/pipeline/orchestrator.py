"""End-to-end pipeline orchestrator.

Runs the whole Process flow inside the `ml` Celery worker (concurrency 1 —
only one multi-GB model in memory at a time on 16 GB):

audio fetch → transcribe → VAD → diarize → analyze → await video → probe →
per clip: edit plan → captions → B-roll → render → thumbnails → metadata.

Link imports download on two tracks: a small audio-only stream first so the
ML stages start within seconds, while the full video downloads in a
background thread and is only awaited right before rendering.

Every stage output is persisted under data/work/<source_video_id>/ so a
re-run resumes from cached artifacts instead of redoing hours of work.
"""

from __future__ import annotations

import gc
import json
import threading
import uuid
from pathlib import Path

from pydantic import BaseModel

from app.config import get_settings
from app.core.db_sync import sync_session
from app.core.logging import get_logger
from app.models import (
    Clip,
    ClipStatus,
    Export,
    SourceVideo,
    Thumbnail,
    Transcript,
)
from app.pipeline.analyze.analyzer import ClipAnalyzer
from app.pipeline.analyze.llm import OllamaClient
from app.pipeline.broll.matcher import suggest_broll
from app.pipeline.captions.ass_writer import write_ass
from app.pipeline.captions.themes import DEFAULT_THEME, get_theme
from app.pipeline.diarize.diarizer import EcapaDiarizer, apply_speakers
from app.pipeline.edit.planner import build_edit_plan, source_to_edited
from app.pipeline.export.composer import RenderSpec, render_clip
from app.pipeline.ingest.importers import Importer, importer_for, read_info_sidecar
from app.pipeline.ingest.probe import probe_media
from app.pipeline.media_utils import extract_audio_wav
from app.pipeline.metadata.generator import generate_metadata
from app.pipeline.schemas import (
    AnalyzeResult,
    CaptionWord,
    DiarizationResult,
    EditPlan,
    ProbeResult,
    TranscriptData,
    VadResult,
)
from app.pipeline.transcribe.transcriber import get_transcriber
from app.pipeline.vad.silero import SileroVad
from app.services.progress import JobProgressReporter

logger = get_logger(__name__)


def _cache[T: BaseModel](path: Path, model: type[T], compute) -> T:
    """Load artifact if valid, else compute and persist."""
    if path.exists():
        try:
            return model.model_validate_json(path.read_text())
        except Exception:
            logger.warning("artifact_invalid", path=str(path))
    result = compute()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json())
    return result


class _SourceHandle:
    """The full-quality source video, possibly still downloading.

    `audio_seed` (a small audio-only download) lets transcription and
    analysis run while the video finishes in `_thread`. Rendering calls
    `wait()` to join.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.audio_seed: Path | None = None
        self._thread: threading.Thread | None = None
        self._result: Path | None = None
        self._error: Exception | None = None
        self._fraction = 0.0
        self._message = ""

    @classmethod
    def ready(cls, path: Path) -> _SourceHandle:
        return cls(path=path)

    @classmethod
    def downloading(cls, importer: Importer, url: str, dest_dir: Path) -> _SourceHandle:
        handle = cls()

        def work() -> None:
            try:
                handle._result = importer.fetch(url, dest_dir, handle._on_progress)
            except Exception as exc:  # surfaced by wait()
                handle._error = exc

        handle._thread = threading.Thread(target=work, name="video-download", daemon=True)
        handle._thread.start()
        return handle

    def _on_progress(self, fraction: float, message: str) -> None:
        self._fraction, self._message = fraction, message

    def wait(self, progress) -> Path:
        """Block until the video is on disk, forwarding download progress."""
        if self.path is not None:
            return self.path
        assert self._thread is not None
        while self._thread.is_alive():
            progress(self._fraction, self._message or "waiting for video download")
            self._thread.join(timeout=2.0)
        if self._error is not None:
            raise self._error
        progress(1.0, "video downloaded")
        self.path = self._result
        return self.path


class PipelineRunner:
    def __init__(self, job_id: uuid.UUID, source_video_id: uuid.UUID, params: dict) -> None:
        self.settings = get_settings()
        self.job_id = job_id
        self.source_video_id = source_video_id
        self.params = params
        self.reporter = JobProgressReporter(job_id)
        self.work = self.settings.work_dir / str(source_video_id)
        self.work.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------- run
    def run(self) -> None:
        # Guard against Celery redelivering an already-finished/cancelled job
        # (e.g. after a worker crash) — never re-run terminal jobs.
        from app.models import Job, JobStatus

        with sync_session() as session:
            job = session.get(Job, self.job_id)
            if job is not None and job.status not in (JobStatus.QUEUED, JobStatus.RUNNING):
                logger.warning("job_not_runnable", job_id=str(self.job_id), status=job.status)
                return

        self.reporter.start()
        # Hold a power assertion for the duration of the job: an idle Mac
        # otherwise falls asleep mid-pipeline (observed live — the job
        # suspends and resumes on wake, adding the whole nap to wall time).
        import contextlib
        import subprocess

        caffeinate = None
        with contextlib.suppress(OSError):
            caffeinate = subprocess.Popen(["/usr/bin/caffeinate", "-i"])
        try:
            source = self._start_source()  # 0-4 (audio fetch; video in background)
            wav = self._extract_audio(source)  # 4-6
            transcript = self._transcribe(wav)  # 6-30
            # VAD only matters when its consumers (edit cuts, diarization) run.
            needs_vad = any(
                self.params.get(k, True) for k in ("tighten_pauses", "remove_fillers", "diarize")
            )
            vad = self._vad(wav) if needs_vad else VadResult(regions=[])  # 30-32
            transcript = self._diarize(wav, vad, transcript)  # 32-40
            analysis = self._analyze(transcript)  # 40-54
            source_path = self._await_source(source, base=54, span=6)  # usually instant
            probe = self._probe(source_path)  # 60-61
            self._make_clips(source_path, probe, transcript, vad, analysis)  # 61-99
            self.reporter.succeed()
        except Exception as exc:
            logger.exception("pipeline_failed", job_id=str(self.job_id))
            self.reporter.fail(str(exc))
            raise
        finally:
            if caffeinate is not None:
                caffeinate.terminate()

    # ----------------------------------------------------------------- stages
    def _start_source(self) -> _SourceHandle:
        """Resolve the source; for links, start the video download in the
        background and grab a fast audio-only copy for the ML stages."""
        with sync_session() as session:
            video = session.get(SourceVideo, self.source_video_id)
            if video is None:
                raise ValueError("source video not found")
            file_path, source_url = video.file_path, video.source_url

        if file_path and Path(file_path).exists():
            return _SourceHandle.ready(Path(file_path))
        if not source_url:
            raise ValueError("source video has neither a file nor a URL")

        importer = importer_for(source_url)
        dest = self.settings.uploads_dir / str(self.source_video_id)
        # Audio strictly before the video thread: two concurrent yt-dlp
        # sessions on one video race and YouTube 403s one of them.
        audio_seed = None
        progress = self.reporter.stage_scope("audio-fetch", 0, 4)
        try:
            audio_seed = importer.fetch_audio(source_url, dest, progress)
        except Exception as exc:
            # Fall back to waiting for the full video before transcribing.
            logger.warning("audio_fetch_failed", error=str(exc)[:300])
        self._apply_source_info(dest)
        handle = _SourceHandle.downloading(importer, source_url, dest)
        handle.audio_seed = audio_seed
        return handle

    def _await_source(self, source: _SourceHandle, *, base: float, span: float) -> Path:
        already_resolved = source.path is not None
        path = source.wait(self.reporter.stage_scope("download", base, span))
        if not already_resolved:
            with sync_session() as session:
                video = session.get(SourceVideo, self.source_video_id)
                video.file_path = str(path)
        return path

    def _apply_source_info(self, dest_dir: Path) -> None:
        """Name the project and pre-fill duration from yt-dlp metadata."""
        info = read_info_sidecar(dest_dir)
        if not info:
            return
        with sync_session() as session:
            video = session.get(SourceVideo, self.source_video_id)
            if video.duration_s is None and info.get("duration"):
                video.duration_s = float(info["duration"])
            project = video.project
            title = (info.get("title") or "").strip()
            if title and project.title.startswith(("http://", "https://")):
                project.title = title[:200]

    def _probe(self, source: Path) -> ProbeResult:
        self.reporter.update("probe", 60, "reading media info")
        probe = _cache(self.work / "probe.json", ProbeResult, lambda: probe_media(source))
        with sync_session() as session:
            video = session.get(SourceVideo, self.source_video_id)
            video.duration_s = probe.duration_s
            video.width, video.height = probe.width, probe.height
            video.fps, video.size_bytes = probe.fps, probe.size_bytes
        return probe

    def _extract_audio(self, source: _SourceHandle) -> Path:
        wav = self.work / "audio-16k.wav"
        if wav.exists():
            return wav
        # Audio seed → full video already on disk → wait for the download
        # (audio-only fetch failed; behaves like the old sequential flow).
        media = source.audio_seed or source.path
        if media is None:
            media = self._await_source(source, base=0, span=4)
        self.reporter.update("audio-extract", 4, "extracting audio")
        extract_audio_wav(media, wav)
        return wav

    def _transcribe(self, wav: Path) -> TranscriptData:
        progress = self.reporter.stage_scope("transcribe", 6, 24)
        transcript = _cache(
            self.work / "transcript.json",
            TranscriptData,
            lambda: get_transcriber().transcribe(wav, progress),
        )
        with sync_session() as session:
            existing = (
                session.query(Transcript)
                .filter_by(source_video_id=self.source_video_id)
                .one_or_none()
            )
            if existing is None:
                session.add(
                    Transcript(
                        source_video_id=self.source_video_id,
                        language=transcript.language,
                        text=transcript.text[:100_000],
                        artifact_path=str(self.work / "transcript.json"),
                    )
                )
        gc.collect()
        return transcript

    def _vad(self, wav: Path) -> VadResult:
        progress = self.reporter.stage_scope("vad", 30, 2)
        result = _cache(self.work / "vad.json", VadResult, lambda: SileroVad().detect(wav))
        progress(1.0, f"{len(result.regions)} speech regions")
        return result

    def _diarize(self, wav: Path, vad: VadResult, transcript: TranscriptData) -> TranscriptData:
        if self.params.get("diarize", True) is False:
            return transcript
        progress = self.reporter.stage_scope("diarize", 32, 8)
        try:
            diarization = _cache(
                self.work / "diarization.json",
                DiarizationResult,
                lambda: EcapaDiarizer().diarize(wav, vad, progress),
            )
            transcript = apply_speakers(transcript, diarization)
            (self.work / "transcript.json").write_text(transcript.model_dump_json())
        except Exception as exc:
            # Diarization is an enhancement — never fail the whole pipeline.
            logger.warning("diarize_skipped", error=str(exc)[:300])
            progress(1.0, "diarization skipped")
        gc.collect()
        return transcript

    def _analyze(self, transcript: TranscriptData) -> AnalyzeResult:
        progress = self.reporter.stage_scope("analyze", 40, 14)
        mode = self.params.get("discovery_mode", "generous")
        target = self.params.get("target_clip_count")
        style = self.params.get("clip_style", "viral")
        cache_name = f"analysis-{mode}-{target or 'auto'}-{style}.json"
        return _cache(
            self.work / cache_name,
            AnalyzeResult,
            lambda: ClipAnalyzer().analyze(
                transcript,
                progress,
                discovery_mode=mode,
                target_clip_count=target,
                clip_style=style,
            ),
        )

    # ------------------------------------------------------------------ clips
    def _make_clips(
        self,
        source: Path,
        probe: ProbeResult,
        transcript: TranscriptData,
        vad: VadResult,
        analysis: AnalyzeResult,
    ) -> None:
        plans = analysis.clips
        if not plans:
            self.reporter.update("clips", 99, "no clips selected")
            return

        llm = OllamaClient()
        span = 38.0 / len(plans)

        def render(index: int, plan) -> None:
            base = 61.0 + index * span
            clip_id = self._create_clip_row(plan)
            try:
                self._render_one(clip_id, plan, source, probe, transcript, vad, llm, base, span)
            except Exception as exc:
                logger.exception("clip_failed", clip_id=str(clip_id))
                with sync_session() as session:
                    clip = session.get(Clip, clip_id)
                    clip.status = ClipStatus.FAILED
                    clip.artifacts = {**clip.artifacts, "error": str(exc)[:500]}

        # Renders are ffmpeg-bound (subprocesses release the GIL) — two at a
        # time roughly halves multi-clip wall time without exhausting RAM.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=2) as pool:
            for done, _ in enumerate(pool.map(lambda args: render(*args), enumerate(plans)), 1):
                self.reporter.update("clips", 61.0 + done * span, f"{done}/{len(plans)} clips done")

    def _create_clip_row(self, plan) -> uuid.UUID:
        with sync_session() as session:
            video = session.get(SourceVideo, self.source_video_id)
            clip = Clip(
                project_id=video.project_id,
                source_video_id=self.source_video_id,
                start_s=plan.start_s,
                end_s=plan.end_s,
                duration_target=plan.duration_target,
                category=plan.category,
                virality_score=plan.virality_score,
                rationale=plan.rationale,
                transcript_excerpt=plan.excerpt,
                status=ClipStatus.RENDERING,
                artifacts={
                    "score_breakdown": plan.score_breakdown,
                    "discovery_source": plan.source,
                    "hook_text": plan.hook_text,
                },
            )
            session.add(clip)
            session.flush()
            return clip.id

    def _render_one(self, clip_id, plan, source, probe, transcript, vad, llm, base, span) -> None:
        clip_work = self.work / "clips" / str(clip_id)
        clip_work.mkdir(parents=True, exist_ok=True)
        label = f"clip {str(clip_id)[:8]}"
        aspect_ratio = self.params.get("aspect_ratio", "9:16")
        background = self.params.get("background", "blur")
        background_blur = self.params.get("background_blur", 50)
        audio_cleanup = self.params.get("audio_cleanup", "standard")

        # 1. Edit plan (silence/filler cuts + zooms).
        edit_plan = _cache(
            clip_work / "edit_plan.json",
            EditPlan,
            lambda: build_edit_plan(
                clip_start=plan.start_s,
                clip_end=plan.end_s,
                vad=vad,
                transcript=transcript,
                remove_fillers=self.params.get("remove_fillers", True),
                tighten_pauses=self.params.get("tighten_pauses", True),
            ),
        )

        # 3. Captions on the edited timeline. Word data is always persisted
        # (cheap; enables adding captions later via re-render), but the ASS
        # file is only burned in when captions are enabled.
        caption_words = build_caption_words(transcript, edit_plan)
        (clip_work / "captions.json").write_text(
            json.dumps([w.model_dump() for w in caption_words])
        )
        theme = get_theme(self.params.get("caption_theme", DEFAULT_THEME))
        ass_file = None
        if self.params.get("captions", True):
            from app.pipeline.export.composer import CANVASES, DEFAULT_RATIO

            ass_file = write_ass(
                caption_words,
                theme,
                clip_work / "captions.ass",
                total_duration=edit_plan.edited_duration,
                canvas=CANVASES.get(aspect_ratio, CANVASES[DEFAULT_RATIO]),
            )

        # 4. B-roll (only if the local library has matching assets).
        self.reporter.update(f"broll:{label}", base + span * 0.35, "matching B-roll")
        broll = []
        if self.params.get("broll", True):
            try:
                broll = suggest_broll(plan.excerpt, edit_plan.edited_duration, llm)
            except Exception as exc:
                logger.warning("broll_skipped", error=str(exc)[:200])

        # 5. Render the final vertical clip.
        self.reporter.update(f"render:{label}", base + span * 0.4, "rendering")
        output = self.settings.exports_dir / str(self.source_video_id) / f"{clip_id}.mp4"
        spec = RenderSpec(
            source=source,
            output=output,
            edit_plan=edit_plan,
            ass_file=ass_file,
            zooms=edit_plan.zooms if self.params.get("zooms", True) else [],
            broll=broll,
            enhance_audio=self.params.get("enhance_audio", True),
            aspect_ratio=aspect_ratio,
            source_size=(probe.width, probe.height) if probe.width and probe.height else None,
            background=background,
            background_blur=background_blur,
            audio_cleanup=audio_cleanup,
            hardware_encode=self.params.get("hardware_encode", True),
        )
        render_clip(spec, clip_work)

        # 6. Thumbnails (skipped in fast mode).
        thumbs = []
        if self.params.get("thumbnails", True):
            self.reporter.update(f"thumbs:{label}", base + span * 0.8, "thumbnails")
            thumbs = self._thumbnails(clip_id, source, plan, clip_work)

        # 7. Metadata (skipped in fast mode — it's an LLM call per clip).
        from app.pipeline.schemas import PlatformMetadata

        meta = PlatformMetadata()
        if self.params.get("metadata", True):
            self.reporter.update(f"metadata:{label}", base + span * 0.9, "metadata")
            try:
                meta = generate_metadata(plan.excerpt, plan.rationale, plan.category.value, llm)
            except Exception as exc:
                logger.warning("metadata_failed", error=str(exc)[:200])

        with sync_session() as session:
            clip = session.get(Clip, clip_id)
            clip.status = ClipStatus.READY
            clip.artifacts = {
                "work_dir": str(clip_work),
                "captions_theme": theme.name,
                "captions_burned": ass_file is not None,
                "zooms_rendered": bool(self.params.get("zooms", True)),
                "aspect_ratio": aspect_ratio,
                "background": background,
                "background_blur": background_blur,
                "audio_cleanup": audio_cleanup,
                "discovery_mode": self.params.get("discovery_mode", "generous"),
                "clip_style": self.params.get("clip_style", "viral"),
                "score_breakdown": plan.score_breakdown,
                "discovery_source": plan.source,
                "hook_text": plan.hook_text,
                "broll_count": len(broll),
            }
            session.add(
                Export(
                    clip_id=clip_id,
                    preset="vertical-1080x1920",
                    file_path=str(output),
                    size_bytes=output.stat().st_size,
                    platform_metadata=meta.model_dump(),
                )
            )
            for style, path, _at_s in thumbs:
                session.add(Thumbnail(clip_id=clip_id, style=style, file_path=str(path)))

    def _thumbnails(
        self, clip_id: uuid.UUID, source: Path, plan, clip_work: Path
    ) -> list[tuple[str, Path, float]]:
        from app.pipeline.thumbnails.generator import STYLES, pick_frames, render_thumbnail

        frames = pick_frames(source, plan.start_s, plan.end_s, count=len(STYLES))
        while len(frames) < len(STYLES):
            frames.append(frames[0])
        text = plan.hook_text or (plan.excerpt.split(".")[0][:40] if plan.excerpt else "")
        results: list[tuple[str, Path, float]] = []
        for style, at_s in zip(STYLES, frames, strict=True):
            dest = clip_work / f"thumb-{style}.jpg"
            try:
                render_thumbnail(source, at_s, text, style, dest)
                results.append((style, dest, at_s))
            except Exception as exc:
                logger.warning("thumbnail_failed", style=style, error=str(exc)[:200])
        return results


def build_caption_words(transcript: TranscriptData, plan: EditPlan) -> list[CaptionWord]:
    """Transcript words inside kept segments, mapped to the edited timeline."""
    if not plan.keep:
        return []
    start, end = plan.keep[0].s, plan.keep[-1].e
    out: list[CaptionWord] = []
    for seg in transcript.segments:
        if seg.e < start or seg.s > end:
            continue
        for word in seg.words:
            s = source_to_edited(plan, word.s)
            e = source_to_edited(plan, word.e)
            if s is None and e is None:
                continue
            if s is None:
                s = e
            if e is None:
                e = s
            if e - s < 0.02:
                e = s + 0.05
            out.append(CaptionWord(w=word.w, s=round(s, 3), e=round(e, 3), speaker=seg.speaker))
    return out
