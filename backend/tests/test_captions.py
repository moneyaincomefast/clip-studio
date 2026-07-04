from __future__ import annotations

from app.pipeline.captions.ass_writer import _ass_color, build_ass, group_words
from app.pipeline.captions.themes import CaptionTheme, get_theme, load_themes
from app.pipeline.schemas import CaptionWord


def _words() -> list[CaptionWord]:
    return [
        CaptionWord(w="This", s=0.0, e=0.3),
        CaptionWord(w="is", s=0.35, e=0.5),
        CaptionWord(w="huge.", s=0.55, e=1.0),
        CaptionWord(w="Next", s=2.5, e=2.8, speaker="S2"),
        CaptionWord(w="topic", s=2.9, e=3.3, speaker="S2"),
    ]


def test_themes_load_from_config() -> None:
    themes = load_themes()
    assert "bold-pop" in themes
    assert get_theme("does-not-exist").name == "bold-pop"  # fallback


def test_ass_color_is_bgr() -> None:
    assert _ass_color("#FF8800") == "&H000088FF"


def test_group_words_breaks_on_punctuation_and_gaps() -> None:
    pages = group_words(_words(), max_per_line=4)
    # "huge." ends a page; the 1.5s gap starts a new one.
    assert [len(p) for p in pages] == [3, 2]


def test_build_ass_structure() -> None:
    theme = get_theme("bold-pop")
    ass = build_ass(_words(), theme, total_duration=4.0)
    assert "[Script Info]" in ass
    assert "PlayResX: 1080" in ass
    # One dialogue event per word (active-word highlight animation).
    assert ass.count("Dialogue: 0,") == 5
    assert "\\fscx116" in ass  # pop scale from theme
    assert "THIS" in ass  # uppercase theme


def test_speaker_labels_rendered_when_enabled() -> None:
    theme = CaptionTheme(name="t", speaker_labels=True, uppercase=False)
    ass = build_ass(_words(), theme, total_duration=4.0)
    assert "Dialogue: 1," in ass  # speaker layer
    assert "S2" in ass


def test_word_timing_never_zero_duration() -> None:
    words = [CaptionWord(w="fast", s=1.0, e=1.0), CaptionWord(w="next", s=1.0, e=1.4)]
    ass = build_ass(words, get_theme("bold-pop"), total_duration=2.0)
    assert "0:00:01.00,0:00:01.00" not in ass


def test_playres_follows_canvas_aspect() -> None:
    theme = get_theme("bold-pop")
    wide = build_ass(_words(), theme, total_duration=4.0, canvas=(1920, 1080))
    assert "PlayResX: 3414" in wide  # 16:9 at reference height 1920
    assert "PlayResY: 1920" in wide
    square = build_ass(_words(), theme, total_duration=4.0, canvas=(1080, 1080))
    assert "PlayResX: 1920" in square
    # Default canvas keeps the original vertical coordinate space.
    assert "PlayResX: 1080" in build_ass(_words(), theme, total_duration=4.0)
