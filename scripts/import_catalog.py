"""Import courses, classrooms and enrollments from CSV files into the database.

Files (UTF-8, first row is the header). Any file that does not exist is skipped:

    scripts/courses.csv       code,name
                              CS101,Computer Science
    scripts/classrooms.csv    name,building,capacity          (building/capacity optional)
                              Room 204,Main,60
    scripts/enrollments.csv   course_code,student_code
                              CS101,20260002

Run it from the backend/ folder, after `alembic upgrade head` and import_students.py:

    python ../scripts/import_catalog.py
    python ../scripts/import_catalog.py --dir ../scripts/other_term

Existing rows are skipped, so it is safe to run again after adding lines.
Course codes are stored in UPPER case (cs101 -> CS101).
"""

import argparse
import csv
import sys
from pathlib import Path

# Make the backend package importable no matter where the script is launched from.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import select  # noqa: E402

from app.database.session import SessionLocal  # noqa: E402
from app.models import Classroom, Course, Enrollment, Student  # noqa: E402

SCRIPTS_DIR = Path(__file__).resolve().parent


def read_rows(path: Path, required: set[str]):
    """Yield (line_no, row) with stripped values; None if the header is wrong."""
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or required - {f.strip() for f in reader.fieldnames}:
            print(f"ERROR: {path.name}: header must contain: {','.join(sorted(required))}")
            return None
        return [
            (n, {k.strip(): (v or "").strip() for k, v in row.items() if k})
            for n, row in enumerate(reader, start=2)
            if any((v or "").strip() for v in row.values())
        ]


def import_courses(db, path: Path) -> int:
    rows = read_rows(path, {"code", "name"})
    if rows is None:
        return 1
    added = skipped = errors = 0
    for n, row in rows:
        code, name = row["code"].upper(), row["name"]
        if not code or not name:
            print(f"{path.name} line {n}: skipped (missing code or name)")
            errors += 1
        elif db.scalar(select(Course.id).where(Course.code == code)) is not None:
            skipped += 1
        else:
            db.add(Course(code=code, name=name))
            db.flush()
            added += 1
    print(f"courses:     {added} added, {skipped} already existed, {errors} invalid")
    return 1 if errors else 0


def import_classrooms(db, path: Path) -> int:
    rows = read_rows(path, {"name"})
    if rows is None:
        return 1
    added = skipped = errors = 0
    for n, row in rows:
        name, capacity = row["name"], row.get("capacity", "")
        if not name or (capacity and not capacity.isdigit()):
            print(f"{path.name} line {n}: skipped (missing name or capacity is not a number)")
            errors += 1
        elif db.scalar(select(Classroom.id).where(Classroom.name == name)) is not None:
            skipped += 1
        else:
            db.add(Classroom(name=name, building=row.get("building") or None,
                             capacity=int(capacity) if capacity else None))
            db.flush()
            added += 1
    print(f"classrooms:  {added} added, {skipped} already existed, {errors} invalid")
    return 1 if errors else 0


def import_enrollments(db, path: Path) -> int:
    rows = read_rows(path, {"course_code", "student_code"})
    if rows is None:
        return 1
    courses = {c.code: c.id for c in db.scalars(select(Course))}
    students = {s.student_code: s.id for s in db.scalars(select(Student))}
    existing = {(s, c) for s, c in db.execute(select(Enrollment.student_id, Enrollment.course_id))}
    added = skipped = errors = 0
    for n, row in rows:
        course_id = courses.get(row["course_code"].upper())
        student_id = students.get(row["student_code"])
        if course_id is None or student_id is None:
            what = "course" if course_id is None else "student"
            print(f"{path.name} line {n}: skipped (unknown {what}: {row['course_code']},{row['student_code']})")
            errors += 1
        elif (student_id, course_id) in existing:
            skipped += 1
        else:
            db.add(Enrollment(student_id=student_id, course_id=course_id))
            existing.add((student_id, course_id))
            added += 1
    print(f"enrollments: {added} added, {skipped} already existed, {errors} invalid")
    return 1 if errors else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, default=SCRIPTS_DIR, help="folder with the CSV files")
    args = parser.parse_args()

    steps = [("courses.csv", import_courses), ("classrooms.csv", import_classrooms),
             ("enrollments.csv", import_enrollments)]
    found = [(args.dir / name, fn) for name, fn in steps if (args.dir / name).is_file()]
    if not found:
        print(f"No courses.csv, classrooms.csv or enrollments.csv in {args.dir}")
        return 1

    status = 0
    with SessionLocal() as db:
        for path, fn in found:
            status |= fn(db, path)
        db.commit()
    return status


if __name__ == "__main__":
    sys.exit(main())
