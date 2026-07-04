"""Edit decision list (EDL) builder.

Combines the VAD silence map and transcript filler words into an ordered set
of keep-segments (jump cuts), then plans emphasis zooms on the edited
timeline. Pure functions — fully unit-testable without media.
"""

from __future__ import annotations

import re

from app.pipeline.schemas import (
    Cut,
    EditPlan,
    SpeechRegion,
    TranscriptData,
    VadResult,
    ZoomEvent,
)

FILLER_PATTERNS = [
    re.compile(r"^(um+|uh+|erm+|hmm+)$", re.IGNORECASE),
    re.compile(r"^(you know|i mean|sort of|kind of)$", re.IGNORECASE),
]

MAX_KEPT_PAUSE_S = 0.45  # pauses longer than this get tightened
EDGE_PAD_S = 0.10  # padding kept around speech at cut points
MIN_SEGMENT_S = 0.30  # discard slivers shorter than this
ZOOM_INTERVAL_S = 8.0  # at most one punch-in per this many seconds
ZOOM_FACTOR = 1.08
ZOOM_DURATION_S = 1.6


def find_filler_cuts(transcript: TranscriptData, start: float, end: float) -> list[Cut]:
    """Time ranges of standalone filler words inside [start, end]."""
    cuts: list[Cut] = []
    for word in transcript.words_between(start, end):
        token = word.w.strip(" ,.!?").lower()
        if any(p.match(token) for p in FILLER_PATTERNS) and (word.e - word.s) >= 0.12:
            cuts.append(Cut(s=word.s, e=word.e, reason="filler"))
    return cuts


def build_edit_plan(
    *,
    clip_start: float,
    clip_end: float,
    vad: VadResult,
    transcript: TranscriptData,
    remove_fillers: bool = True,
    tighten_pauses: bool = True,
) -> EditPlan:
    """Keep-list of source-time segments for the clip, with cut bookkeeping."""
    # Speech regions clamped to the clip window.
    speech = [
        SpeechRegion(s=max(r.s, clip_start), e=min(r.e, clip_end))
        for r in vad.regions
        if r.e > clip_start and r.s < clip_end
    ]
    if not speech:  # no VAD signal — keep everything
        return EditPlan(keep=[SpeechRegion(s=clip_start, e=clip_end)])

    cuts: list[Cut] = []
    keep: list[SpeechRegion] = []
    cursor = clip_start

    for region in speech:
        gap = region.s - cursor
        if tighten_pauses and gap > MAX_KEPT_PAUSE_S:
            # Tighten the pause: keep a beat of it, cut the rest.
            keep_until = cursor + MAX_KEPT_PAUSE_S / 2
            cuts.append(Cut(s=keep_until, e=region.s - EDGE_PAD_S, reason="silence"))
            if keep and keep_until > keep[-1].e:
                keep[-1] = SpeechRegion(s=keep[-1].s, e=keep_until)
        s = max(clip_start, region.s - EDGE_PAD_S)
        e = min(clip_end, region.e + EDGE_PAD_S)
        if keep and s <= keep[-1].e:
            keep[-1] = SpeechRegion(s=keep[-1].s, e=max(keep[-1].e, e))
        else:
            keep.append(SpeechRegion(s=s, e=e))
        cursor = max(cursor, region.e)

    # Trailing silence: drop anything after the last speech (outro cleanup).
    tail_gap = clip_end - cursor
    if tighten_pauses and tail_gap > MAX_KEPT_PAUSE_S:
        cuts.append(Cut(s=cursor + EDGE_PAD_S, e=clip_end, reason="silence"))

    if remove_fillers:
        filler_cuts = find_filler_cuts(transcript, clip_start, clip_end)
        keep = _subtract_cuts(keep, filler_cuts)
        cuts.extend(filler_cuts)

    keep = [k for k in keep if k.e - k.s >= MIN_SEGMENT_S]
    if not keep:
        keep = [SpeechRegion(s=clip_start, e=clip_end)]

    plan = EditPlan(keep=keep, cuts=sorted(cuts, key=lambda c: c.s))
    plan.zooms = plan_zooms(plan)
    return plan


def _subtract_cuts(keep: list[SpeechRegion], cuts: list[Cut]) -> list[SpeechRegion]:
    for cut in sorted(cuts, key=lambda c: c.s):
        next_keep: list[SpeechRegion] = []
        for seg in keep:
            if cut.e <= seg.s or cut.s >= seg.e:
                next_keep.append(seg)
                continue
            if cut.s > seg.s:
                next_keep.append(SpeechRegion(s=seg.s, e=cut.s))
            if cut.e < seg.e:
                next_keep.append(SpeechRegion(s=cut.e, e=seg.e))
        keep = next_keep
    return keep


def plan_zooms(plan: EditPlan) -> list[ZoomEvent]:
    """Subtle punch-ins on the edited timeline: at the start (hook emphasis)
    and after significant jump cuts, spaced at least ZOOM_INTERVAL_S apart."""
    zooms: list[ZoomEvent] = []
    edited_t = 0.0
    last_zoom = -ZOOM_INTERVAL_S
    for i, seg in enumerate(plan.keep):
        if i > 0 and edited_t - last_zoom >= ZOOM_INTERVAL_S:
            zooms.append(ZoomEvent(t=edited_t, dur=ZOOM_DURATION_S, factor=ZOOM_FACTOR))
            last_zoom = edited_t
        edited_t += seg.e - seg.s
    return zooms


def source_to_edited(plan: EditPlan, source_t: float) -> float | None:
    """Map a source timestamp into the edited timeline (None if cut away)."""
    edited = 0.0
    for seg in plan.keep:
        if source_t < seg.s:
            return None
        if source_t <= seg.e:
            return edited + (source_t - seg.s)
        edited += seg.e - seg.s
    return None
