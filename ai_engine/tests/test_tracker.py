import numpy as np
import pytest

from ai_engine.gallery import Gallery
from ai_engine.liveness import LEFT, RIGHT, HeadTurnChallenge
from ai_engine.tracker import AttendanceTracker, FaceObservation, Phase, accept


def face(code="111", ratio=0.0, x=100, w=120, sim=0.8, name="Alice") -> FaceObservation:
    return FaceObservation(x, 100, w, w, code, name if code else None, sim, ratio)


def challenge():
    return HeadTurnChallenge(steps=[LEFT, RIGHT], turn_ratio=0.2, center_ratio=0.1, timeout=6.0,
                             left_is_positive=True)


def tracker(**kw) -> AttendanceTracker:
    return AttendanceTracker(confirm_frames=3, challenge_factory=challenge, **kw)


def run(t: AttendanceTracker, frames):
    """frames: list of (faces, time). Returns all emitted candidates."""
    out = []
    for faces, now in frames:
        c = t.update(faces, now)
        if c is not None:
            out.append(c)
    return out


def happy_path(code="111", start=0.0):
    f = lambda r: [face(code=code, ratio=r)]
    return [(f(0.0), start), (f(0.0), start + 0.1), (f(0.0), start + 0.2),  # confirm
            (f(0.3), start + 1.0), (f(-0.3), start + 2.0),               # LEFT, RIGHT
            (f(0.0), start + 2.3), (f(0.0), start + 2.4)]                # straight again: verify


def test_accept_requires_threshold_and_margin():
    assert accept(0.6, 0.3, threshold=0.4, margin=0.05)
    assert not accept(0.35, None, threshold=0.4, margin=0.05)
    assert not accept(0.6, 0.58, threshold=0.4, margin=0.05)
    assert accept(0.6, None, threshold=0.4, margin=0.05)


def test_full_flow_emits_one_candidate():
    t = tracker()
    out = run(t, happy_path())
    assert [c.code for c in out] == ["111"]
    assert t.phase == Phase.COOLDOWN


def test_needs_consecutive_confirmations():
    t = tracker()
    run(t, [([face()], 0.0), ([face()], 0.1)])
    assert t.phase == Phase.CONFIRMING
    run(t, [([face(code=None)], 0.2)])  # unknown frame breaks the streak
    assert t.phase == Phase.SEARCHING and t.streak == 0


def test_student_already_done_is_skipped():
    t = tracker(skip_reason=lambda code: "already registered" if code == "111" else None)
    assert run(t, happy_path()) == []
    assert "already registered" in t.message


def test_second_face_during_challenge_fails():
    t = tracker()
    frames = happy_path()[:3] + [([face(), face(code="222", x=400)], 0.5)]
    assert run(t, frames) == []
    assert t.finished_challenges[-1].failure == "more than one face"


def test_identity_swap_during_challenge_fails():
    t = tracker()
    frames = happy_path()[:3] + [([face(code="222", ratio=0.0)], 0.5)]
    assert run(t, frames) == []
    assert t.finished_challenges[-1].failure == "a different person"


def test_face_lost_after_grace_fails_but_brief_loss_is_ok():
    t = tracker()
    run(t, happy_path()[:3] + [([], 0.5)])
    assert t.phase == Phase.CHALLENGE  # 0.3 s gap: still fine
    run(t, [([], 1.5)])
    assert t.finished_challenges[-1].failure == "face lost"


def test_jump_fails():
    t = tracker()
    run(t, happy_path()[:3] + [([face(x=900)], 0.5)])
    assert t.finished_challenges[-1].failure == "face moved too fast"


def test_small_faces_ignored():
    t = tracker()
    run(t, [([face(w=30)], 0.0)] * 3)
    assert t.phase == Phase.SEARCHING


def test_cooldown_then_new_attempt():
    t = tracker()
    run(t, happy_path()[:3] + [([face(ratio=-0.3)], 0.5)])  # wrong direction
    assert t.phase == Phase.COOLDOWN
    out = run(t, happy_path(start=5.0))
    assert [c.code for c in out] == ["111"]


def test_eval_mode_accepts_unknown_and_emits_nothing():
    t = tracker(require_identity=False)
    out = run(t, happy_path(code=None))
    assert out == []
    assert t.finished_challenges[-1].status.value == "passed"


def test_gallery_top_two_distinct_students():
    g = Gallery()
    unit = lambda *v: np.array(v, np.float32) / np.linalg.norm(v)
    g.add("111", "A", unit(1, 0, 0))
    g.add("111", "A", unit(0.9, 0.1, 0))
    g.add("222", "B", unit(0, 1, 0))
    best, second = g.top_two(unit(1, 0.2, 0))
    assert best.code == "111" and second.code == "222"
    assert Gallery().top_two(unit(1, 0, 0)) == (None, None)


def test_skip_reason_is_shown():
    t = tracker(skip_reason=lambda code: "not enrolled in MA101")
    run(t, [([face()], 0.0)])
    assert t.message == "Alice (111) not enrolled in MA101" and t.phase == Phase.SEARCHING


# ---- face-swap protection --------------------------------------------------------------

def test_unknown_face_cannot_finish_someone_elses_challenge():
    """Student B is recognized, then an unknown person steps in and does the turns."""
    t = tracker()
    frames = happy_path()[:3] + [([face(code=None, ratio=0.0)], 0.4 + i * 0.1) for i in range(3)]
    assert run(t, frames) == []
    assert t.finished_challenges[-1].failure == "face not recognized"


def test_brief_unknown_frontal_frames_are_tolerated():
    t = tracker()
    f = lambda c, r: [face(code=c, ratio=r)]
    frames = happy_path()[:3] + [(f(None, 0.0), 0.4), (f(None, 0.0), 0.5), (f("111", 0.0), 0.6),
                                 (f("111", 0.3), 1.0), (f("111", -0.3), 2.0),
                                 (f("111", 0.0), 2.2), (f("111", 0.0), 2.3)]
    assert [c.code for c in run(t, frames)] == ["111"]


def test_turns_by_an_unknown_face_fail_at_the_final_straight_look():
    t = tracker()
    f = lambda c, r: [face(code=c, ratio=r)]
    frames = happy_path()[:3] + [(f(None, 0.3), 1.0), (f(None, -0.3), 2.0)]  # turned faces score low
    frames += [(f(None, 0.0), 2.2 + i * 0.1) for i in range(3)]
    assert run(t, frames) == []
    assert t.finished_challenges[-1].failure == "face not recognized"


def test_final_straight_look_times_out():
    t = tracker()
    frames = happy_path()[:5] + [([face(ratio=0.3)], 2.5 + i) for i in range(5)]  # never looks straight
    assert run(t, frames) == []
    assert "timed out" in t.finished_challenges[-1].failure
