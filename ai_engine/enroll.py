"""Register student faces from photos.

Put photos in one folder per student, named by the student ID:

    enrollment/20260001/photo1.jpg
    enrollment/20260001/photo2.jpg
    enrollment/20260002/me.png

Then, from the project root:

    python -m ai_engine.enroll

Names come from scripts/students.csv. The result is saved to ai_engine/data/gallery.npz.
Use 2-5 clear, front-facing photos per student (different lighting helps).
"""

import argparse
import csv
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ai_engine.config import ENROLLMENT_DIR, GALLERY_PATH, STUDENTS_CSV
from ai_engine.detector import FaceDetector
from ai_engine.embedder import FaceEmbedder
from ai_engine.gallery import Gallery

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


@dataclass
class EnrollReport:
    enrolled: dict[str, int] = field(default_factory=dict)  # code -> embeddings added
    warnings: list[str] = field(default_factory=list)
    missing_photos: list[str] = field(default_factory=list)  # students without a folder


def read_students_csv(path: Path) -> dict[str, str]:
    """student_code -> name shown on the camera.

    Uses the optional `name_en` column when it is filled in, because OpenCV's on-screen
    text cannot draw Arabic letters. Falls back to `full_name`.
    """
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        return {
            row["student_code"].strip(): (row.get("name_en") or "").strip() or row["full_name"].strip()
            for row in csv.DictReader(handle)
            if row.get("student_code") and row.get("full_name")
        }


def load_image(path: Path) -> np.ndarray | None:
    """Read an image; works with any characters in the path (cv2.imread does not on Windows)."""
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def enroll_folder(
    photos_dir: Path,
    students: dict[str, str],
    detector: FaceDetector,
    embedder: FaceEmbedder,
    loader: Callable[[Path], np.ndarray | None] = load_image,
) -> tuple[Gallery, EnrollReport]:
    gallery, report = Gallery(), EnrollReport()
    photos_dir = Path(photos_dir)

    for folder in sorted(p for p in photos_dir.iterdir() if p.is_dir()):
        code = folder.name
        if code not in students:
            report.warnings.append(f"{folder.name}: folder name is not a student ID in the CSV, skipped")
            continue
        images = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_EXTENSIONS)
        if not images:
            report.warnings.append(f"{code}: no photos in folder")
            continue

        for image_path in images:
            frame = loader(image_path)
            if frame is None:
                report.warnings.append(f"{code}/{image_path.name}: could not read image")
                continue
            faces = detector.detect(frame)
            if not faces:
                report.warnings.append(f"{code}/{image_path.name}: no face found, skipped")
                continue
            if len(faces) > 1:
                report.warnings.append(
                    f"{code}/{image_path.name}: {len(faces)} faces, used the largest one"
                )
            gallery.add(code, students[code], embedder.embed(frame, faces[0]))
            report.enrolled[code] = report.enrolled.get(code, 0) + 1

    report.missing_photos = [c for c in students if c not in report.enrolled]
    return gallery, report


def main() -> int:
    parser = argparse.ArgumentParser(description="Register student faces from photos.")
    parser.add_argument("--photos", type=Path, default=ENROLLMENT_DIR)
    parser.add_argument("--students-csv", type=Path, default=STUDENTS_CSV)
    parser.add_argument("--out", type=Path, default=GALLERY_PATH)
    args = parser.parse_args()

    for label, path in (("photos folder", args.photos), ("students CSV", args.students_csv)):
        if not path.exists():
            print(f"ERROR: {label} not found: {path}")
            return 1

    students = read_students_csv(args.students_csv)
    gallery, report = enroll_folder(args.photos, students, FaceDetector(), FaceEmbedder())

    for warning in report.warnings:
        print("WARNING:", warning)
    print()
    for code, count in report.enrolled.items():
        print(f"  enrolled  {code}  {students[code]}  ({count} photo(s))")
    for code in report.missing_photos:
        print(f"  no photos {code}  {students[code]}")

    if len(gallery) == 0:
        print("\nERROR: no faces were enrolled, nothing saved.")
        return 1
    gallery.save(args.out)
    print(f"\nSaved {len(gallery)} face(s) of {len(report.enrolled)} student(s) to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
