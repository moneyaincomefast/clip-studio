"""Thumbnail generation: pick strong frames, enhance, overlay hook text."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.logging import get_logger
from app.pipeline.media_utils import extract_frame

logger = get_logger(__name__)

OUT_W, OUT_H = 1080, 1920

STYLES = ["bold", "minimal", "gradient"]


@dataclass
class ThumbnailCandidate:
    at_s: float
    sharpness: float
    face_area: float

    @property
    def score(self) -> float:
        return self.sharpness / 1000.0 + self.face_area * 5.0


def pick_frames(video: Path, start: float, end: float, count: int = 3) -> list[float]:
    """Score sampled frames by sharpness + face presence; return timestamps."""
    import cv2

    from app.pipeline.reframe.face_detect import FaceDetector

    cap = cv2.VideoCapture(str(video))
    detector = FaceDetector()
    candidates: list[ThumbnailCandidate] = []
    duration = max(end - start, 0.5)
    samples = min(24, max(8, int(duration)))
    try:
        for i in range(samples):
            t = start + duration * (i + 0.5) / samples
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            sharpness = cv2.Laplacian(gray, cv2.CV_64F).var()
            faces = detector.detect(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            frame_area = frame.shape[0] * frame.shape[1]
            face_area = max((f.area / frame_area for f in faces), default=0.0)
            candidates.append(ThumbnailCandidate(at_s=t, sharpness=sharpness, face_area=face_area))
    finally:
        cap.release()
        detector.close()

    candidates.sort(key=lambda c: c.score, reverse=True)
    picked: list[float] = []
    for c in candidates:
        if all(abs(c.at_s - p) > duration / (count + 1) for p in picked):
            picked.append(c.at_s)
        if len(picked) >= count:
            break
    return picked or [start + duration / 2]


def render_thumbnail(
    video: Path,
    at_s: float,
    text: str,
    style: str,
    dest: Path,
) -> Path:
    """Extract frame → enhance → 9:16 crop → styled text overlay."""
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageEnhance

    raw = dest.with_suffix(".frame.png")
    extract_frame(video, raw, at_s)

    img = cv2.imread(str(raw))
    raw.unlink(missing_ok=True)
    h, w = img.shape[:2]

    # Contrast enhancement (CLAHE on luminance).
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(lab[:, :, 0])
    img = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

    # Center 9:16 crop and resize.
    crop_w = min(w, int(h * 9 / 16))
    x0 = (w - crop_w) // 2
    img = img[:, x0 : x0 + crop_w]
    img = cv2.resize(img, (OUT_W, OUT_H), interpolation=cv2.INTER_LANCZOS4)

    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    pil = ImageEnhance.Color(pil).enhance(1.15)

    if style == "gradient":
        overlay = Image.new("RGBA", pil.size, (0, 0, 0, 0))
        gradient = np.zeros((OUT_H, OUT_W, 4), dtype=np.uint8)
        for y in range(OUT_H // 2, OUT_H):
            alpha = int(200 * (y - OUT_H / 2) / (OUT_H / 2))
            gradient[y, :] = (0, 0, 0, alpha)
        overlay = Image.fromarray(gradient, "RGBA")
        pil = Image.alpha_composite(pil.convert("RGBA"), overlay).convert("RGB")

    if text:
        draw = ImageDraw.Draw(pil)
        font = _load_font(size=110)
        lines = _wrap(text.upper() if style == "bold" else text, 12)[:3]
        line_h = 130
        y = OUT_H - 260 - line_h * (len(lines) - 1)
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            x = (OUT_W - (bbox[2] - bbox[0])) / 2
            stroke = 10 if style == "bold" else 6
            draw.text(
                (x, y),
                line,
                font=font,
                fill="#FFFFFF",
                stroke_width=stroke,
                stroke_fill="#000000",
            )
            y += line_h

    dest.parent.mkdir(parents=True, exist_ok=True)
    pil.save(dest, quality=92)
    return dest


def _load_font(size: int):
    from PIL import ImageFont

    for path in (
        "/System/Library/Fonts/Supplemental/Arial Black.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _wrap(text: str, per_line: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        if len(current) + len(word) + 1 > per_line and current:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines
