"""Per-platform metadata via one structured LLM pass per clip."""

from __future__ import annotations

from app.pipeline.analyze.llm import OllamaClient
from app.pipeline.schemas import PlatformMetadata

_SYSTEM = """You are a social media growth expert who writes high-performing titles,
captions, and hashtags for short-form video across YouTube Shorts, TikTok, Instagram,
LinkedIn, and X. You write natural, punchy copy — never clickbait that misrepresents."""

_PROMPT = """Write platform-ready metadata for this short vertical clip.

CLIP TRANSCRIPT:
{excerpt}

WHY IT WAS SELECTED: {rationale}
CATEGORY: {category}

Requirements:
- youtube_title: ≤90 chars, curiosity-driven.
- tiktok_title: ≤100 chars, casual, may include 1-2 emoji.
- instagram_caption: 1-3 sentences + a line break feel, engaging.
- linkedin_caption: professional tone, 2-3 sentences, insight-led.
- x_post: ≤240 chars.
- seo_description: 2-3 sentences with searchable keywords.
- hashtags: 8-12, no '#' duplicates, mix broad + niche, without spaces.
- thumbnail_text: ≤6 words, punchy.
- suggested_upload_times: 3 entries like "Tuesday 18:00 local"."""


def generate_metadata(
    excerpt: str, rationale: str, category: str, llm: OllamaClient | None = None
) -> PlatformMetadata:
    client = llm or OllamaClient()
    meta = client.generate_structured(
        PlatformMetadata,
        system=_SYSTEM,
        prompt=_PROMPT.format(excerpt=excerpt[:2000], rationale=rationale, category=category),
        temperature=0.7,
    )
    meta.hashtags = [h.lstrip("#").strip() for h in meta.hashtags if h.strip()][:12]
    return meta
