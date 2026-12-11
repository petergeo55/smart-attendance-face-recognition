import numpy as np
import pytest

from ai_engine.liveness import LEFT, RIGHT, HeadTurnChallenge, Status, direction_of, head_turn_ratio
from ai_engine.liveness_eval import compute_metrics


def yunet_row(eye_a_x: float, eye_b_x: float, nose_x: float) -> np.ndarray:
    row = np.zeros(15, dtype=np.float32)
    row[4], row[6], row[8] = eye_a_x, eye_b_x, nose_x
    return row


def make(steps=(LEFT, RIGHT), **kw) -> HeadTurnChallenge:
    return HeadTurnChallenge(steps=list(steps), turn_ratio=0.2, center_ratio=0.1, timeout=6.0,
                             left_is_positive=True, **kw)


def test_ratio_is_zero_when_frontal_and_signed_when_turned():
    assert head_turn_ratio(yunet_row(100, 140, 120)) == pytest.approx(0.0)
    assert head_turn_ratio(yunet_row(100, 140, 132)) == pytest.approx(0.3)
    assert head_turn_ratio(yunet_row(100, 140, 108)) == pytest.approx(-0.3)


def test_ratio_safe_with_degenerate_landmarks():
    assert head_turn_ratio(yunet_row(100, 100, 120)) == 0.0


def test_direction_mapping_and_flip():
    assert direction_of(0.3, 0.2, left_is_positive=True) == LEFT
    assert direction_of(-0.3, 0.2, left_is_positive=True) == RIGHT
    assert direction_of(0.3, 0.2, left_is_positive=False) == RIGHT
    assert direction_of(0.1, 0.2, left_is_positive=True) is None


def test_passes_when_both_turns_done_in_order():
    c = make()
    assert c.update(0.0, 0.0) == Status.IN_PROGRESS
    assert c.update(0.3, 1.0) == Status.IN_PROGRESS and c.current_step == RIGHT
    assert c.update(0.1, 1.5) == Status.IN_PROGRESS  # passing back through the center
    assert c.update(-0.3, 2.0) == Status.PASSED


def test_must_start_frontal():
    c = make()
    assert c.update(0.3, 0.0) == Status.WAIT_CENTER  # already turned: does not count
    assert c.done == 0


def test_wrong_first_direction_fails():
    c = make()
    c.update(0.0, 0.0)
    assert c.update(-0.3, 0.5) == Status.FAILED
    assert c.failure == "wrong direction"


def test_still_photo_times_out():
    c = make()
    for t in range(0, 8):
        c.update(0.02, float(t))
    assert c.status == Status.FAILED and c.failure == "timeout"


def test_timeout_clock_starts_only_when_frontal():
    c = make()
    c.update(0.5, 0.0)
    c.update(0.0, 10.0)  # becomes frontal at t=10
    assert c.update(0.3, 12.0) == Status.IN_PROGRESS
    assert c.update(-0.3, 13.0) == Status.PASSED


def test_external_fail_and_finished_is_final():
    c = make()
    c.update(0.0, 0.0)
    c.fail("face lost")
    assert c.status == Status.FAILED and c.failure == "face lost"
    assert c.update(0.3, 1.0) == Status.FAILED


def test_random_order_covers_both_orders():
    orders = {tuple(HeadTurnChallenge().steps) for _ in range(200)}
    assert orders == {(LEFT, RIGHT), (RIGHT, LEFT)}


def test_metrics_apcer_is_worst_attack_type():
    rows = (
        [{"label": "genuine", "result": "passed"}] * 9
        + [{"label": "genuine", "result": "failed"}]
        + [{"label": "print", "result": "failed"}] * 10
        + [{"label": "video", "result": "passed"}] * 3
        + [{"label": "video", "result": "failed"}] * 7
    )
    m = compute_metrics(rows)
    assert m.bpcer.value == pytest.approx(0.1)
    assert m.apcer_by_attack["print"].value == 0.0
    assert m.apcer_by_attack["video"].value == pytest.approx(0.3)
    assert m.apcer_by_attack["screen"].value is None  # not tested yet
    assert m.apcer == pytest.approx(0.3)
    assert m.acer == pytest.approx(0.2)


def test_metrics_empty():
    m = compute_metrics([])
    assert m.apcer is None and m.bpcer.value is None and m.acer is None


def test_turns_measured_from_personal_baseline():
    # "Straight" reads +0.08 for this person: +0.25 is only +0.17 from it (not a turn yet),
    # and -0.15 is a real turn of -0.23 the other way.
    c = make(steps=(RIGHT, LEFT))
    c.update(0.08, 0.0)
    assert c.baseline == pytest.approx(0.08)
    assert c.update(0.25, 0.5) == Status.IN_PROGRESS and c.done == 0
    assert c.update(-0.15, 1.0) == Status.IN_PROGRESS and c.current_step == LEFT
    assert c.update(0.31, 2.0) == Status.PASSED
