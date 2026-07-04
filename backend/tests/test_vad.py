from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.config import get_settings
from app.pipeline.schemas import SpeechRegion, VadResult

MODEL = get_settings().models_dir / "silero_vad.onnx"


def test_silences_from_regions() -> None:
    vad = VadResult(regions=[SpeechRegion(s=1.0, e=3.0), SpeechRegion(s=5.0, e=8.0)])
    silences = vad.silences(total=10.0, min_gap=0.5)
    assert [(s.s, s.e) for s in silences] == [(0.0, 1.0), (3.0, 5.0), (8.0, 10.0)]


@pytest.mark.skipif(not MODEL.exists(), reason="silero model not downloaded")
def test_detect_speech_in_synthesized_audio(tmp_path: Path) -> None:
    """Regression test for the Silero v5 context-window requirement: without
    the 64-sample context the model returns ~0 for real speech."""
    aiff = tmp_path / "speech.aiff"
    wav = tmp_path / "speech.wav"
    subprocess.run(
        ["say", "-o", str(aiff), "Hello there. [[slnc 1500]] This is a test of voice detection."],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(aiff),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(wav),
        ],
        check=True,
    )

    from app.pipeline.vad.silero import SileroVad

    result = SileroVad().detect(wav)
    assert len(result.regions) >= 2, "expected speech on both sides of the pause"
    total_speech = sum(r.e - r.s for r in result.regions)
    assert total_speech > 1.5
