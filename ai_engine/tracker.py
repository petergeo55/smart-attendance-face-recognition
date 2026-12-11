"""Decides, frame by frame, when a recognized face becomes an attendance event.

Flow for the largest face in front of the camera:

    recognized as the same student in CONFIRM_FRAMES consecutive frames
      -> head-turn liveness challenge (exactly one face, same person, within the timeout)
      -> PASSED: one AttendanceCandidate is emitted (the caller sends it to the API)
      -> FAILED: short pause, then start over

Pure logic (no camera, no models, no network), so it is unit-tested with fake frames.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

from ai_engine.config import (
    CONFIRM_FRAMES,
    LIVENESS_CENTER_RATIO,
    MIN_FACE_WIDTH,
)
from ai_engine.gallery import display_label
from ai_engine.liveness import HeadTurnChallenge, Status


@dataclass(frozen=True)
class FaceObservation:
    """What the pipeline saw for one face in one frame."""

    x: int
    y: int
    w: int
    h: int
    code: str | None  # recognized student ID, or None for unknown
    name: str | None
    similarity: float
    turn_ratio: float


@dataclass(frozen=True)
class AttendanceCandidate:
    code: str
    name: str
    similarity: float  # best similarity seen while confirming (frontal frames)


class Phase(str, Enum):
    SEARCHING = "searching"
    CONFIRMING = "confirming"
    CHALLENGE = "challenge"
    VERIFYING = "verifying"  # turns done; same student must be recognized looking straight
    COOLDOWN = "cooldown"


def accept(best_sim: float, second_sim: float | None, threshold: float, margin: float) -> bool:
    """A match counts only if it reaches the threshold AND clearly beats the runner-up."""
    if best_sim < threshold:
        return False
    return second_sim is None or best_sim - second_sim >= margin


@dataclass
class AttendanceTracker:
    # code -> why this student must not start a challenge ("already registered",
    # "not enrolled in CS101", ...), or None when they may.
    skip_reason: Callable[[str], str | None] = lambda code: None
    confirm_frames: int = CONFIRM_FRAMES
    min_face_width: int = MIN_FACE_WIDTH
    lost_grace_seconds: float = 1.0
    cooldown_seconds: float = 1.5
    require_identity: bool = True  # False in liveness-evaluation mode (unknown faces allowed)
    challenge_factory: Callable[[], HeadTurnChallenge] = HeadTurnChallenge
    max_unknown_frontal: int = 3  # straight-looking frames of an unrecognized face allowed
    verify_frames: int = 2  # straight, recognized frames needed after the turns
    verify_seconds: float = 3.0

    phase: Phase = Phase.SEARCHING
    code: str | None = None
    name: str | None = None
    streak: int = 0
    best_similarity: float = 0.0
    challenge: HeadTurnChallenge | None = None
    message: str = "Waiting for a face"
    finished_challenges: list[HeadTurnChallenge] = field(default_factory=list)
    _last_seen: float = 0.0
    _cooldown_until: float = 0.0
    _last_box: tuple[int, int, int, int] | None = None
    _unknown_frontal: int = 0
    _verify_deadline: float = 0.0
    _verify_hits: int = 0
    _verify_misses: int = 0

    def is_done(self, code: str) -> bool:
        return self.skip_reason(code) is not None

    def update(self, faces: list[FaceObservation], now: float | None = None) -> AttendanceCandidate | None:
        now = time.monotonic() if now is None else now
        faces = [f for f in faces if f.w >= self.min_face_width]

        if self.phase == Phase.COOLDOWN:
            if now < self._cooldown_until:
                return None
            self._reset("Waiting for a face")

        if self.phase == Phase.CHALLENGE:
            return self._update_challenge(faces, now)
        if self.phase == Phase.VERIFYING:
            return self._update_verify(faces, now)

        if not faces:
            self._reset("Waiting for a face")
            return None

        face = max(faces, key=lambda f: f.w * f.h)
        key = face.code if self.require_identity else "?"
        if key is None:
            self._reset("Unknown person")
            return None
        reason = self.skip_reason(key) if self.require_identity else None
        if reason:
            self._reset(f"{display_label(face.name, face.code)} {reason}")
            return None

        if key == self.code:
            self.streak += 1
        else:
            self.code, self.name, self.streak, self.best_similarity = key, face.name, 1, 0.0
        self.best_similarity = max(self.best_similarity, face.similarity)
        self.phase = Phase.CONFIRMING
        self.message = f"Recognizing {display_label(face.name, face.code) if face.code else 'face'}..."

        if self.streak >= self.confirm_frames:
            self.phase = Phase.CHALLENGE
            self.challenge = self.challenge_factory()
            self._last_seen = now
            self._last_box = (face.x, face.y, face.w, face.h)
            self._unknown_frontal = 0
            self.challenge.update(face.turn_ratio, now)
            self.message = self.challenge.instruction()
        return None

    # ---- challenge phase --------------------------------------------------------------

    def _update_challenge(self, faces: list[FaceObservation], now: float) -> AttendanceCandidate | None:
        challenge = self.challenge
        if not faces:
            if now - self._last_seen > self.lost_grace_seconds:
                challenge.fail("face lost")
            return self._after_step(now)
        if len(faces) > 1:
            challenge.fail("more than one face")
            return self._after_step(now)

        face = faces[0]
        self._last_seen = now
        if self._jumped(face):
            challenge.fail("face moved too fast")
            return self._after_step(now)
        self._last_box = (face.x, face.y, face.w, face.h)

        # Turned faces score lower, so identity is only checked when looking straight.
        frontal = abs(face.turn_ratio) <= LIVENESS_CENTER_RATIO
        if self.require_identity and frontal:
            if face.code is not None and face.code != self.code:
                challenge.fail("a different person")
                return self._after_step(now)
            # An UNKNOWN frontal face is not "probably the same person": someone else may
            # have stepped in after the student was recognized. A few frames are allowed
            # (blur, lighting), more and the challenge fails.
            self._unknown_frontal = self._unknown_frontal + 1 if face.code is None else 0
            if self._unknown_frontal >= self.max_unknown_frontal:
                challenge.fail("face not recognized")
                return self._after_step(now)

        challenge.update(face.turn_ratio, now)
        return self._after_step(now)

    # ---- final check: the same student, looking straight, after the turns -------------

    def _update_verify(self, faces: list[FaceObservation], now: float) -> AttendanceCandidate | None:
        if now > self._verify_deadline:
            return self._finish_verify(now, "look straight at the end timed out")
        if len(faces) > 1:
            return self._finish_verify(now, "more than one face")
        if not faces:
            return None
        face = faces[0]
        if self._jumped(face):
            return self._finish_verify(now, "face moved too fast")
        self._last_box = (face.x, face.y, face.w, face.h)
        if abs(face.turn_ratio) > LIVENESS_CENTER_RATIO:
            return None  # still turned: wait for a straight look
        if face.code == self.code:
            self._verify_hits += 1
            self.best_similarity = max(self.best_similarity, face.similarity)
            if self._verify_hits >= self.verify_frames:
                return self._finish_verify(now, None)
        else:
            self._verify_misses += 1
            if self._verify_misses >= self.max_unknown_frontal:
                return self._finish_verify(now, "a different person" if face.code else "face not recognized")
        return None

    def _finish_verify(self, now: float, failure: str | None) -> AttendanceCandidate | None:
        challenge = self.challenge
        if failure:
            challenge.status, challenge.failure = Status.FAILED, failure
        self.finished_challenges.append(challenge)
        self.message = challenge.instruction()
        self.phase = Phase.COOLDOWN
        self._cooldown_until = now + self.cooldown_seconds
        if failure:
            return None
        return AttendanceCandidate(self.code, self.name, self.best_similarity)

    def _jumped(self, face: FaceObservation) -> bool:
        if self._last_box is None:
            return False
        x, y, w, h = self._last_box
        dx = abs((face.x + face.w / 2) - (x + w / 2))
        dy = abs((face.y + face.h / 2) - (y + h / 2))
        return max(dx, dy) > max(w, face.w)

    def _after_step(self, now: float) -> AttendanceCandidate | None:
        challenge = self.challenge
        self.message = challenge.instruction()
        if not challenge.finished:
            return None
        if challenge.status == Status.PASSED and self.require_identity:
            # Turns done: the same student must now be recognized looking straight.
            self.phase = Phase.VERIFYING
            self._verify_deadline = now + self.verify_seconds
            self._verify_hits = self._verify_misses = 0
            self.message = "Look straight at the camera to finish"
            return None
        self.finished_challenges.append(challenge)
        self.phase = Phase.COOLDOWN
        self._cooldown_until = now + self.cooldown_seconds
        return None

    def _reset(self, message: str) -> None:
        self.phase = Phase.SEARCHING
        self.code = self.name = None
        self.streak = 0
        self.best_similarity = 0.0
        self.challenge = None
        self._last_box = None
        self.message = message

