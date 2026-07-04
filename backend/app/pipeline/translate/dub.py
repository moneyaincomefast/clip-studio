"""Optional offline dubbing with Piper TTS.

Disabled unless the `tts` extra is installed (`uv sync --extra tts`). Speech
is synthesized per caption page, tempo-fit into the original timing, and mixed
under the ducked original track.
"""

from __future__ import annotations

from pathlib import Path

from app.core.errors import DependencyUnavailableError
from app.core.logging import get_logger
from app.pipeline.media_utils import run_ffmpeg
from app.pipeline.schemas import CaptionWord

logger = get_logger(__name__)


def piper_available() -> bool:
    try:
        import piper  # noqa: F401

        return True
    except ImportError:
        return False


def synthesize_dub_track(
    words: list[CaptionWord],
    voice: str,
    total_duration: float,
    work_dir: Path,
) -> Path:
    """Renders a WAV of the full dub aligned to caption timing."""
    if not piper_available():
        raise DependencyUnavailableError(
            "Dubbing requires the optional TTS extra: cd backend && uv sync --extra tts"
        )
    import numpy as np
    import soundfile as sf
    from piper import PiperVoice

    from app.config import get_settings
    from app.pipeline.captions.ass_writer import group_words
    from app.pipeline.captions.themes import get_theme

    voices_dir = get_settings().models_dir / "piper"
    model_path = voices_dir / f"{voice}.onnx"
    if not model_path.exists():
        _download_voice(voice, voices_dir)

    tts = PiperVoice.load(str(model_path))
    sr = tts.config.sample_rate
    track = np.zeros(int(total_duration * sr) + sr, dtype=np.float32)

    for page in group_words(words, get_theme("clean-sub").max_words_per_line):
        text = " ".join(w.w for w in page).strip()
        if not text:
            continue
        chunks = [np.frombuffer(c.audio_int16_bytes, dtype=np.int16) for c in tts.synthesize(text)]
        if not chunks:
            continue
        audio = np.concatenate(chunks).astype(np.float32) / 32768.0
        start_idx = int(page[0].s * sr)
        end_idx = min(start_idx + len(audio), len(track))
        track[start_idx:end_idx] += audio[: end_idx - start_idx]

    dest = work_dir / "dub.wav"
    sf.write(dest, np.clip(track, -1.0, 1.0), sr)
    return dest


def mix_dub_into_clip(clip: Path, dub_wav: Path, output: Path) -> Path:
    """Duck the original audio and lay the dub on top."""
    run_ffmpeg(
        [
            "-i",
            str(clip),
            "-i",
            str(dub_wav),
            "-filter_complex",
            "[0:a]volume=0.15[duck];[duck][1:a]amix=inputs=2:duration=first:normalize=0[aout]",
            "-map",
            "0:v",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(output),
        ]
    )
    return output


def _download_voice(voice: str, dest_dir: Path) -> None:
    """Piper voices are hosted on HF (rhasspy/piper-voices, non-gated)."""
    from huggingface_hub import hf_hub_download

    dest_dir.mkdir(parents=True, exist_ok=True)
    lang = voice.split("-")[0]  # e.g. en_US
    family = lang.split("_")[0]
    _, name, quality = voice.split("-")
    base = f"{family}/{lang}/{name}/{quality}/{voice}"
    for suffix in (".onnx", ".onnx.json"):
        path = hf_hub_download(repo_id="rhasspy/piper-voices", filename=f"{base}{suffix}")
        target = dest_dir / f"{voice}{suffix}"
        target.write_bytes(Path(path).read_bytes())
