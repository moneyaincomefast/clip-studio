"""Animated caption generator → ASS subtitles (burned in by libass).

Words are grouped into short pages; for every word interval one Dialogue
event renders the whole page with the active word highlighted and popped
(`\\t` scale animation) — the word-by-word style used by Submagic/OpusClip.
"""

from __future__ import annotations

from pathlib import Path

from app.pipeline.captions.themes import CaptionTheme
from app.pipeline.schemas import CaptionWord

DEFAULT_CANVAS = (1080, 1920)
# Theme font sizes and margins are authored against this height; the ASS
# coordinate space keeps it fixed and follows the canvas aspect in width,
# so captions are never stretched and look identical across ratios.
REFERENCE_HEIGHT = 1920


def play_res(canvas: tuple[int, int]) -> tuple[int, int]:
    width, height = canvas
    return round(REFERENCE_HEIGHT * width / height / 2) * 2, REFERENCE_HEIGHT


_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {x}
PlayResY: {y}
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{size},{text},{highlight},{outline},&H96000000,-1,0,0,0,100,100,0,0,1,{ow},{shadow},2,60,60,{margin_v},1
Style: Speaker,{font},{speaker_size},{highlight},{highlight},{outline},&H96000000,-1,0,0,0,100,100,0,0,1,{speaker_ow},0,2,60,60,{speaker_margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ass_color(hex_color: str) -> str:
    """#RRGGBB → &H00BBGGRR (ASS is BGR)."""
    value = hex_color.lstrip("#")
    r, g, b = value[0:2], value[2:4], value[4:6]
    return f"&H00{b}{g}{r}".upper()


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int(seconds % 3600 // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def group_words(words: list[CaptionWord], max_per_line: int) -> list[list[CaptionWord]]:
    """Pages of up to max_per_line words; breaks early on sentence punctuation
    and on gaps > 1s so pages follow natural phrasing."""
    pages: list[list[CaptionWord]] = []
    current: list[CaptionWord] = []
    for word in words:
        if current and (word.s - current[-1].e > 1.0):
            pages.append(current)
            current = []
        current.append(word)
        if len(current) >= max_per_line or word.w.rstrip().endswith((".", "!", "?", ",")):
            pages.append(current)
            current = []
    if current:
        pages.append(current)
    return [p for p in pages if p]


def build_ass(
    words: list[CaptionWord],
    theme: CaptionTheme,
    *,
    total_duration: float,
    canvas: tuple[int, int] = DEFAULT_CANVAS,
) -> str:
    play_x, play_y = play_res(canvas)
    margin_v = int(play_y * (1.0 - theme.vertical_position))
    header = _HEADER.format(
        x=play_x,
        y=play_y,
        font=theme.font,
        size=theme.font_size,
        text=_ass_color(theme.text_color),
        highlight=_ass_color(theme.highlight_color),
        outline=_ass_color(theme.outline_color),
        ow=theme.outline_width,
        shadow=theme.shadow,
        margin_v=margin_v,
        speaker_size=max(30, theme.font_size // 2),
        speaker_ow=max(1, theme.outline_width // 2),
        speaker_margin_v=margin_v + theme.font_size + 30,
    )

    events: list[str] = []
    highlight = _ass_color(theme.highlight_color)
    pop = theme.pop_scale
    pop_in_ms = 70

    for page in group_words(words, theme.max_words_per_line):
        page_start, page_end = page[0].s, page[-1].e
        if theme.speaker_labels and page[0].speaker:
            events.append(
                f"Dialogue: 1,{_ts(page_start)},{_ts(min(page_end, total_duration))},Speaker,,0,0,0,,"
                f"{_escape(page[0].speaker)}"
            )
        for i, active in enumerate(page):
            start = active.s
            end = page[i + 1].s if i + 1 < len(page) else min(page_end, total_duration)
            if end - start <= 0.01:
                end = start + 0.05
            parts: list[str] = []
            for j, word in enumerate(page):
                token = _escape(word.w.strip())
                if theme.uppercase:
                    token = token.upper()
                if j == i:
                    parts.append(
                        f"{{\\c{highlight}\\fscx{pop}\\fscy{pop}"
                        f"\\t(0,{pop_in_ms},\\fscx100\\fscy100)}}{token}{{\\r}}"
                    )
                else:
                    parts.append(token)
            events.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Caption,,0,0,0,,{' '.join(parts)}")

    return header + "\n".join(events) + "\n"


def write_ass(
    words: list[CaptionWord],
    theme: CaptionTheme,
    dest: Path,
    *,
    total_duration: float,
    canvas: tuple[int, int] = DEFAULT_CANVAS,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        build_ass(words, theme, total_duration=total_duration, canvas=canvas), encoding="utf-8"
    )
    return dest
