import numpy as np
import pytest

from ai_engine.gallery import Gallery


def unit(*values: float) -> np.ndarray:
    v = np.array(values, dtype=np.float32)
    return v / np.linalg.norm(v)


@pytest.fixture()
def gallery() -> Gallery:
    g = Gallery()
    g.add("111", "Alice", unit(1, 0, 0))
    g.add("222", "Bob", unit(0, 1, 0))
    return g


def test_exact_match(gallery):
    match = gallery.identify(unit(1, 0, 0), threshold=0.5)
    assert (match.code, match.name) == ("111", "Alice")
    assert match.similarity == pytest.approx(1.0)


def test_picks_the_closest_student(gallery):
    match = gallery.identify(unit(0.2, 1, 0), threshold=0.5)
    assert match.code == "222"


def test_below_threshold_is_unknown(gallery):
    assert gallery.identify(unit(0, 0, 1), threshold=0.363) is None


def test_best_match_still_reported_for_unknown(gallery):
    best = gallery.best_match(unit(0, 0, 1))
    assert best is not None and best.similarity == pytest.approx(0.0)


def test_multiple_photos_of_one_student(gallery):
    gallery.add("111", "Alice", unit(0, 0, 1))  # second photo, different angle
    assert gallery.identify(unit(0, 0, 1), threshold=0.5).code == "111"
    assert gallery.students() == {"111": "Alice", "222": "Bob"}


def test_empty_gallery(gallery):
    empty = Gallery()
    assert empty.best_match(unit(1, 0, 0)) is None
    assert empty.identify(unit(1, 0, 0)) is None


def test_save_and_load_round_trip(gallery, tmp_path):
    path = tmp_path / "data" / "gallery.npz"
    gallery.save(path)
    loaded = Gallery.load(path)
    assert len(loaded) == 2
    assert loaded.students() == {"111": "Alice", "222": "Bob"}
    assert loaded.identify(unit(0, 1, 0), threshold=0.5).name == "Bob"


def test_load_missing_file_has_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="ai_engine.enroll"):
        Gallery.load(tmp_path / "nope.npz")


def brute_force_top_two(codes, names, vectors, embedding):
    """The previous implementation: loop over every row, keep each student's best."""
    sims = np.stack(vectors) @ np.asarray(embedding, dtype=np.float32).reshape(-1)
    best = {}
    for code, name, sim in zip(codes, names, sims.tolist()):
        if code not in best or sim > best[code][1]:
            best[code] = (name, float(sim))
    ranked = sorted(best.items(), key=lambda kv: kv[1][1], reverse=True)
    as_match = lambda kv: (kv[0], kv[1][0], kv[1][1])
    return as_match(ranked[0]), (as_match(ranked[1]) if len(ranked) > 1 else None)


def as_tuple(match):
    return None if match is None else (match.code, match.name, match.similarity)


@pytest.mark.parametrize("seed", range(20))
def test_top_two_and_best_match_equal_brute_force_on_random_data(seed):
    rng = np.random.default_rng(seed)
    n_students = int(rng.integers(1, 30))
    rows = int(rng.integers(n_students, n_students * 4 + 1))
    codes = [f"S{int(rng.integers(0, n_students))}" for _ in range(rows)]  # shuffled students
    names = [f"Name {c} v{i}" for i, c in enumerate(codes)]  # per-row name: checks which row wins
    vectors = [v / np.linalg.norm(v) for v in rng.normal(size=(rows, 16)).astype(np.float32)]
    g = Gallery()
    for c, n, v in zip(codes, names, vectors):
        g.add(c, n, v)
    for _ in range(10):
        e = rng.normal(size=16).astype(np.float32)
        e /= np.linalg.norm(e)
        best, second = g.top_two(e)
        want_best, want_second = brute_force_top_two(codes, names, vectors, e)
        assert as_tuple(best)[:2] == want_best[:2] and best.similarity == pytest.approx(want_best[2], abs=1e-6)
        if want_second is None:
            assert second is None
        else:
            assert as_tuple(second)[:2] == want_second[:2]
            assert second.similarity == pytest.approx(want_second[2], abs=1e-6)
        assert as_tuple(g.best_match(e))[:2] == want_best[:2]


def test_ties_resolve_like_before():
    g = Gallery()
    g.add("S2", "B", unit(1, 0))
    g.add("S1", "A", unit(1, 0))  # same score: the student added first wins
    g.add("S3", "C", unit(1, 0))
    g.add("S1", "A2", unit(1, 0))
    best, second = g.top_two(unit(1, 0))
    assert (best.code, second.code) == ("S2", "S1") and second.name == "A"
    assert g.best_match(unit(1, 0)).code == "S2"


def test_matrix_is_rebuilt_after_add():
    g = Gallery()
    g.add("S1", "A", unit(1, 0, 0))
    assert g.top_two(unit(0, 1, 0))[1] is None
    g.add("S2", "B", unit(0, 1, 0))
    best, second = g.top_two(unit(0, 1, 0))
    assert best.code == "S2" and second.code == "S1"
    g.add("S1", "A", unit(0, 1, 0.01))
    assert g.top_two(unit(0, 1, 0))[1].code == "S1"
