"""Caption theme registry, loaded from config/caption-themes/*.json."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

from app.config import PROJECT_ROOT

THEMES_DIR = PROJECT_ROOT / "config" / "caption-themes"
DEFAULT_THEME = "bold-pop"


class CaptionTheme(BaseModel):
    name: str
    font: str = "Arial Black"
    font_size: int = 96
    text_color: str = "#FFFFFF"
    highlight_color: str = "#FFD400"
    outline_color: str = "#000000"
    outline_width: int = 5
    shadow: int = 1
    uppercase: bool = True
    max_words_per_line: int = Field(default=3, ge=1, le=8)
    pop_scale: int = Field(default=116, ge=100, le=160)
    vertical_position: float = Field(default=0.72, ge=0.1, le=0.95)
    speaker_labels: bool = False


@lru_cache
def load_themes() -> dict[str, CaptionTheme]:
    themes: dict[str, CaptionTheme] = {}
    if THEMES_DIR.exists():
        for path in sorted(THEMES_DIR.glob("*.json")):
            theme = CaptionTheme.model_validate(json.loads(path.read_text()))
            themes[theme.name] = theme
    if not themes:
        themes[DEFAULT_THEME] = CaptionTheme(name=DEFAULT_THEME)
    return themes


def get_theme(name: str) -> CaptionTheme:
    themes = load_themes()
    return themes.get(name) or themes.get(DEFAULT_THEME) or next(iter(themes.values()))


def theme_from_file(path: Path) -> CaptionTheme:
    return CaptionTheme.model_validate(json.loads(path.read_text()))
