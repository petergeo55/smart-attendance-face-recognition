"""Face embedding (OpenCV SFace, 128-d). Swappable: anything with embed() works."""

from pathlib import Path

import cv2
import numpy as np

from ai_engine.config import RECOGNIZER_MODEL
from ai_engine.detector import Detection


class FaceEmbedder:
    dimension = 128

    def __init__(self, model_path: Path = RECOGNIZER_MODEL):
        if not Path(model_path).is_file():
            raise FileNotFoundError(
                f"Model not found: {model_path}. Run: python scripts/download_models.py"
            )
        self._recognizer = cv2.FaceRecognizerSF.create(str(model_path), "")

    def embed(self, frame: np.ndarray, detection: Detection) -> np.ndarray:
        """Align the face, then return a unit-length float32 vector."""
        aligned = self._recognizer.alignCrop(frame, detection.raw)
        vector = self._recognizer.feature(aligned).astype(np.float32).reshape(-1)
        norm = float(np.linalg.norm(vector))
        return vector / norm if norm > 0 else vector
