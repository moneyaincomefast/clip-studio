"""Shared ffmpeg helpers used across stages."""

from __future__ import annotations

import subprocess
from pathlib import Path

from app.core.errors import AppError


class FfmpegError(AppError):
    code = "ffmpeg_failed"


def run_ffmpeg(args: list[str], *, timeout: int = 3600 * 4) -> None:
    """Run ffmpeg with sane defaults; raises FfmpegError with stderr tail."""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        tail = proc.stderr.strip().splitlines()[-15:]
        raise FfmpegError("ffmpeg failed", detail={"stderr": "\n".join(tail), "cmd": cmd[:20]})


def extract_audio_wav(
    source: Path,
    dest: Path,
    *,
    sample_rate: int = 16000,
    start: float | None = None,
    end: float | None = None,
) -> Path:
    """Mono 16 kHz WAV — the format Whisper / VAD / diarization all want."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    args: list[str] = []
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if end is not None:
        args += ["-to", f"{end:.3f}"]
    args += [
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-c:a",
        "pcm_s16le",
        str(dest),
    ]
    run_ffmpeg(args)
    return dest


def extract_frame(source: Path, dest: Path, at_s: float, *, scale_h: int | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    filters = f"scale=-2:{scale_h}" if scale_h else "null"
    run_ffmpeg(
        ["-ss", f"{at_s:.3f}", "-i", str(source), "-frames:v", "1", "-vf", filters, str(dest)]
    )
    return dest


def ffmpeg_escape_path(path: Path | str) -> str:
    """Escape a path for use inside an ffmpeg filter argument (subtitles=...)."""
    text = str(path)
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
