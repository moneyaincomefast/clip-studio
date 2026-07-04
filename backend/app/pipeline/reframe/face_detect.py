"""Face detection via the MediaPipe *tasks* API (legacy `mp.solutions` was
removed in mediapipe ≥0.10.20).

Shared by the reframe tracker and the thumbnail generator. The BlazeFace
model (~230 KB, non-gated) is fetched automatically if missing so a fresh
install never needs manual steps.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

MODEL_FILENAME = "blaze_face_short_range.tflite"
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_detector/"
    "blaze_face_short_range/float16/latest/blaze_face_short_range.tflite"
)


@dataclass
class FaceBox:
    """Detected face in pixel coordinates."""

    cx: float
    cy: float
    width: float
    height: float

    @property
    def area(self) -> float:
        return self.width * self.height


def ensure_model() -> Path:
    path = get_settings().models_dir / MODEL_FILENAME
    if not path.exists() or path.stat().st_size == 0:
        import httpx

        logger.info("downloading_face_model", url=MODEL_URL)
        path.parent.mkdir(parents=True, exist_ok=True)
        response = httpx.get(MODEL_URL, follow_redirects=True, timeout=120)
        response.raise_for_status()
        path.write_bytes(response.content)
    return path


class FaceDetector:
    """Thin wrapper: RGB numpy frame in → list[FaceBox] out."""

    def __init__(self, min_confidence: float = 0.5) -> None:
        import mediapipe as mp
        from mediapipe.tasks.python import vision
        from mediapipe.tasks.python.core.base_options import BaseOptions

        self._mp = mp
        options = vision.FaceDetectorOptions(
            base_options=BaseOptions(model_asset_path=str(ensure_model())),
            min_detection_confidence=min_confidence,
        )
        self._detector = vision.FaceDetector.create_from_options(options)

    def detect(self, rgb_frame: np.ndarray) -> list[FaceBox]:
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb_frame)
        result = self._detector.detect(image)
        boxes: list[FaceBox] = []
        for det in result.detections:
            b = det.bounding_box  # pixel coordinates
            boxes.append(
                FaceBox(
                    cx=b.origin_x + b.width / 2,
                    cy=b.origin_y + b.height / 2,
                    width=float(b.width),
                    height=float(b.height),
                )
            )
        return boxes

    def close(self) -> None:
        self._detector.close()
