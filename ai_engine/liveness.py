"""Liveness check: a random head-turn challenge (challenge-response, motion based).

The person is asked to turn their head in a random order (LEFT then RIGHT, or RIGHT then
LEFT) within a time limit. Head turn is measured from the 5 YuNet landmarks: how far the
nose moves sideways from the midpoint between the eyes, divided by the eye distance.

What it stops: a still printed photo or a still image on a phone screen (they cannot turn).
What it does NOT stop on its own: a recorded or live-streamed video of the person turning
their head, or a photo that is bent/rotated by hand. Measure it with
`python -m ai_engine.liveness_eval` (APCER / BPCER) before trusting it.

Pure logic: no camera and no model needed, so it is fully unit-tested.
"""

import random
from dataclasses import dataclass, field
from enum import Enum

import numpy as np

from ai_engine.config import (
    LIVENESS_CENTER_RATIO,
    LIVENESS_LEFT_IS_POSITIVE,
    LIVENESS_TIMEOUT_SECONDS,
    LIVENESS_TURN_RATIO,
)

LEFT = "LEFT"
RIGHT = "RIGHT"


def head_turn_ratio(raw: np.ndarray) -> float:
    """Sideways nose offset / eye distance, from one YuNet row.

    YuNet row: x, y, w, h, right_eye(x, y), left_eye(x, y), nose(x, y), mouth_r, mouth_l, score.
    About 0 when looking straight at the camera; the sign shows the turn direction in the
    image (positive = nose moved to the image's right).
    """
    eye_a_x, eye_b_x, nose_x = float(raw[4]), float(raw[6]), float(raw[8])
    eye_distance = abs(eye_b_x - eye_a_x)
    if eye_distance < 1e-6:
        return 0.0
    return (nose_x - (eye_a_x + eye_b_x) / 2.0) / eye_distance


def direction_of(ratio: float, turn_ratio: float, left_is_positive: bool) -> str | None:
    """LEFT, RIGHT, or None when the head is not turned far enough."""
    if abs(ratio) < turn_ratio:
        return None
    positive = LEFT if left_is_positive else RIGHT
    negative = RIGHT if left_is_positive else LEFT
    return positive if ratio > 0 else negative


class Status(str, Enum):
    WAIT_CENTER = "wait_center"  # look straight at the camera first
    IN_PROGRESS = "in_progress"
    PASSED = "passed"
    FAILED = "failed"  # timeout or wrong direction


@dataclass
class HeadTurnChallenge:
    """One challenge for one person. Feed it every frame with update(ratio, now)."""

    steps: list[str] = field(default_factory=lambda: random.sample([LEFT, RIGHT], 2))
    turn_ratio: float = LIVENESS_TURN_RATIO
    center_ratio: float = LIVENESS_CENTER_RATIO
    timeout: float = LIVENESS_TIMEOUT_SECONDS
    left_is_positive: bool = LIVENESS_LEFT_IS_POSITIVE

    status: Status = Status.WAIT_CENTER
    done: int = 0  # how many steps are finished
    started_at: float | None = None
    failure: str | None = None
    max_abs_ratio: float = 0.0  # useful for tuning thresholds
    baseline: float = 0.0  # the person's own "straight" ratio, taken when the challenge starts

    @property
    def current_step(self) -> str | None:
        return self.steps[self.done] if self.done < len(self.steps) else None

    @property
    def finished(self) -> bool:
        return self.status in (Status.PASSED, Status.FAILED)

    def instruction(self) -> str:
        if self.status == Status.WAIT_CENTER:
            return "Look straight at the camera"
        if self.status == Status.IN_PROGRESS:
            return f"Turn your head {self.current_step}"
        if self.status == Status.PASSED:
            return "Liveness passed"
        return f"Liveness failed: {self.failure}"

    def update(self, ratio: float, now: float) -> Status:
        if self.finished:
            return self.status
        self.max_abs_ratio = max(self.max_abs_ratio, abs(ratio))

        if self.status == Status.WAIT_CENTER:
            # The challenge starts (and the clock runs) only from a frontal pose, so a face
            # that is already turned cannot complete the first step instantly.
            if abs(ratio) <= self.center_ratio:
                self.status = Status.IN_PROGRESS
                self.started_at = now
                # Turns are measured from here: camera angle and face shape make
                # "straight" read as +0.1 or so for some people.
                self.baseline = ratio
            return self.status

        if now - self.started_at > self.timeout:
            return self._fail("timeout")

        seen = direction_of(ratio - self.baseline, self.turn_ratio, self.left_is_positive)
        if seen is None:
            return self.status
        if seen == self.current_step:
            self.done += 1
            if self.done == len(self.steps):
                self.status = Status.PASSED
            return self.status
        if self.done == 0:
            # Turned the wrong way first. Random order means a replayed clip has a 50%
            # chance of the wrong order, so this is a failure, not something to ignore.
            return self._fail("wrong direction")
        # Still turned from the previous step (e.g. RIGHT done, now passing back through
        # center towards LEFT): ignore until the head reaches the required side.
        return self.status

    def fail(self, reason: str) -> Status:
        """Abort from outside (face lost, a second face appeared, identity changed)."""
        return self._fail(reason) if not self.finished else self.status

    def _fail(self, reason: str) -> Status:
        self.status = Status.FAILED
        self.failure = reason
        return self.status
