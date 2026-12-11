"""Paths and default thresholds for the face recognition module."""

from pathlib import Path

AI_DIR = Path(__file__).resolve().parent
ROOT = AI_DIR.parent

MODELS_DIR = AI_DIR / "models"
DATA_DIR = AI_DIR / "data"

DETECTOR_MODEL = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
RECOGNIZER_MODEL = MODELS_DIR / "face_recognition_sface_2021dec.onnx"

GALLERY_PATH = DATA_DIR / "gallery.npz"
ENROLLMENT_DIR = ROOT / "enrollment"
STUDENTS_CSV = ROOT / "scripts" / "students.csv"

# Minimum detector confidence for a box to count as a face.
DETECTION_SCORE = 0.8

# Cosine similarity needed to accept a match (the SFace default is 0.363).
# 2026-11-16, 6 students, phone photos + one 8-frame camera burst each, measured through
# the live 640-px detection path: a NOT-enrolled person reached 0.455 against the closest
# other student (0.477 under simulated bad light / distance), and at the old 0.42 three
# consecutive false accepts appeared under those conditions. The weakest same-person
# match was 0.544 (camera photo vs that student's phone photos). 0.48 had zero false
# accepts in every condition tested. Provisional: re-check on live frames, more students.
MATCH_COSINE = 0.48
# Camera enrollment warns "looks like <other student>" at this similarity. Kept lower
# than MATCH_COSINE on purpose, so near look-alikes are still flagged when enrolling.
LOOKALIKE_COSINE = 0.42

# ---- Milestone 3: liveness (head-turn challenge) and attendance from the camera ----
# Not calibrated yet: tune with python -m ai_engine.liveness_eval on your own camera.

# |nose offset / eye distance| needed to count as a head turn.
LIVENESS_TURN_RATIO = 0.22
# |ratio| at or below this counts as looking straight (needed before the challenge starts).
LIVENESS_CENTER_RATIO = 0.15
# Seconds to finish both turns once the challenge has started.
LIVENESS_TIMEOUT_SECONDS = 6.0
# Which sign of the ratio is the person's own LEFT, in the ORIGINAL camera frame (OpenCV
# gives webcam frames un-mirrored: turning to your own left moves your nose to the
# image's right = positive). The window is shown mirrored, so the person's left is also
# the screen's left. Flip this only for a camera whose driver already mirrors the frames.
LIVENESS_LEFT_IS_POSITIVE = True

# Same student must be recognized in this many consecutive frames before the challenge.
CONFIRM_FRAMES = 3
# Faces narrower than this (pixels) are too far away to recognize reliably.
MIN_FACE_WIDTH = 60
# Best match must beat the second-best different student by this much.
MATCH_MARGIN = 0.05

LIVENESS_TRIALS_CSV = DATA_DIR / "liveness_trials.csv"

# ---- CPU budget of the camera program (docs/ROADMAP.md, section 4) ----
# YuNet runs on a copy this wide (boxes/landmarks are scaled back; SFace still uses the full frame).
DETECT_WIDTH = 640
# Frame-rate caps: during a lecture, and while waiting for one (detection only, no SFace).
FPS_LECTURE = 15
FPS_IDLE = 3

# Idle motion gate (no lecture open): mean absolute grayscale change (0-255) between two
# 160x90 copies of consecutive frames. Below it the scene counts as still and detection only
# runs every IDLE_HEARTBEAT_SECONDS. Provisional: webcam noise is about 1-2; tune on site.
MOTION_THRESHOLD = 3.0
IDLE_HEARTBEAT_SECONDS = 2.0

# Dashboard picture (--serve): JPEG quality, frames per second per viewer, viewers at once.
STREAM_JPEG_QUALITY = 70
STREAM_MAX_FPS = 15
STREAM_MAX_CLIENTS = 3

# This camera's device key (created by scripts/manage.py create-device or Start Demo).
# Kept out of git (ai_engine/data/). DEVICE_KEY in the environment wins over the file.
DEVICE_KEY_PATH = DATA_DIR / "device.key"
