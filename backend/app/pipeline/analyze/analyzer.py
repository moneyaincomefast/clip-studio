"""Clip selection: recall-first map-reduce LLM analysis plus fallback discovery.

The professional workflow should surface a generous review set, not a tiny
"best of" list. The LLM still finds and ranks moments, but deterministic
transcript heuristics backstop sparse model output and the dedupe step preserves
nearby clips when they have distinct hooks, durations, or endings.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from app.core.errors import DependencyUnavailableError
from app.core.logging import get_logger
from app.models.enums import ClipCategory
from app.pipeline.analyze.llm import OllamaClient
from app.pipeline.ingest.importers import ProgressFn
from app.pipeline.schemas import AnalyzeResult, ClipPlan, Segment, TranscriptData

logger = get_logger(__name__)

DURATION_TARGETS = [15, 30, 45, 60, 90]
DEFAULT_WINDOW_WORDS = 1400
DEFAULT_OVERLAP_WORDS = 250

DISCOVERY_PROFILES: dict[str, dict[str, float | int]] = {
    "generous": {
        "max_moments_per_window": 20,
        "default_max_clips": 80,
        "window_words": 1150,
        "overlap_words": 350,
        "overlap_threshold": 0.86,
        "fallback_threshold": 44,
    },
    "balanced": {
        "max_moments_per_window": 12,
        "default_max_clips": 40,
        "window_words": 1400,
        "overlap_words": 250,
        "overlap_threshold": 0.68,
        "fallback_threshold": 55,
    },
    "strict": {
        "max_moments_per_window": 8,
        "default_max_clips": 20,
        "window_words": 1700,
        "overlap_words": 180,
        "overlap_threshold": 0.55,
        "fallback_threshold": 66,
    },
}

STYLE_GUIDANCE = {
    "viral": "Prioritize broad appeal, strong hooks, surprise, emotion, and retention.",
    "educational": "Prioritize clear lessons, frameworks, mistakes, how-to moments, and examples.",
    "podcast": "Prioritize self-contained conversations, sharp opinions, stories, and Q&A turns.",
    "sales": "Prioritize objections, pain points, proof, transformations, and concise takeaways.",
    "motivational": (
        "Prioritize emotional turns, discipline, ambition, resilience, and strong endings."
    ),
    "funny": "Prioritize punchlines, absurd moments, playful exchanges, and escalation.",
    "controversial": "Prioritize contrarian claims, tension, myths, and debate-worthy statements.",
    "highlights": "Prioritize the strongest standalone highlights across all themes.",
}

HOOK_TERMS = {
    "biggest",
    "mistake",
    "secret",
    "truth",
    "never",
    "always",
    "why",
    "how",
    "what",
    "nobody",
    "everyone",
    "problem",
    "lesson",
    "changed",
    "realized",
    "surprising",
}
EMOTION_TERMS = {
    "love",
    "hate",
    "fear",
    "angry",
    "excited",
    "pain",
    "hard",
    "crazy",
    "shocking",
    "amazing",
    "terrible",
}
EDUCATION_TERMS = {
    "because",
    "example",
    "step",
    "framework",
    "learn",
    "means",
    "strategy",
    "system",
    "process",
}
CONTROVERSY_TERMS = {
    "wrong",
    "myth",
    "controversial",
    "disagree",
    "lie",
    "fake",
    "overrated",
    "underrated",
}

_SYSTEM = """You are an expert short-form video editor who finds professional clips in
long videos. You understand hooks, retention, storytelling, creator packaging,
and platform algorithms (TikTok, Reels, Shorts). Be recall-first: surface every
usable moment that could become a good clip, then score it honestly."""

_MAP_PROMPT = """Below is a portion of a video transcript. Each line is one sentence with its
start and end time in seconds.

Find strong self-contained moments for short-form clips (15-90 seconds each).
Style target: {style_guidance}

Look for: strong hooks, storytelling, educational value, humor, emotion, motivation,
surprising facts, controversial statements, Q&A exchanges, clear takeaways, and
strong endings.

Rules:
- A moment MUST start at the beginning of a sentence and end at the end of a sentence.
- A moment MUST make complete sense to someone who has not seen the rest of the video.
- A moment should span several consecutive sentences when context helps.
- Prefer moments that open with an attention-grabbing line.
- Be generous. Return up to {max_moments} usable moments; only return fewer if
  the section genuinely has fewer usable clips.
- rationale: one short sentence on why the moment works as a clip.

TRANSCRIPT PORTION:
{lines}"""


# Kept intentionally small: every extra field slows Ollama's schema-constrained
# generation, and the map calls are the pipeline's LLM bottleneck. Component
# scores come from the deterministic _score_breakdown instead.
class _Moment(BaseModel):
    start_s: float
    end_s: float
    category: ClipCategory
    virality_score: float = Field(ge=0, le=100)
    rationale: str
    hook_text: str = ""


class _MomentList(BaseModel):
    moments: list[_Moment]


class _FinalClip(BaseModel):
    start_s: float
    end_s: float
    category: ClipCategory
    virality_score: float = Field(ge=0, le=100)
    duration_target: int
    rationale: str
    hook_text: str = ""
    hook_score: float = Field(default=0, ge=0, le=100)
    clarity_score: float = Field(default=0, ge=0, le=100)
    retention_score: float = Field(default=0, ge=0, le=100)
    surprise_score: float = Field(default=0, ge=0, le=100)
    educational_score: float = Field(default=0, ge=0, le=100)
    source: str = "llm"


def _windows(
    segments: list[Segment],
    window_words: int = DEFAULT_WINDOW_WORDS,
    overlap_words: int = DEFAULT_OVERLAP_WORDS,
) -> list[list[Segment]]:
    """Overlapping windows of words at segment granularity."""
    out: list[list[Segment]] = []
    i = 0
    while i < len(segments):
        window: list[Segment] = []
        count = 0
        j = i
        while j < len(segments) and count < window_words:
            window.append(segments[j])
            count += len(segments[j].text.split())
            j += 1
        out.append(window)
        if j >= len(segments):
            break
        back = 0
        k = j - 1
        while k > i and back < overlap_words:
            back += len(segments[k].text.split())
            k -= 1
        i = max(k, i + 1)
    return out


def _fmt_lines(segments: list[Segment]) -> str:
    return "\n".join(f"[{s.s:.1f} - {s.e:.1f}] {s.text}" for s in segments)


def _snap_to_sentences(
    start: float, end: float, segments: list[Segment]
) -> tuple[float, float] | None:
    """Snap bounds to enclosing segment boundaries; None if nothing matches."""
    starts = [s for s in segments if abs(s.s - start) < 4.0 or (s.s <= start < s.e)]
    ends = [s for s in segments if abs(s.e - end) < 4.0 or (s.s < end <= s.e)]
    if not starts or not ends:
        return None
    snapped_start = min(starts, key=lambda s: abs(s.s - start)).s
    snapped_end = min(ends, key=lambda s: abs(s.e - end)).e
    if snapped_end <= snapped_start:
        return None
    return snapped_start, snapped_end


def _expand_to_target(
    start: float, end: float, target: int, segments: list[Segment]
) -> tuple[float, float]:
    """Grow a too-short clip across whole neighboring sentences."""
    max_len = min(target * 1.4, 120.0)
    min_len = max(10.0, target * 0.6)
    indices = [i for i, s in enumerate(segments) if s.s >= start - 0.01 and s.e <= end + 0.01]
    if not indices:
        return start, end
    i0, i1 = indices[0], indices[-1]

    while segments[i1].e - segments[i0].s < min_len:
        if i1 + 1 < len(segments) and segments[i1 + 1].e - segments[i0].s <= max_len:
            i1 += 1
        elif i0 > 0 and segments[i1].e - segments[i0 - 1].s <= max_len:
            i0 -= 1
        else:
            break
    return segments[i0].s, segments[i1].e


def _closest_target(duration: float) -> int:
    return min(DURATION_TARGETS, key=lambda t: abs(t - duration))


def _duration(segments: list[Segment]) -> float:
    if not segments:
        return 0.0
    return max(0.0, segments[-1].e - segments[0].s)


def _auto_target_count(duration_s: float, mode: str) -> int:
    minutes = max(duration_s / 60.0, 1.0)
    if mode == "strict":
        return min(25, max(4, round(minutes / 5.0)))
    if mode == "balanced":
        return min(50, max(8, round(minutes / 2.5)))
    return min(100, max(12, round(minutes / 1.3)))


def _profile(mode: str, target_clip_count: int | None, duration_s: float) -> dict[str, Any]:
    normalized = mode if mode in DISCOVERY_PROFILES else "generous"
    profile = dict(DISCOVERY_PROFILES[normalized])
    max_clips = target_clip_count or _auto_target_count(duration_s, normalized)
    profile["mode"] = normalized
    profile["max_clips"] = min(100, max(1, int(max_clips)))
    # Fallback heuristics backstop sparse LLM output; they must not drown a
    # small-but-distinct LLM set, so only trigger when output is near-empty
    # relative to the target.
    profile["sparse_floor"] = max(1, int(profile["max_clips"]) // 10)
    return profile


class ClipAnalyzer:
    def __init__(self, llm: OllamaClient | None = None) -> None:
        self.llm = llm or OllamaClient()

    def analyze(
        self,
        transcript: TranscriptData,
        progress: ProgressFn,
        *,
        discovery_mode: str = "generous",
        target_clip_count: int | None = None,
        clip_style: str = "viral",
    ) -> AnalyzeResult:
        segments = transcript.segments
        if not segments:
            return AnalyzeResult(clips=[])

        style = clip_style if clip_style in STYLE_GUIDANCE else "viral"
        profile = _profile(discovery_mode, target_clip_count, _duration(segments))
        windows = _windows(
            segments,
            int(profile["window_words"]),
            int(profile["overlap_words"]),
        )

        candidates: list[_Moment] = []
        skipped = 0
        for i, window in enumerate(windows):
            progress(0.05 + 0.75 * (i / len(windows)), f"analyzing section {i + 1}/{len(windows)}")
            try:
                result = self.llm.generate_structured(
                    _MomentList,
                    system=_SYSTEM,
                    prompt=_MAP_PROMPT.format(
                        style_guidance=STYLE_GUIDANCE[style],
                        max_moments=int(profile["max_moments_per_window"]),
                        lines=_fmt_lines(window),
                    ),
                    retries=1,
                    timeout=240.0,
                )
            except DependencyUnavailableError as exc:
                # One slow/hung window must not kill the whole job — the
                # overlap and the transcript fallback cover the gap.
                skipped += 1
                logger.warning("analyze_window_skipped", window=i, error=str(exc)[:200])
                continue
            candidates.extend(result.moments)
        logger.info(
            "analyze_map_done", windows=len(windows), skipped=skipped, candidates=len(candidates)
        )

        # Deterministic reduce: overlapping windows yield near-duplicate
        # moments, and the dedupe in _build_clip_plans handles those. A second
        # "curate the whole set" LLM call added minutes per video and timed
        # out on long transcripts, so ranking is code-side now.
        progress(0.82, "ranking clips")
        final_clips: list[_FinalClip] = [
            _FinalClip(
                start_s=m.start_s,
                end_s=m.end_s,
                category=m.category,
                virality_score=m.virality_score,
                duration_target=_closest_target(m.end_s - m.start_s),
                rationale=m.rationale,
                hook_text=m.hook_text,
            )
            for m in candidates
        ]

        if len(final_clips) < int(profile["sparse_floor"]):
            progress(0.88, "finding additional transcript moments")
            final_clips.extend(
                _fallback_candidates(
                    segments,
                    style=style,
                    mode=str(profile["mode"]),
                    max_candidates=int(profile["max_clips"]) * 2,
                    min_score=float(profile["fallback_threshold"]),
                )
            )

        clips = _build_clip_plans(final_clips, transcript, profile, style)
        clips.sort(key=lambda c: c.virality_score, reverse=True)
        clips = clips[: int(profile["max_clips"])]
        progress(1.0, f"selected {len(clips)} clips")
        return AnalyzeResult(clips=clips)


def _build_clip_plans(
    final_clips: list[_FinalClip],
    transcript: TranscriptData,
    profile: dict[str, Any],
    style: str,
) -> list[ClipPlan]:
    clips: list[ClipPlan] = []
    overlap_threshold = float(profile["overlap_threshold"])

    for c in final_clips:
        snapped = _snap_to_sentences(c.start_s, c.end_s, transcript.segments)
        if snapped is None:
            continue
        target = c.duration_target if c.duration_target in DURATION_TARGETS else 30
        start, end = _expand_to_target(*snapped, target, transcript.segments)
        duration = end - start
        if not 8.0 <= duration <= 120.0:
            continue

        excerpt = transcript.text_between(start, end)[:800]
        if _is_duplicate(start, end, excerpt, clips, overlap_threshold):
            continue

        breakdown = _score_breakdown(excerpt, duration, style, c)
        score = max(c.virality_score, _weighted_score(breakdown))
        clips.append(
            ClipPlan(
                start_s=start,
                end_s=end,
                duration_target=_closest_target(duration),
                category=c.category,
                virality_score=round(min(100.0, score), 1),
                score_breakdown=breakdown,
                rationale=c.rationale,
                hook_text=c.hook_text,
                excerpt=excerpt[:500],
                source=c.source,
            )
        )
    return clips


def _fallback_candidates(
    segments: list[Segment],
    *,
    style: str,
    mode: str,
    max_candidates: int,
    min_score: float,
) -> list[_FinalClip]:
    stride = 1 if mode == "generous" else 2 if mode == "balanced" else 4
    target_durations = [15, 30, 45, 60, 90] if mode == "generous" else [30, 45, 60]
    candidates: list[_FinalClip] = []

    for i in range(0, len(segments), stride):
        for target in target_durations:
            end_i = _end_index_for_target(segments, i, target)
            if end_i is None:
                continue
            start, end = segments[i].s, segments[end_i].e
            duration = end - start
            if not 8.0 <= duration <= 120.0:
                continue
            text = " ".join(s.text for s in segments[i : end_i + 1])
            breakdown = _score_breakdown(text, duration, style)
            score = _weighted_score(breakdown)
            if score < min_score:
                continue
            candidates.append(
                _FinalClip(
                    start_s=start,
                    end_s=end,
                    category=_category_for_text(text),
                    virality_score=round(score, 1),
                    duration_target=_closest_target(duration),
                    rationale=_fallback_rationale(text, style),
                    hook_text=segments[i].text[:120],
                    hook_score=breakdown["hook_strength"],
                    clarity_score=breakdown["standalone_clarity"],
                    retention_score=breakdown["retention_potential"],
                    surprise_score=breakdown["surprise_emotion"],
                    educational_score=breakdown["educational_value"],
                    source="fallback",
                )
            )

    candidates.sort(key=lambda c: c.virality_score, reverse=True)
    return candidates[:max_candidates]


def _end_index_for_target(segments: list[Segment], start_i: int, target: int) -> int | None:
    for end_i in range(start_i, len(segments)):
        duration = segments[end_i].e - segments[start_i].s
        if duration >= target * 0.75:
            return end_i
        if duration > min(120.0, target * 1.5):
            return None
    return None


def _score_breakdown(
    text: str,
    duration: float,
    style: str,
    model_clip: _FinalClip | None = None,
) -> dict[str, float]:
    lower = text.lower()
    words = re.findall(r"[a-z0-9']+", lower)
    unique_words = set(words)
    first_words = set(words[:18])

    hook = 42 + 8 * len(first_words & HOOK_TERMS) + (12 if "?" in text[:180] else 0)
    hook += 10 if re.search(r"\b\d+(\.\d+)?\b", text[:180]) else 0
    clarity = 78 if 35 <= len(words) <= 190 else 62 if 18 <= len(words) <= 230 else 48
    retention = 50 + min(25, len(unique_words) / 3) + (10 if duration <= 60 else 0)
    surprise = (
        38 + 8 * len(unique_words & EMOTION_TERMS) + 10 * len(unique_words & CONTROVERSY_TERMS)
    )
    education = 36 + 8 * len(unique_words & EDUCATION_TERMS)

    if style == "educational":
        education += 18
    elif style == "controversial":
        surprise += 18
    elif style == "motivational":
        surprise += 12
        retention += 6
    elif style == "funny":
        surprise += 10
        hook += 8
    elif style == "sales":
        clarity += 8
        retention += 8
    elif style == "podcast":
        clarity += 6
        surprise += 6

    scores = {
        "hook_strength": hook,
        "standalone_clarity": clarity,
        "retention_potential": retention,
        "surprise_emotion": surprise,
        "educational_value": education,
    }
    if model_clip is not None:
        model_scores = {
            "hook_strength": model_clip.hook_score,
            "standalone_clarity": model_clip.clarity_score,
            "retention_potential": model_clip.retention_score,
            "surprise_emotion": model_clip.surprise_score,
            "educational_value": model_clip.educational_score,
        }
        scores = {key: max(value, model_scores[key] or 0) for key, value in scores.items()}
    return {key: round(min(100.0, max(0.0, value)), 1) for key, value in scores.items()}


def _weighted_score(scores: dict[str, float]) -> float:
    return (
        scores["hook_strength"] * 0.28
        + scores["standalone_clarity"] * 0.24
        + scores["retention_potential"] * 0.22
        + scores["surprise_emotion"] * 0.16
        + scores["educational_value"] * 0.10
    )


def _category_for_text(text: str) -> ClipCategory:
    lower = text.lower()
    if "?" in text:
        return ClipCategory.QA
    if any(term in lower for term in CONTROVERSY_TERMS):
        return ClipCategory.CONTROVERSIAL
    if any(term in lower for term in EDUCATION_TERMS):
        return ClipCategory.EDUCATIONAL
    if any(term in lower for term in EMOTION_TERMS):
        return ClipCategory.EMOTIONAL
    if any(term in lower for term in HOOK_TERMS):
        return ClipCategory.HOOK
    return ClipCategory.STORY


def _fallback_rationale(text: str, style: str) -> str:
    opener = text.strip().split(".")[0][:90]
    if style == "educational":
        return (
            "Transcript heuristic selected this because it contains a clear "
            f"teachable moment: {opener}."
        )
    if style == "controversial":
        return f"Transcript heuristic selected this because it has a debate-worthy claim: {opener}."
    return (
        "Transcript heuristic selected this as a self-contained clip candidate "
        f"with a clear hook: {opener}."
    )


def _is_duplicate(
    start: float,
    end: float,
    excerpt: str,
    clips: list[ClipPlan],
    overlap_threshold: float,
) -> bool:
    duration = end - start
    for existing in clips:
        overlap = _overlap(start, end, existing.start_s, existing.end_s)
        if overlap < overlap_threshold:
            continue
        existing_duration = existing.end_s - existing.start_s
        same_bounds = abs(start - existing.start_s) < 4.0 and abs(end - existing.end_s) < 4.0
        same_length = abs(duration - existing_duration) < 8.0
        if overlap > 0.94 and same_length:
            return True
        if same_bounds and _text_similarity(excerpt, existing.excerpt) > 0.66:
            return True
    return False


def _text_similarity(a: str, b: str) -> float:
    aw = set(re.findall(r"[a-z0-9']+", a.lower()))
    bw = set(re.findall(r"[a-z0-9']+", b.lower()))
    if not aw or not bw:
        return 0.0
    return len(aw & bw) / len(aw | bw)


def _overlap(a1: float, a2: float, b1: float, b2: float) -> float:
    inter = max(0.0, min(a2, b2) - max(a1, b1))
    shorter = max(1e-6, min(a2 - a1, b2 - b1))
    return inter / shorter
