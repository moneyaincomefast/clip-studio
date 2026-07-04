"""Silence/speech detection with Silero VAD (ONNX, CPU — tiny and fast)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from app.config import get_settings
from app.pipeline.schemas import SpeechRegion, VadResult

SAMPLE_RATE = 16000
WINDOW = 512  # samples per inference at 16 kHz
CONTEXT = 64  # Silero v5 expects the last 64 samples of the previous window prepended


class SileroVad:
    def __init__(self, model_path: Path | None = None) -> None:
        import onnxruntime as ort

        settings = get_settings()
        path = model_path or settings.models_dir / settings.models.vad.model_file
        self.session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])

    def speech_probs(self, audio: np.ndarray) -> np.ndarray:
        """Per-window speech probability for 16 kHz mono float32 audio."""
        state = np.zeros((2, 1, 128), dtype=np.float32)
        context = np.zeros(CONTEXT, dtype=np.float32)
        sr = np.array(SAMPLE_RATE, dtype=np.int64)
        probs: list[float] = []
        n = len(audio)
        for off in range(0, n, WINDOW):
            chunk = audio[off : off + WINDOW]
            if len(chunk) < WINDOW:
                chunk = np.pad(chunk, (0, WINDOW - len(chunk)))
            window = np.concatenate([context, chunk])[np.newaxis, :]
            out, state = self.session.run(None, {"input": window, "state": state, "sr": sr})
            probs.append(float(out[0][0]))
            context = chunk[-CONTEXT:]
        return np.array(probs, dtype=np.float32)

    def detect(
        self,
        wav_path: Path,
        *,
        threshold: float = 0.5,
        min_speech_s: float = 0.25,
        min_silence_s: float = 0.35,
        pad_s: float = 0.12,
    ) -> VadResult:
        import soundfile as sf

        audio, sr = sf.read(wav_path, dtype="float32", always_2d=False)
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if sr != SAMPLE_RATE:
            raise ValueError(f"expected {SAMPLE_RATE} Hz wav, got {sr}")

        probs = self.speech_probs(audio)
        step = WINDOW / SAMPLE_RATE
        total = len(audio) / SAMPLE_RATE

        regions: list[SpeechRegion] = []
        speech_start: float | None = None
        silence_run = 0.0
        for i, p in enumerate(probs):
            t = i * step
            if p >= threshold:
                if speech_start is None:
                    speech_start = t
                silence_run = 0.0
            elif speech_start is not None:
                silence_run += step
                if silence_run >= min_silence_s:
                    end = t - silence_run + step
                    if end - speech_start >= min_speech_s:
                        regions.append(SpeechRegion(s=speech_start, e=end))
                    speech_start, silence_run = None, 0.0
        if speech_start is not None:
            end = total
            if end - speech_start >= min_speech_s:
                regions.append(SpeechRegion(s=speech_start, e=end))

        # Pad and merge overlapping regions.
        padded: list[SpeechRegion] = []
        for r in regions:
            s, e = max(0.0, r.s - pad_s), min(total, r.e + pad_s)
            if padded and s <= padded[-1].e:
                padded[-1] = SpeechRegion(s=padded[-1].s, e=max(padded[-1].e, e))
            else:
                padded.append(SpeechRegion(s=s, e=e))
        return VadResult(regions=padded)
