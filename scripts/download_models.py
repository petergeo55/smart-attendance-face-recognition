"""Download the two face models into ai_engine/models/ and verify their SHA-256.

    python scripts/download_models.py

Models (OpenCV Zoo, Apache-2.0 license):
  - YuNet  face detector   (about 0.2 MB)
  - SFace  face recognizer (about 37 MB)
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parents[1] / "ai_engine" / "models"
BASE = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"

MODELS = {
    "face_detection_yunet_2023mar.onnx": (
        f"{BASE}/face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    "face_recognition_sface_2021dec.onnx": (
        f"{BASE}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    for name, (url, expected) in MODELS.items():
        target = MODELS_DIR / name
        if target.is_file() and sha256(target) == expected:
            print(f"OK (already downloaded): {name}")
            continue
        print(f"Downloading {name} ...")
        try:
            urllib.request.urlretrieve(url, target)
        except OSError as error:
            print(f"ERROR: download failed ({error}). Check your internet connection.")
            return 1
        if sha256(target) != expected:
            target.unlink(missing_ok=True)
            print(f"ERROR: {name} failed the integrity check and was deleted. Try again.")
            return 1
        print(f"OK: {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
