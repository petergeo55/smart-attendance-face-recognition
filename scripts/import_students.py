"""Import students from a CSV file into the database.

CSV format (UTF-8, first row is the header):

    student_code,full_name
    20210001,محمد أحمد
    20210002,Mona Samir

Run it from the backend/ folder, after `alembic upgrade head`:

    python ../scripts/import_students.py ../scripts/students.csv

Existing student codes are skipped, so the script is safe to run more than once.
"""

import csv
import sys
from pathlib import Path

# Make the backend package importable no matter where the script is launched from.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import select  # noqa: E402

from app.database.session import SessionLocal  # noqa: E402
from app.models import Student  # noqa: E402


def main(csv_path: str) -> int:
    path = Path(csv_path)
    if not path.is_file():
        print(f"ERROR: file not found: {path}")
        return 1

    added, skipped, errors = 0, 0, 0
    with path.open(newline="", encoding="utf-8-sig") as handle, SessionLocal() as db:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or {"student_code", "full_name"} - set(reader.fieldnames):
            print("ERROR: the header row must be exactly: student_code,full_name")
            return 1

        for line_no, row in enumerate(reader, start=2):
            code = (row.get("student_code") or "").strip()
            name = (row.get("full_name") or "").strip()
            if not code and not name:
                continue  # blank line
            if not code or not name:
                print(f"line {line_no}: skipped (missing code or name)")
                errors += 1
                continue
            if db.scalar(select(Student).where(Student.student_code == code)) is not None:
                print(f"line {line_no}: {code} already exists, skipped")
                skipped += 1
                continue
            db.add(Student(student_code=code, full_name=name))
            added += 1
        db.commit()

    print(f"Done: {added} added, {skipped} already existed, {errors} invalid rows.")
    return 1 if errors else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
