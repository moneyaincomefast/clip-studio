"""Render composer: one ffmpeg invocation per clip.

Framing model: the source video is fitted whole into the selected canvas
(9:16, 1:1, or 16:9) and the empty space is filled by the chosen background —
"blur" (a blurred, darkened copy of the video) or "black".

Pipeline (video): EDL trims → concat (jump cuts) → fit into canvas over the
background → optional zoom pulses → optional B-roll overlays → optional
burned-in ASS captions → H.264 (VideoToolbox hardware encoder by default).

Pipeline (audio): EDL atrims → concat → optional denoise (afftdn) → high-pass
→ loudness normalization (EBU R128, -14 LUFS) → AAC.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from app.pipeline.media_utils import ffmpeg_escape_path, run_ffmpeg
from app.pipeline.schemas import BrollInsert, EditPlan, ZoomEvent

# Canvas sizes per aspect ratio (width, height).
CANVASES: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
}
DEFAULT_RATIO = "9:16"


@dataclass
class RenderSpec:
    source: Path
    output: Path
    edit_plan: EditPlan
    ass_file: Path | None = None
    zooms: list[ZoomEvent] = field(default_factory=list)
    broll: list[BrollInsert] = field(default_factory=list)
    enhance_audio: bool = True
    aspect_ratio: str = DEFAULT_RATIO  # "9:16" | "1:1" | "16:9"
    # Source pixel dimensions when known. Lets the composer skip the
    # background entirely when the source already fills the canvas
    # (vertical source → 9:16, widescreen → 16:9): no blur, no overlay,
    # no quality loss. None falls back to the background path.
    source_size: tuple[int, int] | None = None
    background: str = "blur"  # "blur" | "black"
    background_blur: int = 50  # 0-100; 50 preserves the previous sigma=28 look
    audio_cleanup: str = "standard"  # "off" | "light" | "standard" | "strong" | "voice"
    # VideoToolbox (Apple hardware encoder) is ~10x faster than libx264 on
    # this machine; quality at 10 Mbps is fine for social video.
    hardware_encode: bool = True
    crf: int = 18
    preset: str = "medium"

    @property
    def canvas(self) -> tuple[int, int]:
        return CANVASES.get(self.aspect_ratio, CANVASES[DEFAULT_RATIO])


def background_blur_sigma(value: int) -> float:
    """Map a 0-100 UI slider to ffmpeg gblur sigma.

    The previous hard-coded visual strength was sigma=28; value 50 maps there.
    """
    clamped = min(100, max(0, int(value)))
    if clamped == 0:
        return 0.0
    return round(4.0 + clamped * 0.48, 2)


def _rnnoise_model() -> Path | None:
    from app.config import get_settings

    path = get_settings().models_dir / "rnnoise-bd.rnnn"
    return path if path.exists() else None


def audio_cleanup_filters(level: str, enhance_audio: bool = True) -> list[str]:
    """Voice-focused cleanup levels using stock ffmpeg filters."""
    if not enhance_audio or level == "off":
        return []
    if level == "voice":
        # Dialogue isolation: RNN speech denoiser (rnnoise) removes non-speech
        # sounds; band-limit and a mop-up denoise catch what it misses.
        model = _rnnoise_model()
        rnn = [f"arnndn=m='{ffmpeg_escape_path(model)}':mix=1"] if model else []
        return [
            "aresample=48000",  # arnndn requires 48 kHz input
            "highpass=f=90",
            *rnn,
            "lowpass=f=10000",
            f"afftdn=nr={10 if model else 24}:nf={-28 if model else -36}",
            "loudnorm=I=-14:TP=-1.5:LRA=9",
            "alimiter=limit=0.92",
        ]
    if level == "light":
        return [
            "highpass=f=65",
            "afftdn=nr=8:nf=-24",
            "loudnorm=I=-14:TP=-1.5:LRA=11",
            "alimiter=limit=0.94",
        ]
    if level == "strong":
        return [
            "highpass=f=80",
            "lowpass=f=12000",
            "afftdn=nr=18:nf=-32",
            "loudnorm=I=-14:TP=-1.5:LRA=9",
            "alimiter=limit=0.90",
        ]
    return [
        "highpass=f=70",
        "afftdn=nr=12:nf=-28",
        "loudnorm=I=-14:TP=-1.5:LRA=11",
        "alimiter=limit=0.92",
    ]


def zoom_expression(zooms: list[ZoomEvent]) -> str:
    """zoompan z-expression: smooth sine pulses at each zoom event."""
    if not zooms:
        return "1"
    terms = [
        f"({z.factor - 1:.3f})*sin({math.pi:.6f}*clip((it-{z.t:.3f})/{z.dur:.3f},0,1))"
        for z in zooms
    ]
    return "1+" + "+".join(terms)


def fitted_size(src_w: int, src_h: int, out_w: int, out_h: int) -> tuple[int, int]:
    """Dimensions after scale=…:force_original_aspect_ratio=decrease
    :force_divisible_by=2 — used to detect when the source fills the canvas."""
    scale = min(out_w / src_w, out_h / src_h)
    return int(src_w * scale) // 2 * 2, int(src_h * scale) // 2 * 2


def source_fills_canvas(spec: RenderSpec) -> bool:
    if spec.source_size is None:
        return False
    src_w, src_h = spec.source_size
    if src_w <= 0 or src_h <= 0:
        return False
    return fitted_size(src_w, src_h, *spec.canvas) == spec.canvas


def input_window(plan: EditPlan) -> tuple[float, float]:
    """(seek start, duration) covering all keep-segments of the source.

    Passed as `-ss/-t` *input* options so ffmpeg seeks instead of decoding
    the whole file from 0:00 — render time then scales with clip length,
    not with the clip's position inside a multi-hour source.
    """
    if not plan.keep:
        return 0.0, 0.0
    start = max(0.0, min(seg.s for seg in plan.keep))
    end = max(seg.e for seg in plan.keep)
    return start, end - start


def build_filtergraph(spec: RenderSpec) -> str:
    keep = spec.edit_plan.keep
    out_w, out_h = spec.canvas
    origin, _ = input_window(spec.edit_plan)
    parts: list[str] = []

    # EDL: trim each keep-segment, then concat (jump cuts). Times are
    # rebased to the input seek point (see input_window).
    for i, seg in enumerate(keep):
        s, e = seg.s - origin, seg.e - origin
        parts.append(f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]")
        parts.append(f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS[a{i}]")
    streams = "".join(f"[v{i}][a{i}]" for i in range(len(keep)))
    parts.append(f"{streams}concat=n={len(keep)}:v=1:a=1[vcat][acat]")

    # Fit the whole frame into the canvas over the chosen background.
    fit = (
        f"scale={out_w}:{out_h}:force_original_aspect_ratio=decrease"
        f":force_divisible_by=2:flags=lanczos,setsar=1"
    )
    if source_fills_canvas(spec):
        # Source aspect matches the canvas: plain scale, no background work.
        parts.append(f"[vcat]scale={out_w}:{out_h}:flags=lanczos,setsar=1[vframed]")
    elif spec.background == "blur":
        blur_sigma = background_blur_sigma(spec.background_blur)
        if blur_sigma > 0:
            # Blur at quarter resolution (sigma scaled to match), then
            # upscale: visually identical for a darkened background and
            # ~2x faster end-to-end than full-res gblur.
            bw, bh = out_w // 4, out_h // 4
            bg_filters = [
                f"scale={bw}:{bh}:force_original_aspect_ratio=increase",
                f"crop={bw}:{bh}",
                f"gblur=sigma={blur_sigma / 4:g}",
                f"scale={out_w}:{out_h}:flags=bilinear",
            ]
        else:
            bg_filters = [
                f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase",
                f"crop={out_w}:{out_h}",
            ]
        bg_filters.extend(["eq=brightness=-0.06:saturation=0.85", "setsar=1"])
        parts.append("[vcat]split=2[bgsrc][fgsrc]")
        parts.append(f"[bgsrc]{','.join(bg_filters)}[bg]")
        parts.append(f"[fgsrc]{fit}[fg]")
        parts.append("[bg][fg]overlay=(W-w)/2:(H-h)/2[vframed]")
    else:  # black background
        parts.append(f"[vcat]{fit},pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:color=black[vframed]")

    if spec.zooms:
        post = (
            f"zoompan=z='{zoom_expression(spec.zooms)}'"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d=1:s={out_w}x{out_h}:fps=30"
        )
    else:
        post = "fps=30"
    parts.append(f"[vframed]{post}[vmain]")
    last_v = "vmain"

    # B-roll overlays (image cutaways).
    for i, ins in enumerate(spec.broll):
        parts.append(
            f"movie='{ffmpeg_escape_path(ins.asset_path)}',"
            f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},setpts=PTS+{ins.t:.3f}/TB[b{i}]"
        )
        parts.append(
            f"[{last_v}][b{i}]overlay=enable='between(t,{ins.t:.3f},{ins.t + ins.dur:.3f})'"
            f":x=0:y=0[vb{i}]"
        )
        last_v = f"vb{i}"

    # Captions burned in via libass.
    if spec.ass_file is not None:
        parts.append(f"[{last_v}]subtitles='{ffmpeg_escape_path(spec.ass_file)}'[vout]")
    else:
        parts.append(f"[{last_v}]null[vout]")

    # Audio enhancement chain.
    af = audio_cleanup_filters(spec.audio_cleanup, spec.enhance_audio)
    af.append("aformat=sample_rates=48000:channel_layouts=stereo")
    parts.append(f"[acat]{','.join(af)}[aout]")

    return ";".join(parts)


def render_clip(spec: RenderSpec, work_dir: Path) -> Path:
    filtergraph = build_filtergraph(spec)
    graph_file = work_dir / "filtergraph.txt"
    graph_file.parent.mkdir(parents=True, exist_ok=True)
    graph_file.write_text(filtergraph)

    if spec.hardware_encode:
        video_args = ["-c:v", "h264_videotoolbox", "-b:v", "10M", "-allow_sw", "1"]
    else:
        video_args = ["-c:v", "libx264", "-preset", spec.preset, "-crf", str(spec.crf)]

    seek, duration = input_window(spec.edit_plan)
    input_args = ["-ss", f"{seek:.3f}", "-t", f"{duration:.3f}"] if duration > 0 else []

    spec.output.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(
        [
            *input_args,
            "-i",
            str(spec.source),
            "-filter_complex_script",
            str(graph_file),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            *video_args,
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(spec.output),
        ]
    )
    return spec.output
