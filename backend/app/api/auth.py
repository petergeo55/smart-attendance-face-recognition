from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.params import PathId
from app.core.errors import AppError
from app.core.security import ADMIN, DEVICE, Actor, get_current_actor, hash_password, require
from app.database.session import get_db
from app.models import Device, User
from app.schemas.auth import (
    DeviceCreate,
    DeviceKey,
    DeviceOut,
    LoginRequest,
    LoginResult,
    Me,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.services import auth as auth_service

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=LoginResult)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    """Username + password -> a bearer token (expires; POST /auth/logout revokes it).
    Five wrong passwords lock the account for a few minutes."""
    token, row, user = auth_service.login(db, payload.username, payload.password)
    return LoginResult(access_token=token, expires_at=row.expires_at, user=UserOut.model_validate(user))


@router.post("/auth/logout", status_code=204)
def logout(actor: Actor = Depends(get_current_actor), db: Session = Depends(get_db)):
    if actor.token_id is not None:
        auth_service.logout(db, actor.token_id)
    return Response(status_code=204)


@router.get("/auth/me", response_model=Me)
def me(actor: Actor = Depends(get_current_actor)):
    return Me(role=actor.role, name=actor.name, user_id=actor.user_id, device_id=actor.device_id,
              classroom_id=actor.classroom_id)


# ---- users (admin) -------------------------------------------------------------------------

@router.get("/users", response_model=list[UserOut], dependencies=[Depends(require(ADMIN))])
def list_users(db: Session = Depends(get_db)):
    return list(db.scalars(select(User).order_by(User.username)))


@router.post("/users", response_model=UserOut, status_code=201, dependencies=[Depends(require(ADMIN))])
def create_user(payload: UserCreate, db: Session = Depends(get_db)):
    return auth_service.create_user(db, payload.username, payload.full_name, payload.role, payload.password)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: PathId, payload: UserUpdate, actor: Actor = Depends(require(ADMIN)),
                db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise AppError("USER_NOT_FOUND", f"User {user_id} not found.", 404)
    if payload.is_active is False and user.id == actor.user_id:
        raise AppError("CANNOT_DISABLE_SELF", "You cannot disable your own account.", 409)
    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)
    if payload.is_active is not None:
        user.is_active = payload.is_active
    db.commit()
    if payload.password is not None or payload.is_active is False:
        auth_service.revoke_all(db, user.id)  # old sessions stop working
    db.refresh(user)
    return user


# ---- devices -------------------------------------------------------------------------------

@router.get("/devices", response_model=list[DeviceOut], dependencies=[Depends(require(ADMIN))])
def list_devices(db: Session = Depends(get_db)):
    return list(db.scalars(select(Device).order_by(Device.name)))


@router.post("/devices", response_model=DeviceKey, status_code=201, dependencies=[Depends(require(ADMIN))])
def create_device(payload: DeviceCreate, db: Session = Depends(get_db)):
    """The key is shown ONLY in this answer: put it on the camera (DEVICE_KEY)."""
    device, key = auth_service.create_device(db, payload.name, payload.classroom_id)
    return DeviceKey(device=DeviceOut.model_validate(device), key=key)


@router.post("/devices/{device_id}/key", response_model=DeviceKey, dependencies=[Depends(require(ADMIN))])
def replace_key(device_id: PathId, db: Session = Depends(get_db)):
    device = db.get(Device, device_id)
    if device is None:
        raise AppError("DEVICE_NOT_FOUND", f"Device {device_id} not found.", 404)
    key = auth_service.replace_device_key(db, device)
    db.refresh(device)
    return DeviceKey(device=DeviceOut.model_validate(device), key=key)


@router.post("/devices/{device_id}/revoke", response_model=DeviceOut, dependencies=[Depends(require(ADMIN))])
def revoke_device(device_id: PathId, db: Session = Depends(get_db)):
    device = db.get(Device, device_id)
    if device is None:
        raise AppError("DEVICE_NOT_FOUND", f"Device {device_id} not found.", 404)
    device.is_active = False
    db.commit()
    db.refresh(device)
    return device


@router.post("/devices/heartbeat", response_model=Me)
def heartbeat(actor: Actor = Depends(require(DEVICE))):
    """The camera says it is alive (authentication already stored last_seen_at)."""
    return Me(role=actor.role, name=actor.name, user_id=None, device_id=actor.device_id,
              classroom_id=actor.classroom_id)


