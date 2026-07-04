"""B-roll: match locally stored stock footage/images to transcript concepts.

The library is just files the user drops into data/broll-library/ — filenames
(and optional sidecar .txt descriptions) are the index. The LLM tags the
clip's transcript with visual concepts; keyword overlap picks assets. Inserts
are conservative: never during the hook, at most one per 10s, ≤2.5s each.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from app.config import get_settings
from app.core.logging import get_logger
from app.pipeline.analyze.llm import OllamaClient
from app.pipeline.schemas import BrollInsert

logger = get_logger(__name__)

ASSET_EXTENSIONS = {".jpg", ".jpeg", ".png", ".mp4", ".mov"}
HOOK_PROTECT_S = 4.0
MIN_SPACING_S = 10.0
INSERT_DURATION_S = 2.2


class _Concept(BaseModel):
    t: float
    concept: str
    keywords: list[str]


class _ConceptList(BaseModel):
    concepts: list[_Concept]


def index_library() -> dict[Path, set[str]]:
    library = get_settings().resolve_data_dir() / "broll-library"
    index: dict[Path, set[str]] = {}
    if not library.exists():
        return index
    for path in library.rglob("*"):
        if path.suffix.lower() not in ASSET_EXTENSIONS:
            continue
        words = set(path.stem.lower().replace("-", " ").replace("_", " ").split())
        sidecar = path.with_suffix(".txt")
        if sidecar.exists():
            words |= set(sidecar.read_text().lower().split())
        index[path] = words
    return index


def suggest_broll(
    excerpt: str,
    clip_duration: float,
    llm: OllamaClient | None = None,
) -> list[BrollInsert]:
    index = index_library()
    if not index:
        return []

    client = llm or OllamaClient()
    result = client.generate_structured(
        _ConceptList,
        system="You tag video transcripts with concrete visual concepts for B-roll cutaways.",
        prompt=(
            "For this clip transcript, list up to 4 moments (t = seconds from clip start) "
            "where a visual cutaway would clarify or enhance the content. Each gets a short "
            "concept and 3-6 lowercase keywords. Only suggest moments where a visual truly "
            f"helps.\n\nTRANSCRIPT (duration {clip_duration:.0f}s):\n{excerpt[:1500]}"
        ),
        temperature=0.3,
    )

    inserts: list[BrollInsert] = []
    last_t = -MIN_SPACING_S
    for concept in sorted(result.concepts, key=lambda c: c.t):
        if concept.t < HOOK_PROTECT_S or concept.t > clip_duration - INSERT_DURATION_S:
            continue
        if concept.t - last_t < MIN_SPACING_S:
            continue
        best, best_score = None, 0
        for path, words in index.items():
            score = len(words & {k.lower() for k in concept.keywords})
            if score > best_score:
                best, best_score = path, score
        if best is None or best_score < 2:  # require a real keyword match
            continue
        inserts.append(
            BrollInsert(
                t=round(concept.t, 2),
                dur=INSERT_DURATION_S,
                asset_path=str(best),
                concept=concept.concept,
            )
        )
        last_t = concept.t
    logger.info("broll_suggested", count=len(inserts))
    return inserts
