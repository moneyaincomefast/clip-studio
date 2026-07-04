from __future__ import annotations

from app.pipeline.analyze.analyzer import (
    _closest_target,
    _expand_to_target,
    _snap_to_sentences,
    _windows,
)
from app.pipeline.edit.planner import build_edit_plan
from app.pipeline.orchestrator import build_caption_words
from app.pipeline.schemas import Segment, SpeechRegion, TranscriptData, VadResult, Word


def _segments() -> list[Segment]:
    out = []
    t = 0.0
    for i in range(40):
        words = [Word(w=f"w{i}_{j}", s=t + j * 0.4, e=t + j * 0.4 + 0.3) for j in range(10)]
        out.append(
            Segment(
                id=i,
                s=t,
                e=t + 4.0,
                text=" ".join(w.w for w in words) + ".",
                words=words,
            )
        )
        t += 5.0
    return out


def test_snap_to_sentence_boundaries() -> None:
    segments = _segments()
    snapped = _snap_to_sentences(11.0, 43.0, segments)
    assert snapped is not None
    start, end = snapped
    assert start in {s.s for s in segments}  # never cuts mid-sentence
    assert end in {s.e for s in segments}


def test_single_sentence_candidate_expands_to_target() -> None:
    segments = _segments()  # 4s sentences, 1s gaps
    # LLM nominated one 4s sentence with a 30s target → grows across neighbors.
    start, end = _expand_to_target(10.0, 14.0, 30, segments)
    assert end - start >= 18.0  # at least 0.6 × target
    assert end - start <= 42.0  # capped at 1.4 × target
    assert start in {s.s for s in segments} and end in {s.e for s in segments}
    assert start <= 10.0 and end >= 14.0  # still contains the original moment


def test_expand_keeps_long_clips_unchanged() -> None:
    segments = _segments()
    start, end = _expand_to_target(0.0, 44.0, 45, segments)
    assert (start, end) == (0.0, 44.0)


def test_closest_duration_target() -> None:
    assert _closest_target(19.0) == 15
    assert _closest_target(38.0) == 45
    assert _closest_target(200.0) == 90


def test_windows_cover_all_segments_with_overlap() -> None:
    segments = _segments()
    windows = _windows(segments)
    covered = {seg.id for w in windows for seg in w}
    assert covered == {s.id for s in segments}


def test_caption_words_remap_to_edited_timeline() -> None:
    segments = _segments()[:2]  # 0-4s and 5-9s with a 1s gap
    transcript = TranscriptData(language="en", text="", segments=segments)
    vad = VadResult(regions=[SpeechRegion(s=0.0, e=4.0), SpeechRegion(s=5.0, e=9.0)])
    plan = build_edit_plan(
        clip_start=0.0, clip_end=9.0, vad=vad, transcript=transcript, remove_fillers=False
    )
    words = build_caption_words(transcript, plan)
    assert words, "caption words should survive remapping"
    # Monotonic on the edited timeline and within its bounds.
    for a, b in zip(words, words[1:], strict=False):
        assert b.s >= a.s - 1e-6
    assert words[-1].e <= plan.edited_duration + 0.2
