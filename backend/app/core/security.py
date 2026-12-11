"""Authentication and roles.

Every request except /health, /dashboard and /auth/login must carry
`Authorization: Bearer <token>`:
  - people (admin, doctor) get a token from POST /auth/login; it expires and logout revokes it;
  - a classroom device (camera) uses its device key ("dev_..."), created by an admin and
    bound to one classroom.
Only SHA-256 hashes of tokens and keys are stored (they are long random strings, so a
fast hash is enough); passwords are hashed with argon2id.

Routes declare who may call them with `Depends(require(ADMIN, DOCTOR, ...))`.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.timeutils import utcnow
from app.database.session import get_db

ADMIN, DOCTOR, DEVICE = "admin", "doctor", "device"
_hasher = PasswordHasher()  # argon2id with the library's recommended parameters


@dataclass(frozen=True)
class Actor:
    role: str  # admin / doctor / device
    name: str
    user_id: int | None = None
    device_id: int | None = None
    classroom_id: int | None = None  # devices only: the one classroom they may act in
    token_id: int | None = None  # people only: the login session (for logout)

    @property
    def is_device(self) -> bool:
        return self.role == DEVICE


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def sha256(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def new_user_token() -> str:
    return "usr_" + secrets.token_urlsafe(32)


def new_device_key() -> str:
    return "dev_" + secrets.token_urlsafe(32)


def _bearer(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AppError("NOT_AUTHENTICATED", "Log in first (Authorization: Bearer <token>).", 401)
    return token.strip()


def get_current_actor(request: Request, db: Session = Depends(get_db)) -> Actor:
    from app.models import AuthToken, Device, User  # here to avoid an import cycle

    token = _bearer(request)
    digest = sha256(token)
    now = utcnow()
    if token.startswith("dev_"):
        device = db.scalar(select(Device).where(Device.key_hash == digest))
        if device is None or not device.is_active:
            raise AppError("INVALID_TOKEN", "Unknown or revoked device key.", 401)
        if device.last_seen_at is None or now - device.last_seen_at > timedelta(seconds=60):
            device.last_seen_at = now  # heartbeat as a side effect, at most once a minute
            db.commit()
        return Actor(DEVICE, device.name, device_id=device.id, classroom_id=device.classroom_id)

    found = db.execute(  # token and user in one query
        select(AuthToken, User).join(User, User.id == AuthToken.user_id).where(AuthToken.token_hash == digest)
    ).first()
    row, user = found if found else (None, None)
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        raise AppError("INVALID_TOKEN", "Session expired or logged out. Log in again.", 401)
    if user is None or not user.is_active:
        raise AppError("INVALID_TOKEN", "This account is disabled.", 401)
    return Actor(user.role.value, user.username, user_id=user.id, token_id=row.id)


def require(*roles: str):
    """Dependency: the caller must be logged in with one of these roles (else 401/403)."""

    def check(actor: Actor = Depends(get_current_actor)) -> Actor:
        if actor.role not in roles:
            raise AppError("FORBIDDEN", f"A {actor.role} may not do this.", 403)
        return actor

    return check


def token_lifetime() -> timedelta:
    return timedelta(hours=get_settings().token_hours)
