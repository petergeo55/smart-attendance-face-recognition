"""Enroll a student's face FROM THE CAMERA (better than phone photos: same camera, distance
and light as during attendance).

From the project root:

    python -m ai_engine.capture_enroll                  pick the student from a list
    python -m ai_engine.capture_enroll --code 20260001  that student directly
    python -m ai_engine.capture_enroll --replace        drop the student's old photos/faces first

If the attendance camera is running (Start Demo), the tool takes its pictures from it
(http://127.0.0.1:8001/raw.jpg), so nothing has to be stopped. Otherwise it opens the
webcam itself (--camera 0 / 1 / DroidCam URL).

The student follows the instructions on screen: look straight, turn a little to the
right, a little to the left, straight again. Pictures are taken automatically, only when
the pose, size, sharpness and light are good. At the end the tool checks the pictures are
all the same person and not too close to another enrolled student, then saves them to
enrollment/<code>/ and adds the faces to the gallery (the running camera reloads it).
Keys: Enter = save, R = start again, Esc = quit.
"""

import ai_engine.runtime  # noqa: F401  (thread limits: must come before numpy / cv2)

import argparse
import shutil
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from ai_engine.camera import CameraError, open_capture
from ai_engine.config import (
    DETECT_WIDTH,
    ENROLLMENT_DIR,
    GALLERY_PATH,
    LIVENESS_LEFT_IS_POSITIVE,
    LOOKALIKE_COSINE,
    STUDENTS_CSV,
)
from ai_engine.detector import FaceDetector
from ai_engine.embedder import FaceEmbedder
from ai_engine.enroll import IMAGE_EXTENSIONS, read_students_csv
from ai_engine.gallery import Gallery, display_label
from ai_engine.liveness import LEFT, RIGHT, direction_of, head_turn_ratio

WINDOW = "Camera enrollment - Enter save, R again, Esc quit"
CAMERA_RAW = "http://127.0.0.1:8001/raw.jpg"

# Quality rules for a picture to be kept.
MIN_FACE = 100  # px wide in the camera frame (recognition is better on bigger faces)
MIN_SHARPNESS = 40.0  # variance of the Laplacian on the face (lower = blurry)
BRIGHTNESS = (50, 210)  # mean grey level of the face
STRAIGHT = 0.08  # |head turn ratio| for "looking straight"
TURN = (0.10, 0.35)  # |ratio| range for "a little to the side" (more = profile, bad for SFace)
MIN_GAP = 0.5  # seconds between two pictures
TOO_SIMILAR = 0.985  # cosine to a picture already taken in this step = duplicate, skip
SAME_PERSON = 0.45  # every picture vs the average of the others must reach this


@dataclass
class Step:
    instruction: str
    pose: str  # "straight", LEFT, RIGHT (the person's own side)
    count: int


STEPS = [
    Step("Look straight at the camera", "straight", 3),
    Step("Turn your head a little to YOUR RIGHT", RIGHT, 2),
    Step("Turn your head a little to YOUR LEFT", LEFT, 2),
    Step("Look straight again", "straight", 1),
]


@dataclass
class Shot:
    frame: np.ndarray
    embedding: np.ndarray
    step: int


# ---- pure checks (unit-tested) ------------------------------------------------------------

def pose_ok(ratio: float, pose: str, left_is_positive: bool = LIVENESS_LEFT_IS_POSITIVE) -> bool:
    if pose == "straight":
        return abs(ratio) <= STRAIGHT
    if not (TURN[0] <= abs(ratio) <= TURN[1]):
        return False
    return direction_of(ratio, TURN[0], left_is_positive) == pose


def quality_problem(face_crop: np.ndarray, face_width: int) -> str | None:
    """Why this face is not good enough to keep, or None."""
    if face_width < MIN_FACE:
        return "Come closer to the camera"
    if face_crop.size == 0:
        return "Face is cut off"
    grey = cv2.cvtColor(face_crop, cv2.COLOR_BGR2GRAY)
    mean = float(grey.mean())
    if mean < BRIGHTNESS[0]:
        return "Too dark: more light on the face"
    if mean > BRIGHTNESS[1]:
        return "Too bright: avoid light behind or on the camera"
    if float(cv2.Laplacian(grey, cv2.CV_64F).var()) < MIN_SHARPNESS:
        return "Blurry: hold still"
    return None


def consistency_problem(embeddings: list[np.ndarray]) -> str | None:
    """All pictures must be the same person (catches someone else stepping in)."""
    if len(embeddings) < 2:
        return None
    m = np.stack(embeddings)
    for i in range(len(m)):
        others = np.delete(m, i, axis=0).mean(axis=0)
        others /= np.linalg.norm(others) or 1.0
        if float(m[i] @ others) < SAME_PERSON:
            return f"Picture {i + 1} does not look like the others (was it the same person?)"
    return None


def lookalikes(gallery: Gallery, code: str, embeddings: list[np.ndarray],
               threshold: float = LOOKALIKE_COSINE) -> list[tuple[str, str, float]]:
    """Other enrolled students that any new picture matches at or above the threshold."""
    found: dict[str, tuple[str, str, float]] = {}
    for emb in embeddings:
        best, second = gallery.top_two(emb)
        for m in (best, second):
            if m is not None and m.code != code and m.similarity >= threshold:
                if m.code not in found or m.similarity > found[m.code][2]:
                    found[m.code] = (m.code, m.name, m.similarity)
    return sorted(found.values(), key=lambda x: -x[2])


# ---- frame sources ------------------------------------------------------------------------

class RunningCameraSource:
    """Pictures from the attendance camera program that is already running."""

    def __init__(self, url: str = CAMERA_RAW) -> None:
        self.url = url

    @staticmethod
    def available(url: str = CAMERA_RAW) -> bool:
        try:
            with urllib.request.urlopen(url, timeout=2) as reply:
                return reply.status == 200
        except (urllib.error.URLError, OSError):
            return False

    def read(self) -> tuple[bool, np.ndarray | None]:
        try:
            with urllib.request.urlopen(self.url, timeout=2) as reply:
                data = np.frombuffer(reply.read(), dtype=np.uint8)
            frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
            time.sleep(0.05)
            return frame is not None, frame
        except (urllib.error.URLError, OSError):
            return False, None

    def release(self) -> None:
        pass


# ---- the session --------------------------------------------------------------------------

@dataclass
class Session:
    code: str
    name: str
    step: int = 0
    shots: list[Shot] = field(default_factory=list)
    last_shot: float = 0.0
    held: int = 0  # consecutive good frames in the right pose
    message: str = ""

    @property
    def done(self) -> bool:
        return self.step >= len(STEPS)

    def taken_in_step(self) -> int:
        return sum(1 for s in self.shots if s.step == self.step)


def process(session: Session, frame: np.ndarray, detector: FaceDetector, embedder: FaceEmbedder,
            now: float) -> list:
    """One frame: maybe take a picture. Returns the detections (for drawing)."""
    faces = [d for d in detector.detect(frame) if d.w >= 40]
    if session.done:
        return faces
    step = STEPS[session.step]
    if not faces:
        session.message, session.held = "Stand in front of the camera", 0
        return faces
    if len(faces) > 1:
        session.message, session.held = "Only one person in front of the camera", 0
        return faces
    face = faces[0]
    x, y, w, h = max(face.x, 0), max(face.y, 0), face.w, face.h
    problem = quality_problem(frame[y:y + h, x:x + w], w)
    ratio = head_turn_ratio(face.raw)
    if problem:
        session.message, session.held = problem, 0
        return faces
    if not pose_ok(ratio, step.pose):
        session.message, session.held = step.instruction, 0
        return faces
    session.held += 1
    session.message = f"{step.instruction}  - hold still"
    if session.held < 2 or now - session.last_shot < MIN_GAP:
        return faces
    emb = embedder.embed(frame, face)
    if any(float(s.embedding @ emb) >= TOO_SIMILAR for s in session.shots if s.step == session.step):
        session.message = f"{step.instruction}  - move your head a tiny bit"
        return faces
    session.shots.append(Shot(frame.copy(), emb, session.step))
    session.last_shot, session.held = now, 0
    if session.taken_in_step() >= step.count:
        session.step += 1
    return faces


def save(session: Session, gallery: Gallery, gallery_path: Path, photos_root: Path,
         replace: bool) -> tuple[int, int]:
    """Write the pictures and update the gallery. Returns (photos written, old faces removed)."""
    folder = photos_root / session.code
    folder.mkdir(parents=True, exist_ok=True)
    removed = 0
    if replace:
        old = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS]
        if old:
            archive = folder / "_old"  # kept, but enroll.py does not read sub-folders
            archive.mkdir(exist_ok=True)
            for p in old:
                shutil.move(str(p), str(archive / p.name))
        removed = gallery.remove(session.code)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    for i, shot in enumerate(session.shots, start=1):
        ok, buffer = cv2.imencode(".jpg", shot.frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if ok:
            buffer.tofile(str(folder / f"cam_{stamp}_{i}.jpg"))  # works with any path characters
        gallery.add(session.code, session.name, shot.embedding)
    gallery.save(gallery_path)
    return len(session.shots), removed


# ---- screen -------------------------------------------------------------------------------

def draw(frame: np.ndarray, faces: list, session: Session, review: list[str] | None) -> np.ndarray:
    view = cv2.flip(frame, 1)  # like a mirror: "your right" is on the right of the screen
    h, w = view.shape[:2]
    for d in faces:
        x = w - d.x - d.w
        cv2.rectangle(view, (x, d.y), (x + d.w, d.y + d.h), (0, 210, 255), 2)
    cv2.rectangle(view, (0, 0), (w, 92), (20, 20, 20), -1)
    title = f"Enrolling {display_label(session.name, session.code)}"
    cv2.putText(view, title, (14, 34), cv2.FONT_HERSHEY_DUPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
    total = sum(s.count for s in STEPS)
    progress = f"Pictures: {len(session.shots)} / {total}"
    cv2.putText(view, progress, (14, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (200, 200, 200), 2, cv2.LINE_AA)
    lines = review if review is not None else [session.message]
    y = h - 24 - 34 * (len(lines) - 1)
    cv2.rectangle(view, (0, y - 34), (w, h), (20, 20, 20), -1)
    for line in lines:
        cv2.putText(view, line, (14, y), cv2.FONT_HERSHEY_DUPLEX, 0.8, (0, 210, 255), 2, cv2.LINE_AA)
        y += 34
    if not session.done and review is None:
        step = STEPS[session.step]
        if step.pose in (LEFT, RIGHT):  # arrow on the side to turn to (mirror view)
            mid = h // 2
            a, b = (230, 40) if step.pose == LEFT else (w - 230, w - 40)
            cv2.arrowedLine(view, (a, mid), (b, mid), (0, 210, 255), 14, cv2.LINE_AA, tipLength=0.4)
    return view


def choose_student(students: dict[str, str], gallery: Gallery, photos_root: Path) -> str | None:
    codes = sorted(students)
    print("\nStudents (faces in gallery / photos on disk):")
    for i, code in enumerate(codes, start=1):
        folder = photos_root / code
        photos = sum(1 for p in folder.iterdir() if p.is_file()) if folder.is_dir() else 0
        print(f"  {i:>2}. {code}  {students[code]}   faces {gallery.count(code)} / photos {photos}")
    answer = input("\nNumber or student ID (Enter to quit): ").strip()
    if not answer:
        return None
    if answer.isdigit() and 1 <= int(answer) <= len(codes) and answer not in students:
        return codes[int(answer) - 1]
    return answer if answer in students else None


def main() -> int:
    parser = argparse.ArgumentParser(description="Enroll a student's face from the camera.")
    parser.add_argument("--code", help="student ID (otherwise pick from a list)")
    parser.add_argument("--replace", action="store_true",
                        help="move the old photos to enrollment/<code>/_old and drop the old faces")
    parser.add_argument("--camera", default=None,
                        help="webcam to open when the attendance camera is not running (default 0)")
    parser.add_argument("--students-csv", type=Path, default=STUDENTS_CSV)
    parser.add_argument("--gallery", type=Path, default=GALLERY_PATH)
    parser.add_argument("--photos", type=Path, default=ENROLLMENT_DIR)
    args = parser.parse_args()

    if not args.students_csv.is_file():
        print(f"ERROR: students CSV not found: {args.students_csv}")
        return 1
    students = read_students_csv(args.students_csv)
    gallery = Gallery.load(args.gallery) if args.gallery.is_file() else Gallery()
    code = args.code or choose_student(students, gallery, args.photos)
    if code is None or code not in students:
        print("No student chosen." if code is None else f"ERROR: {code} is not in {args.students_csv}")
        return 1

    detector, embedder = FaceDetector(detect_width=DETECT_WIDTH), FaceEmbedder()
    if args.camera is None and RunningCameraSource.available():
        source = RunningCameraSource()
        print("Using the running attendance camera.")
    else:
        try:
            source = open_capture(args.camera or "0")
        except CameraError as error:
            print("ERROR:", error, "\n(If Start Demo is running, its camera serves the pictures; "
                  "otherwise close other apps using the webcam.)")
            return 1

    from ai_engine.attend import make_dpi_aware

    make_dpi_aware()
    cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
    session, review, saved = Session(code, students[code]), None, False
    try:
        while True:
            ok, frame = source.read()
            if not ok or frame is None:
                print("Camera picture lost.")
                return 1
            faces = process(session, frame, detector, embedder, time.monotonic())
            if session.done and review is None:
                embs = [s.embedding for s in session.shots]
                problem = consistency_problem(embs)
                similar = lookalikes(gallery if not args.replace else _without(gallery, code), code, embs)
                review = [problem] if problem else []
                review += [f"WARNING: looks like {display_label(n, c)} ({s:.2f})" for c, n, s in similar[:2]]
                review.append("R = take them again" if problem else "Enter = save,  R = take them again")
            cv2.imshow(WINDOW, draw(frame, faces, session, review))
            key = cv2.waitKey(1)
            if key in (27,) or cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key in (ord("r"), ord("R"), ord("ق")):  # ق = the R key on an Arabic layout
                session, review = Session(code, students[code]), None
            elif key in (13, 10) and review is not None and not review[0].startswith("Picture"):
                written, removed = save(session, gallery, args.gallery, args.photos, args.replace)
                saved = True
                print(f"Saved {written} picture(s) of {display_label(students[code], code)}"
                      + (f" (replaced {removed} old face(s))" if args.replace else "")
                      + f". Gallery: {len(gallery)} face(s). The running camera reloads it within seconds.")
                break
    finally:
        source.release()
        cv2.destroyAllWindows()
    if not saved:
        print("Nothing saved.")
    return 0


def _without(gallery: Gallery, code: str) -> Gallery:
    """Copy of the gallery without this student (what it will look like after --replace)."""
    copy = Gallery()
    for c, n, v in zip(gallery._codes, gallery._names, gallery._vectors):
        if c != code:
            copy.add(c, n, v)
    return copy


if __name__ == "__main__":
    sys.exit(main())
