"""Users, login sessions and device keys (shared by the API and scripts/manage.py)."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import (
    hash_password,
    new_device_key,
    new_user_token,
    sha256,
    token_lifetime,
    verify_password,
)
from app.core.timeutils import utcnow
from app.models import AuthToken, Classroom, Device, Role, User

# Checked when the username does not exist, so a wrong username takes as long as a
# wrong password (no timing hint about which usernames exist).
_DUMMY_HASH = hash_password("not-a-real-password")


def create_user(db: Session, username: str, full_name: str, role: str, password: str) -> User:
    user = User(username=username, full_name=full_name, role=Role(role), password_hash=hash_password(password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError("USERNAME_EXISTS", f"Username '{username}' already exists.", 409)
    db.refresh(user)
    return user


def login(db: Session, username: str, password: str) -> tuple[str, AuthToken, User]:
    settings = get_settings()
    now = utcnow()
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        verify_password(_DUMMY_HASH, password)
        raise AppError("LOGIN_FAILED", "Wrong username or password.", 401)
    if user.locked_until is not None and user.locked_until > now:
        raise AppError("ACCOUNT_LOCKED", "Too many wrong passwords. Try again in a few minutes.", 429)
    if not verify_password(user.password_hash, password) or not user.is_active:
        user.failed_logins += 1
        if user.failed_logins >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_logins = 0
        db.commit()
        raise AppError("LOGIN_FAILED", "Wrong username or password.", 401)
    user.failed_logins, user.locked_until = 0, None
    token = new_user_token()
    row = AuthToken(token_hash=sha256(token), user_id=user.id, expires_at=now + token_lifetime())
    db.add(row)
    db.commit()
    db.refresh(row)
    return token, row, user


def logout(db: Session, token_id: int) -> None:
    row = db.get(AuthToken, token_id)
    if row is not None and row.revoked_at is None:
        row.revoked_at = utcnow()
        db.commit()


def revoke_all(db: Session, user_id: int) -> None:
    """Log the user out everywhere (password change, account disabled)."""
    now = utcnow()
    for row in db.scalars(select(AuthToken).where(AuthToken.user_id == user_id, AuthToken.revoked_at.is_(None))):
        row.revoked_at = now
    db.commit()


def create_device(db: Session, name: str, classroom_id: int) -> tuple[Device, str]:
    if db.get(Classroom, classroom_id) is None:
        raise AppError("CLASSROOM_NOT_FOUND", f"Classroom {classroom_id} not found.", 404)
    key = new_device_key()
    device = Device(name=name, classroom_id=classroom_id, key_hash=sha256(key))
    db.add(device)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError("DEVICE_NAME_EXISTS", f"Device '{name}' already exists.", 409)
    db.refresh(device)
    return device, key


def replace_device_key(db: Session, device: Device) -> str:
    """New key; the old one stops working immediately."""
    key = new_device_key()
    device.key_hash, device.is_active = sha256(key), True
    db.commit()
    return key
