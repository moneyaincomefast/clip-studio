from __future__ import annotations

from app.core.errors import DependencyUnavailableError
from app.models.enums import ClipCategory
from app.pipeline.analyze.analyzer import ClipAnalyzer
from app.pipeline.schemas import Segment, TranscriptData, Word


def _transcript(count: int = 36) -> TranscriptData:
    segments: list[Segment] = []
    t = 0.0
    for i in range(count):
        text = (
            f"Here is the biggest lesson number {i} because this strategy changed "
            "how creators make clips."
        )
        words = [
            Word(w=word, s=t + j * 0.3, e=t + j * 0.3 + 0.2) for j, word in enumerate(text.split())
        ]
        segments.append(Segment(id=i, s=t, e=t + 4.0, text=text, words=words))
        t += 5.0
    return TranscriptData(language="en", text=" ".join(s.text for s in segments), segments=segments)


class _FakeLlm:
    """Serves the map stage; the reduce is deterministic and never calls out."""

    def __init__(self, moments: list[dict] | None = None, fail: bool = False) -> None:
        self.moments = moments or []
        self.fail = fail

    def generate_structured(self, response_model, **_kwargs):
        if self.fail:
            raise DependencyUnavailableError("Ollama request failed: timed out")
        return response_model(moments=self.moments)


def _spread_moments(count: int) -> list[dict]:
    return [
        {
            "start_s": float(i * 10),
            "end_s": float(i * 10 + 20),
            "category": ClipCategory.EDUCATIONAL,
            "virality_score": 75 + i % 10,
            "rationale": "Clear standalone lesson.",
        }
        for i in range(count)
    ]


def _progress(_value: float, _message: str) -> None:
    return None


def test_generous_mode_keeps_more_clips_than_strict_mode() -> None:
    transcript = _transcript()
    generous = ClipAnalyzer(_FakeLlm(_spread_moments(16))).analyze(
        transcript,
        _progress,
        discovery_mode="generous",
        target_clip_count=10,
    )
    strict = ClipAnalyzer(_FakeLlm(_spread_moments(16))).analyze(
        transcript,
        _progress,
        discovery_mode="strict",
        target_clip_count=4,
    )
    assert len(generous.clips) == 10
    assert len(strict.clips) == 4
    assert generous.clips[0].score_breakdown["hook_strength"] >= 80


def test_nearby_duration_variants_are_preserved() -> None:
    moments = [
        {
            "start_s": 0.0,
            "end_s": 25.0,
            "category": ClipCategory.HOOK,
            "virality_score": 88,
            "rationale": "Short hook version.",
        },
        {
            "start_s": 0.0,
            "end_s": 60.0,
            "category": ClipCategory.EDUCATIONAL,
            "virality_score": 84,
            "rationale": "Longer context version.",
        },
    ]
    result = ClipAnalyzer(_FakeLlm(moments)).analyze(
        _transcript(),
        _progress,
        discovery_mode="generous",
        target_clip_count=10,
    )
    assert len(result.clips) == 2
    assert {clip.duration_target for clip in result.clips} == {30, 60}


def test_sparse_llm_output_uses_transcript_fallback() -> None:
    result = ClipAnalyzer(_FakeLlm(moments=[])).analyze(
        _transcript(),
        _progress,
        discovery_mode="generous",
        target_clip_count=12,
        clip_style="educational",
    )
    assert result.clips
    assert all(clip.source == "fallback" for clip in result.clips)
    assert result.clips[0].rationale.startswith("Transcript heuristic selected")


def test_llm_timeouts_skip_windows_instead_of_failing() -> None:
    result = ClipAnalyzer(_FakeLlm(fail=True)).analyze(
        _transcript(),
        _progress,
        discovery_mode="generous",
        target_clip_count=12,
    )
    assert result.clips
    assert all(clip.source == "fallback" for clip in result.clips)
