"""Speaker diarization without gated models or accounts.

VAD speech regions → ECAPA speaker embeddings (SpeechBrain, non-gated HF
model) → agglomerative clustering with automatic speaker-count estimation →
speaker turns. Lower ceremony than pyannote but no signup required.
"""

from __future__ import annotations

import gc
from pathlib import Path

import numpy as np

from app.config import get_settings
from app.core.logging import get_logger
from app.pipeline.ingest.importers import ProgressFn
from app.pipeline.schemas import (
    DiarizationResult,
    SpeakerTurn,
    TranscriptData,
    VadResult,
)

logger = get_logger(__name__)

EMBED_MODEL = "speechbrain/spkrec-ecapa-voxceleb"
WINDOW_S = 1.5
HOP_S = 0.75
MAX_SPEAKERS = 6
SAMPLE_RATE = 16000


class EcapaDiarizer:
    def diarize(self, wav_path: Path, vad: VadResult, progress: ProgressFn) -> DiarizationResult:
        import soundfile as sf
        import torch
        from sklearn.cluster import AgglomerativeClustering
        from speechbrain.inference.speaker import EncoderClassifier

        progress(0.05, "loading speaker model")
        classifier = EncoderClassifier.from_hparams(
            source=EMBED_MODEL,
            savedir=str(get_settings().models_dir / "ecapa-voxceleb"),
            run_opts={"device": "cpu"},
        )

        audio, sr = sf.read(wav_path, dtype="float32", always_2d=False)
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if sr != SAMPLE_RATE:
            raise ValueError(f"expected {SAMPLE_RATE} Hz wav, got {sr}")

        # Sliding windows inside speech regions.
        windows: list[tuple[float, float]] = []
        for region in vad.regions:
            t = region.s
            while t + WINDOW_S <= region.e:
                windows.append((t, t + WINDOW_S))
                t += HOP_S
            if not windows or windows[-1][1] < region.e - 0.3:
                windows.append((max(region.s, region.e - WINDOW_S), region.e))

        if len(windows) < 2:
            turns = [SpeakerTurn(s=r.s, e=r.e, speaker="S1") for r in vad.regions]
            return DiarizationResult(turns=turns, num_speakers=1 if turns else 0)

        embeddings: list[np.ndarray] = []
        for i, (s, e) in enumerate(windows):
            chunk = audio[int(s * sr) : int(e * sr)]
            with torch.no_grad():
                emb = classifier.encode_batch(torch.from_numpy(chunk).unsqueeze(0))
            embeddings.append(emb.squeeze().cpu().numpy())
            if i % 20 == 0:
                progress(0.1 + 0.7 * i / len(windows), "embedding speech")

        matrix = np.vstack(embeddings)
        matrix = matrix / np.linalg.norm(matrix, axis=1, keepdims=True)

        progress(0.85, "clustering speakers")
        labels = self._cluster(matrix, AgglomerativeClustering)

        turns = self._labels_to_turns(windows, labels)
        num = len({t.speaker for t in turns})
        logger.info("diarize_done", windows=len(windows), speakers=num)

        del classifier
        gc.collect()
        progress(1.0, f"{num} speaker(s) detected")
        return DiarizationResult(turns=turns, num_speakers=num)

    @staticmethod
    def _cluster(matrix: np.ndarray, cls) -> np.ndarray:
        """Distance-threshold clustering; caps at MAX_SPEAKERS."""
        clustering = cls(
            n_clusters=None,
            distance_threshold=0.8,
            metric="cosine",
            linkage="average",
        ).fit(matrix)
        if clustering.n_clusters_ > MAX_SPEAKERS:
            clustering = cls(n_clusters=MAX_SPEAKERS, metric="cosine", linkage="average").fit(
                matrix
            )
        return clustering.labels_

    @staticmethod
    def _labels_to_turns(
        windows: list[tuple[float, float]], labels: np.ndarray
    ) -> list[SpeakerTurn]:
        # Relabel clusters in order of first appearance → S1, S2, …
        order: dict[int, str] = {}
        for lbl in labels:
            if lbl not in order:
                order[lbl] = f"S{len(order) + 1}"

        turns: list[SpeakerTurn] = []
        for (s, e), lbl in zip(windows, labels, strict=True):
            name = order[lbl]
            if turns and turns[-1].speaker == name and s <= turns[-1].e + 0.5:
                turns[-1] = SpeakerTurn(s=turns[-1].s, e=max(turns[-1].e, e), speaker=name)
            else:
                turns.append(SpeakerTurn(s=s, e=e, speaker=name))
        return turns


def apply_speakers(transcript: TranscriptData, diarization: DiarizationResult) -> TranscriptData:
    """Tag each transcript segment with the dominant overlapping speaker."""
    for seg in transcript.segments:
        best, best_overlap = None, 0.0
        for turn in diarization.turns:
            overlap = max(0.0, min(seg.e, turn.e) - max(seg.s, turn.s))
            if overlap > best_overlap:
                best, best_overlap = turn.speaker, overlap
        seg.speaker = best
    return transcript
