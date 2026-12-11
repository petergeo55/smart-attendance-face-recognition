"""Registered faces and matching. Pure NumPy: no camera and no models needed."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ai_engine.config import MATCH_COSINE


def display_label(name: str | None, code: str) -> str:
    """'Name (ID)' for on-screen text. OpenCV cannot draw Arabic, so non-ASCII names
    show the ID only (add an English name in the name_en column of students.csv)."""
    return f"{name} ({code})" if name and name.isascii() else code


@dataclass(frozen=True)
class Match:
    code: str  # student ID
    name: str
    similarity: float


class Gallery:
    """Holds one or more embeddings per student. A face matches its closest embedding.

    Matching uses one float32 matrix with each student's rows next to each other, built once
    and rebuilt lazily after add(): a single matmul, then np.maximum.reduceat gives every
    student's best score (about 0.13 ms instead of 6 ms at 6,000 vectors, docs/ROADMAP.md).
    Ties resolve exactly like a plain loop over the rows in the order they were added.
    """

    def __init__(self) -> None:
        self._codes: list[str] = []
        self._names: list[str] = []
        self._vectors: list[np.ndarray] = []
        self._index: tuple | None = None  # built by _matrix(), dropped by add()

    def add(self, code: str, name: str, embedding: np.ndarray) -> None:
        self._codes.append(code)
        self._names.append(name)
        self._vectors.append(np.asarray(embedding, dtype=np.float32).reshape(-1))
        self._index = None

    def remove(self, code: str) -> int:
        """Drop every embedding of this student; returns how many were removed."""
        keep = [i for i, c in enumerate(self._codes) if c != code]
        removed = len(self._codes) - len(keep)
        if removed:
            self._codes = [self._codes[i] for i in keep]
            self._names = [self._names[i] for i in keep]
            self._vectors = [self._vectors[i] for i in keep]
            self._index = None
        return removed

    def count(self, code: str) -> int:
        return self._codes.count(code)

    def __len__(self) -> int:
        return len(self._vectors)

    def students(self) -> dict[str, str]:
        return dict(zip(self._codes, self._names))

    def _matrix(self) -> tuple:
        """(matrix, order, starts, codes): rows grouped by student in first-seen order (rows
        of one student keep their added order); order[k] = original row of matrix row k;
        starts[s] = first matrix row of student s."""
        if self._index is None:
            first: dict[str, int] = {}
            for code in self._codes:
                first.setdefault(code, len(first))
            order = np.array(sorted(range(len(self._codes)), key=lambda i: first[self._codes[i]]),
                             dtype=np.intp)
            group = np.array([first[self._codes[i]] for i in order], dtype=np.intp)
            starts = np.flatnonzero(np.r_[True, group[1:] != group[:-1]])
            matrix = np.ascontiguousarray(np.stack(self._vectors)[order], dtype=np.float32)
            self._index = (matrix, order, starts, list(first))
        return self._index

    def _sims(self, embedding: np.ndarray) -> tuple:
        matrix, order, starts, codes = self._matrix()
        return matrix @ np.asarray(embedding, dtype=np.float32).reshape(-1), order, starts, codes

    def _row_match(self, row: int, sim: float) -> Match:
        return Match(self._codes[row], self._names[row], float(sim))

    def best_match(self, embedding: np.ndarray) -> Match | None:
        """Closest registered student, whatever the score. None if the gallery is empty."""
        if not self._vectors:
            return None
        sims, order, _, _ = self._sims(embedding)
        best = sims.max()
        row = int(order[np.flatnonzero(sims == best)].min())  # first added row on a tie
        return self._row_match(row, best)

    def _student_best(self, sims, order, starts, s: int, value) -> Match:
        """Match for student s: its first added row reaching `value`."""
        end = starts[s + 1] if s + 1 < len(starts) else len(sims)
        rows = order[starts[s]:end][sims[starts[s]:end] == value]
        return self._row_match(int(rows.min()), value)

    def top_two(self, embedding: np.ndarray) -> tuple[Match | None, Match | None]:
        """Best and second-best DIFFERENT students (each student's closest embedding)."""
        if not self._vectors:
            return None, None
        sims, order, starts, _ = self._sims(embedding)
        per_student = np.maximum.reduceat(sims, starts)
        if len(per_student) == 1:
            return self._student_best(sims, order, starts, 0, per_student[0]), None
        # argpartition finds the 2nd-highest score; ties go to the student seen first.
        kth = per_student[np.argpartition(per_student, -2)[-2]]
        candidates = np.flatnonzero(per_student >= kth)
        ranked = sorted(candidates.tolist(), key=lambda s: (-per_student[s], s))[:2]
        return tuple(self._student_best(sims, order, starts, s, per_student[s]) for s in ranked)

    def identify(self, embedding: np.ndarray, threshold: float = MATCH_COSINE) -> Match | None:
        """The matching student, or None (unknown person) if below the threshold."""
        best = self.best_match(embedding)
        return best if best is not None and best.similarity >= threshold else None

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write a temp file, then swap it in: a running camera never reads half a file.
        tmp = path.with_name(path.stem + ".tmp.npz")
        np.savez_compressed(
            tmp,
            embeddings=np.stack(self._vectors) if self._vectors else np.zeros((0, 0), np.float32),
            codes=np.array(self._codes, dtype=str),
            names=np.array(self._names, dtype=str),
        )
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "Gallery":
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(f"Gallery not found: {path}. Run: python -m ai_engine.enroll")
        gallery = cls()
        with np.load(path, allow_pickle=False) as data:
            for code, name, vec in zip(data["codes"], data["names"], data["embeddings"]):
                gallery.add(str(code), str(name), vec)
        return gallery


class GalleryWatcher:
    """Reloads the gallery file when it changes on disk (e.g. after camera enrollment), so
    the running camera picks up new students without a restart. current() costs one
    os.stat at most every `every` seconds."""

    def __init__(self, path: Path, gallery: Gallery, every: float = 5.0) -> None:
        import time

        self._time = time.monotonic
        self.path = Path(path)
        self.gallery = gallery
        self.every = every
        self._checked = self._time()
        self._mtime = self._stat()

    def _stat(self) -> float | None:
        try:
            return self.path.stat().st_mtime
        except OSError:
            return None

    def current(self) -> tuple[Gallery, bool]:
        """(gallery, reloaded_now)."""
        now = self._time()
        if now - self._checked < self.every:
            return self.gallery, False
        self._checked = now
        mtime = self._stat()
        if mtime is None or mtime == self._mtime:
            return self.gallery, False
        try:
            fresh = Gallery.load(self.path)
        except (OSError, ValueError, KeyError):
            return self.gallery, False  # half-written file: try again next time
        self._mtime, self.gallery = mtime, fresh
        return fresh, True
