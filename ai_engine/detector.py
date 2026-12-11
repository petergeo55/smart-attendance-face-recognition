"""Face detection (OpenCV YuNet). Swappable: anything returning list[Detection] works."""

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ai_engine.config import DETECTION_SCORE, DETECTOR_MODEL


@dataclass
class Detection:
    x: int
    y: int
    w: int
    h: int
    score: float
    raw: np.ndarray  # YuNet row (box + 5 landmarks + score), needed for alignment


class FaceDetector:
    def __init__(self, model_path: Path = DETECTOR_MODEL, score_threshold: float = DETECTION_SCORE,
                 detect_width: int | None = None):
        """detect_width: run YuNet on a copy scaled down to this width (e.g. 640) and scale
        the boxes and landmarks back to the full frame. About 5x less work than 1280 wide
        (61.6 -> 12.5 ms, docs/ROADMAP.md); faces 60 px or wider were all still found."""
        if not Path(model_path).is_file():
            raise FileNotFoundError(
                f"Model not found: {model_path}. Run: python scripts/download_models.py"
            )
        self._detector = cv2.FaceDetectorYN.create(
            str(model_path), "", (320, 320), score_threshold, 0.3, 5000
        )
        self.detect_width = detect_width
        self._size: tuple[int, int] | None = None

    def detect(self, frame: np.ndarray) -> list[Detection]:
        """Return detected faces (in full-frame coordinates), largest first."""
        height, width = frame.shape[:2]
        scale = 1.0
        if self.detect_width and width > self.detect_width:
            scale = width / self.detect_width
            frame = cv2.resize(frame, (self.detect_width, round(height / scale)), interpolation=cv2.INTER_AREA)
            height, width = frame.shape[:2]
        if self._size != (width, height):
            self._detector.setInputSize((width, height))
            self._size = (width, height)
        _, faces = self._detector.detect(frame)
        if faces is None:
            return []
        if scale != 1.0:
            faces = faces.copy()
            faces[:, :14] *= scale  # box and the 5 landmarks; column 14 is the score
        detections = [
            Detection(int(f[0]), int(f[1]), int(f[2]), int(f[3]), float(f[14]), f) for f in faces
        ]
        return sorted(detections, key=lambda d: d.w * d.h, reverse=True)
