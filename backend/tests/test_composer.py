from __future__ import annotations

from pathlib import Path

from app.pipeline.export.composer import (
    CANVASES,
    RenderSpec,
    audio_cleanup_filters,
    background_blur_sigma,
    build_filtergraph,
    input_window,
    zoom_expression,
)
from app.pipeline.schemas import EditPlan, SpeechRegion, ZoomEvent


def _spec(**kwargs) -> RenderSpec:
    plan = EditPlan(keep=[SpeechRegion(s=10.0, e=12.0), SpeechRegion(s=14.0, e=16.0)])
    defaults = dict(
        source=Path("/tmp/in.mp4"),
        output=Path("/tmp/out.mp4"),
        edit_plan=plan,
    )
    defaults.update(kwargs)
    return RenderSpec(**defaults)


def test_filtergraph_trims_rebased_to_seek_origin() -> None:
    # The input is seeked to the first keep-segment (-ss 10), so filter
    # times are relative to it: [10,12]→[0,2] and [14,16]→[4,6].
    graph = build_filtergraph(_spec())
    assert "trim=start=0.000:end=2.000" in graph
    assert "atrim=start=4.000:end=6.000" in graph
    assert "concat=n=2:v=1:a=1" in graph
    assert "[vout]" in graph and "[aout]" in graph


def test_input_window_covers_keep_segments() -> None:
    plan = EditPlan(keep=[SpeechRegion(s=3600.0, e=3610.0), SpeechRegion(s=3620.0, e=3630.0)])
    assert input_window(plan) == (3600.0, 30.0)
    assert input_window(EditPlan(keep=[])) == (0.0, 0.0)


def test_blur_background_default() -> None:
    graph = build_filtergraph(_spec())
    # Blurred, darkened cover fill, blurred at quarter resolution…
    assert "split=2[bgsrc][fgsrc]" in graph
    assert "scale=270:480:force_original_aspect_ratio=increase" in graph
    assert "crop=270:480" in graph
    assert "gblur=sigma=7" in graph
    assert "scale=1080:1920:flags=bilinear" in graph
    # …with the whole frame fitted and centered on top.
    assert "force_original_aspect_ratio=decrease" in graph
    assert "overlay=(W-w)/2:(H-h)/2" in graph


def test_background_blur_strength_changes_filtergraph() -> None:
    low = build_filtergraph(_spec(background_blur=10))
    high = build_filtergraph(_spec(background_blur=100))
    assert background_blur_sigma(50) == 28
    assert "gblur=sigma=2.2" in low  # sigma 8.8 at quarter resolution
    assert "gblur=sigma=13" in high  # sigma 52 at quarter resolution


def test_blur_zero_keeps_full_resolution_background() -> None:
    graph = build_filtergraph(_spec(background_blur=0))
    assert "gblur" not in graph
    assert "scale=1080:1920:force_original_aspect_ratio=increase" in graph


def test_black_background() -> None:
    graph = build_filtergraph(_spec(background="black"))
    assert "gblur" not in graph and "split" not in graph
    assert "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black" in graph


def test_canvas_per_aspect_ratio() -> None:
    assert CANVASES == {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}
    for ratio, (w, h) in CANVASES.items():
        graph = build_filtergraph(_spec(aspect_ratio=ratio, background="black"))
        assert f"pad={w}:{h}:" in graph
    # Unknown ratios fall back to 9:16 rather than crashing mid-render.
    assert _spec(aspect_ratio="4:3").canvas == (1080, 1920)


def test_filtergraph_audio_chain_toggles() -> None:
    on = build_filtergraph(_spec(enhance_audio=True))
    off = build_filtergraph(_spec(enhance_audio=False))
    assert "loudnorm=I=-14" in on and "afftdn" in on and "alimiter" in on
    assert "loudnorm" not in off


def test_audio_cleanup_levels_change_filtergraph() -> None:
    light = build_filtergraph(_spec(audio_cleanup="light"))
    strong = build_filtergraph(_spec(audio_cleanup="strong"))
    assert "afftdn=nr=8" in light
    assert "afftdn=nr=18" in strong
    assert "lowpass=f=12000" in strong
    assert audio_cleanup_filters("off") == []


def test_voice_cleanup_isolates_dialogue(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.pipeline.export.composer._rnnoise_model",
        lambda: Path("/models/rnnoise-bd.rnnn"),
    )
    graph = build_filtergraph(_spec(audio_cleanup="voice"))
    assert "aresample=48000" in graph
    assert "arnndn=m='/models/rnnoise-bd.rnnn':mix=1" in graph
    assert "loudnorm=I=-14" in graph

    # Without the model file the chain degrades to aggressive spectral denoise.
    monkeypatch.setattr("app.pipeline.export.composer._rnnoise_model", lambda: None)
    fallback = build_filtergraph(_spec(audio_cleanup="voice"))
    assert "arnndn" not in fallback
    assert "afftdn=nr=24" in fallback


def test_zoom_expression_pulses() -> None:
    expr = zoom_expression([ZoomEvent(t=2.0, dur=1.5, factor=1.08)])
    assert expr.startswith("1+")
    assert "(it-2.000)/1.500" in expr
    assert zoom_expression([]) == "1"
    graph = build_filtergraph(_spec(zooms=[ZoomEvent(t=1.0, dur=1.0, factor=1.08)]))
    assert "zoompan" in graph and "s=1080x1920" in graph


def test_source_filling_canvas_skips_background() -> None:
    # Widescreen source into a 16:9 canvas: plain scale, no blur/overlay.
    graph = build_filtergraph(_spec(source_size=(1920, 1080), aspect_ratio="16:9"))
    assert "split" not in graph and "gblur" not in graph and "overlay" not in graph
    assert "scale=1920:1080:flags=lanczos" in graph
    # 4K widescreen also fills 16:9 after downscaling.
    graph4k = build_filtergraph(_spec(source_size=(3840, 2160), aspect_ratio="16:9"))
    assert "split" not in graph4k


def test_vertical_source_into_vertical_canvas_skips_blur() -> None:
    graph = build_filtergraph(_spec(source_size=(1080, 1920)))
    assert "split" not in graph
    assert "scale=1080:1920:flags=lanczos" in graph


def test_mismatched_or_unknown_source_keeps_blur_background() -> None:
    # Widescreen into the default 9:16 canvas → blurred fill.
    assert "split=2[bgsrc][fgsrc]" in build_filtergraph(_spec(source_size=(1920, 1080)))
    # Unknown source size → safe blur path.
    assert "split=2[bgsrc][fgsrc]" in build_filtergraph(_spec())
