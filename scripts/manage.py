"""Accounts and camera keys, straight in the database (works before anyone can log in).

Run from the project folder:

    python scripts/manage.py create-admin                 asks for a username and a password
    python scripts/manage.py create-user --role doctor    same, for a doctor
    python scripts/manage.py users                        list accounts
    python scripts/manage.py create-device --room "Class 204" [--name camera-204]
                                                          new camera key, saved to
                                                          ai_engine/data/device.key
    python scripts/manage.py devices                      list cameras

The password is typed by you (hidden) and never printed. A device key is shown only once
(it is stored as a hash), so the command writes it straight to the key file the camera reads.
"""

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.core.errors import AppError  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.models import Classroom, Device, Role, User  # noqa: E402
from app.services.auth import create_device, create_user, replace_device_key  # noqa: E402

KEY_FILE = ROOT / "ai_engine" / "data" / "device.key"


def ask_password() -> str:
    while True:
        first = getpass.getpass("Password (at least 8 characters, hidden): ")
        if len(first) < 8:
            print("Too short.")
            continue
        if getpass.getpass("Same password again: ") != first:
            print("They do not match, try again.")
            continue
        return first


def cmd_create_user(role: str) -> int:
    username = input("Username (letters, digits, . _ -): ").strip().lower()
    full_name = input("Full name: ").strip() or username
    password = ask_password()
    with SessionLocal() as db:
        try:
            user = create_user(db, username, full_name, role, password)
        except AppError as error:
            print("ERROR:", error.message)
            return 1
    print(f"Created {role} '{user.username}'. Log in at http://127.0.0.1:8000/dashboard")
    return 0


def cmd_users() -> int:
    with SessionLocal() as db:
        for u in db.scalars(select(User).order_by(User.username)):
            print(f"  {u.id:>3}  {u.username:<20} {u.role.value:<7} {'active' if u.is_active else 'DISABLED'}  {u.full_name}")
    return 0


def save_key(key: str) -> None:
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    KEY_FILE.write_text(key, encoding="utf-8")


def cmd_create_device(room: str | None, name: str | None, replace: bool) -> int:
    with SessionLocal() as db:
        if room is None:
            classroom = db.scalar(select(Classroom).where(Classroom.is_active.is_(True)).order_by(Classroom.id))
            room = classroom.name if classroom else "(none)"
        else:
            classroom = db.scalar(select(Classroom).where(Classroom.name == room))
        if classroom is None:
            names = ", ".join(c.name for c in db.scalars(select(Classroom))) or "none yet"
            print(f"ERROR: classroom '{room}' not found (classrooms: {names})")
            return 1
        name = name or f"camera-{classroom.name.lower().replace(' ', '-')}"
        existing = db.scalar(select(Device).where(Device.name == name))
        if existing is not None:
            if not replace:
                print(f"ERROR: device '{name}' exists. Use --replace to give it a new key.")
                return 1
            key = replace_device_key(db, existing)
        else:
            try:
                _, key = create_device(db, name, classroom.id)
            except AppError as error:
                print("ERROR:", error.message)
                return 1
    save_key(key)
    print(f"Device '{name}' in '{room}': key saved to {KEY_FILE} (the camera reads it from there).")
    return 0


def cmd_close_open() -> int:
    from app.models import LectureSession, SessionStatus
    from app.services.sessions import close_session

    with SessionLocal() as db:
        ids = list(db.scalars(select(LectureSession.id).where(LectureSession.status == SessionStatus.OPEN)))
        for session_id in ids:
            closed = close_session(db, session_id)
            print(f"Lecture #{closed.id} {closed.title}: closed")
    if not ids:
        print("Lectures: none open")
    return 0


def cmd_devices() -> int:
    with SessionLocal() as db:
        for d in db.scalars(select(Device).order_by(Device.name)):
            seen = d.last_seen_at.astimezone().strftime("%Y-%m-%d %H:%M") if d.last_seen_at else "never"
            print(f"  {d.id:>3}  {d.name:<24} room #{d.classroom_id:<3} {'active' if d.is_active else 'REVOKED'}  last seen {seen}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Accounts and camera keys.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create-admin")
    user = sub.add_parser("create-user")
    user.add_argument("--role", choices=["admin", "doctor"], default="doctor")
    sub.add_parser("users")
    device = sub.add_parser("create-device")
    device.add_argument("--room", help="classroom name (default: the first classroom)")
    device.add_argument("--name")
    device.add_argument("--replace", action="store_true", help="new key for an existing device")
    sub.add_parser("devices")
    sub.add_parser("close-open-lectures", help="close every open lecture (used by Stop Demo)")
    sub.add_parser("has-admin", help="exit code 0 if an active admin exists")
    args = parser.parse_args()

    if args.command == "create-admin":
        return cmd_create_user("admin")
    if args.command == "create-user":
        return cmd_create_user(args.role)
    if args.command == "users":
        return cmd_users()
    if args.command == "create-device":
        return cmd_create_device(args.room, args.name, args.replace)
    if args.command == "close-open-lectures":
        return cmd_close_open()
    if args.command == "has-admin":
        with SessionLocal() as db:
            found = db.scalar(select(User).where(User.role == Role.ADMIN, User.is_active.is_(True)))
        return 0 if found else 1
    return cmd_devices()


if __name__ == "__main__":
    sys.exit(main())
