"""Face-tracked 9:16 crop path.

Samples frames from the clip range, detects faces with MediaPipe, picks the
primary subject (largest, most-central, sticky to the previous pick), smooths
the crop center with a One-Euro filter, and resets at PySceneDetect shot
boundaries so the crop never "swims" across cuts. Falls back to center crop
when no faces are found (e.g. screen recordings).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.logging import get_logger
from app.pipeline.ingest.importers import ProgressFn
from app.pipeline.schemas import CropKeyframe, CropPath, ProbeResult

logger = get_logger(__name__)

SAMPLE_FPS = 5.0


@dataclass
class _Detection:
    cx: float  # face center x, source pixels
    area: float


def detect_scene_changes(video: Path, start: float, end: float) -> list[float]:
    """Shot-boundary timestamps (seconds, absolute) inside [start, end]."""
    from scenedetect import ContentDetector, SceneManager, open_video

    video_stream = open_video(str(video))
    manager = SceneManager()
    manager.add_detector(ContentDetector(threshold=27.0))
    video_stream.seek(start)
    manager.detect_scenes(video_stream, end_time=end)
    return [s.get_seconds() for s, _ in manager.get_scene_list() if start < s.get_seconds() < end]


class FaceTracker:
    def build_crop_path(
        self,
        video: Path,
        probe: ProbeResult,
        start: float,
        end: float,
        progress: ProgressFn,
    ) -> CropPath:
        import cv2

        from app.pipeline.reframe.face_detect import FaceDetector

        crop_h = probe.height
        crop_w = int(probe.height * 9 / 16) & ~1  # even for the encoder
        if crop_w >= probe.width:  # source is already narrower than 9:16
            crop_w = probe.width & ~1

        try:
            scene_changes = detect_scene_changes(video, start, end)
        except Exception as exc:  # scene detection is an enhancement, not critical
            logger.warning("scene_detect_failed", error=str(exc)[:200])
            scene_changes = []

        cap = cv2.VideoCapture(str(video))
        detector = FaceDetector()

        from app.pipeline.reframe.smoothing import OneEuroFilter

        smoother = OneEuroFilter()
        keyframes: list[CropKeyframe] = []
        prev_cx: float | None = None
        scene_iter = iter(scene_changes)
        next_scene = next(scene_iter, None)

        duration = end - start
        t = start
        step = 1.0 / SAMPLE_FPS
        default_cx = probe.width / 2

        try:
            while t < end:
                if next_scene is not None and t >= next_scene:
                    smoother.reset()
                    prev_cx = None
                    next_scene = next(scene_iter, None)

                cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
                ok, frame = cap.read()
                if not ok:
                    break
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                faces = detector.detect(rgb)

                cx = self._pick_subject(faces, probe, prev_cx)
                if cx is None:
                    cx = prev_cx if prev_cx is not None else default_cx
                prev_cx = cx

                smoothed = smoother(t, cx)
                half = crop_w / 2
                clamped = min(max(smoothed, half), probe.width - half)
                keyframes.append(CropKeyframe(t=round(t - start, 3), cx=round(clamped, 1)))

                progress(min(0.99, (t - start) / max(duration, 1e-6)), "tracking faces")
                t += step
        finally:
            cap.release()
            detector.close()

        if not keyframes:
            keyframes = [CropKeyframe(t=0.0, cx=default_cx)]
        return CropPath(keyframes=keyframes, crop_w=crop_w, crop_h=crop_h)

    @staticmethod
    def _pick_subject(faces, probe: ProbeResult, prev_cx: float | None) -> float | None:
        if not faces:
            return None
        frame_area = probe.width * probe.height
        best_cx, best_score = None, -1.0
        for face in faces:
            area = face.area / frame_area
            centrality = 1.0 - abs(face.cx - probe.width / 2) / (probe.width / 2)
            stickiness = 0.0
            if prev_cx is not None:
                stickiness = 1.0 - min(1.0, abs(face.cx - prev_cx) / probe.width)
            score = area * 3.0 + centrality * 0.5 + stickiness * 1.0
            if score > best_score:
                best_score, best_cx = score, face.cx
        return best_cx
