"""Media probing via ffprobe."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from app.core.errors import ValidationFailedError
from app.pipeline.schemas import ProbeResult


def probe_media(path: Path) -> ProbeResult:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=120)
    except subprocess.CalledProcessError as exc:
        raise ValidationFailedError(
            f"ffprobe could not read the file: {exc.stderr.strip()[:300]}"
        ) from exc

    data = json.loads(out.stdout)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if video is None:
        raise ValidationFailedError("No video stream found in file")

    fmt = data.get("format", {})
    num, _, den = (video.get("avg_frame_rate") or "0/1").partition("/")
    fps = (float(num) / float(den)) if float(den or 1) else 0.0

    return ProbeResult(
        duration_s=float(fmt.get("duration") or video.get("duration") or 0.0),
        width=int(video["width"]),
        height=int(video["height"]),
        fps=round(fps, 3),
        size_bytes=int(fmt.get("size") or path.stat().st_size),
        has_audio=audio is not None,
        video_codec=video.get("codec_name"),
    )
