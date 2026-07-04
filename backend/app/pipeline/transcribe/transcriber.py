"""Transcription adapters. Default: mlx-whisper (Metal-accelerated).

Adapters implement `Transcriber`; the active one comes from models.yaml.
"""

from __future__ import annotations

import gc
from pathlib import Path
from typing import Protocol

from app.config import get_settings
from app.core.logging import get_logger
from app.pipeline.ingest.importers import ProgressFn
from app.pipeline.schemas import Segment, TranscriptData, Word

logger = get_logger(__name__)


class Transcriber(Protocol):
    def transcribe(self, wav_path: Path, progress: ProgressFn) -> TranscriptData: ...


class MlxWhisperTranscriber:
    """Whisper via Apple MLX with word-level timestamps."""

    def __init__(self, model: str | None = None) -> None:
        settings = get_settings()
        configured = model or settings.models.transcriber.model
        # Prefer the local snapshot downloaded by setup.sh; fall back to HF repo id.
        local = settings.models_dir / configured.split("/")[-1]
        self.model_path = str(local) if local.exists() else configured

    def transcribe(self, wav_path: Path, progress: ProgressFn) -> TranscriptData:
        import mlx_whisper

        progress(0.02, "loading Whisper model")
        result = mlx_whisper.transcribe(
            str(wav_path),
            path_or_hf_repo=self.model_path,
            word_timestamps=True,
            verbose=None,
        )
        progress(0.9, "assembling transcript")

        segments: list[Segment] = []
        for i, seg in enumerate(result.get("segments", [])):
            words = [
                Word(w=w["word"].strip(), s=float(w["start"]), e=float(w["end"]))
                for w in seg.get("words", [])
                if w.get("word", "").strip()
            ]
            text = seg.get("text", "").strip()
            if not text:
                continue
            segments.append(
                Segment(id=i, s=float(seg["start"]), e=float(seg["end"]), text=text, words=words)
            )

        data = TranscriptData(
            language=result.get("language") or "en",
            text=" ".join(s.text for s in segments),
            segments=segments,
        )
        # Release Metal buffers before the next model loads (16 GB budget).
        gc.collect()
        progress(1.0, "transcription complete")
        return data


def get_transcriber() -> Transcriber:
    provider = get_settings().models.transcriber.provider
    if provider == "mlx-whisper":
        return MlxWhisperTranscriber()
    raise ValueError(f"unknown transcriber provider '{provider}'")
