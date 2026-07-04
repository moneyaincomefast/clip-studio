from __future__ import annotations

from app.pipeline.edit.planner import build_edit_plan, source_to_edited
from app.pipeline.schemas import Segment, SpeechRegion, TranscriptData, VadResult, Word


def _transcript() -> TranscriptData:
    words = [
        Word(w="So", s=10.0, e=10.2),
        Word(w="um", s=10.3, e=10.7),
        Word(w="today", s=10.8, e=11.2),
        Word(w="we", s=11.3, e=11.5),
        Word(w="learn.", s=11.6, e=12.0),
    ]
    seg = Segment(id=0, s=10.0, e=12.0, text="So um today we learn.", words=words)
    return TranscriptData(language="en", text=seg.text, segments=[seg])


def test_silence_is_tightened() -> None:
    vad = VadResult(regions=[SpeechRegion(s=10.0, e=12.0), SpeechRegion(s=15.0, e=18.0)])
    plan = build_edit_plan(
        clip_start=10.0,
        clip_end=18.0,
        vad=vad,
        transcript=_transcript(),
        remove_fillers=False,
    )
    # The 3s pause between 12 and 15 must be mostly cut.
    assert plan.edited_duration < 6.5
    assert any(c.reason == "silence" for c in plan.cuts)
    # Speech itself is preserved.
    assert plan.keep[0].s <= 10.0 + 0.2
    assert plan.keep[-1].e >= 18.0 - 0.2


def test_filler_words_removed() -> None:
    vad = VadResult(regions=[SpeechRegion(s=10.0, e=12.0)])
    plan = build_edit_plan(
        clip_start=10.0,
        clip_end=12.0,
        vad=vad,
        transcript=_transcript(),
        remove_fillers=True,
        tighten_pauses=False,
    )
    fillers = [c for c in plan.cuts if c.reason == "filler"]
    assert len(fillers) == 1
    assert 10.2 <= fillers[0].s <= 10.4
    # The keep list has a hole where "um" was.
    assert len(plan.keep) == 2


def test_no_vad_keeps_everything() -> None:
    plan = build_edit_plan(
        clip_start=5.0, clip_end=15.0, vad=VadResult(regions=[]), transcript=_transcript()
    )
    assert plan.keep == [SpeechRegion(s=5.0, e=15.0)]
    assert plan.edited_duration == 10.0


def test_source_to_edited_mapping() -> None:
    plan = build_edit_plan(
        clip_start=10.0,
        clip_end=18.0,
        vad=VadResult(regions=[SpeechRegion(s=10.0, e=12.0), SpeechRegion(s=15.0, e=18.0)]),
        transcript=_transcript(),
        remove_fillers=False,
    )
    first = source_to_edited(plan, 10.5)
    assert first is not None and 0.0 <= first <= 1.0
    # A time inside the cut pause maps to None.
    assert source_to_edited(plan, 13.5) is None
    # Later speech maps after the jump cut (edited < source offset).
    later = source_to_edited(plan, 16.0)
    assert later is not None
    assert later < 16.0 - 10.0


def test_zooms_are_spaced() -> None:
    regions = [SpeechRegion(s=float(i * 10), e=float(i * 10 + 8)) for i in range(5)]
    plan = build_edit_plan(
        clip_start=0.0,
        clip_end=48.0,
        vad=VadResult(regions=regions),
        transcript=TranscriptData(language="en", text="", segments=[]),
    )
    for a, b in zip(plan.zooms, plan.zooms[1:], strict=False):
        assert b.t - a.t >= 8.0
