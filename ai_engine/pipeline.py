"""Frame in, recognized faces out. Also draws the Name (ID) labels."""

from dataclasses import dataclass

import cv2
import numpy as np

from ai_engine.config import MATCH_COSINE
from ai_engine.detector import Detection, FaceDetector
from ai_engine.embedder import FaceEmbedder
from ai_engine.gallery import Gallery, Match, display_label

GREEN = (0, 200, 0)
RED = (0, 0, 220)
WHITE = (255, 255, 255)


@dataclass
class FaceResult:
    detection: Detection
    best: Match | None  # closest student, even if the score is too low
    accepted: bool  # True when the score reached the threshold


class FaceRecognitionPipeline:
    def __init__(
        self,
        detector: FaceDetector,
        embedder: FaceEmbedder,
        gallery: Gallery,
        threshold: float = MATCH_COSINE,
    ) -> None:
        self.detector = detector
        self.embedder = embedder
        self.gallery = gallery
        self.threshold = threshold

    def process(self, frame: np.ndarray) -> list[FaceResult]:
        results = []
        for detection in self.detector.detect(frame):
            best = self.gallery.best_match(self.embedder.embed(frame, detection))
            accepted = best is not None and best.similarity >= self.threshold
            results.append(FaceResult(detection, best, accepted))
        return results


def draw_results(frame: np.ndarray, results: list[FaceResult]) -> np.ndarray:
    """Draw a box and label on each face (in place) and return the frame."""
    for r in results:
        d = r.detection
        color = GREEN if r.accepted else RED
        if r.accepted:
            label = display_label(r.best.name, r.best.code)
        else:
            label = "Unknown"
        score = f" {r.best.similarity:.2f}" if r.best is not None else ""
        cv2.rectangle(frame, (d.x, d.y), (d.x + d.w, d.y + d.h), color, 2)

        text = label + score
        (tw, th), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
        top = max(d.y - th - baseline - 6, 0)
        cv2.rectangle(frame, (d.x, top), (d.x + tw + 8, top + th + baseline + 6), color, -1)
        cv2.putText(frame, text, (d.x + 4, top + th + 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6, WHITE, 2)
    return frame
