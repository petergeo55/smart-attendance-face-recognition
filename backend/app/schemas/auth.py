from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.schemas.common import DbId

Username = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=3,
                                            max_length=64, pattern=r"^[a-z0-9._-]+$")]
Password = Annotated[str, StringConstraints(min_length=8, max_length=200)]
Name64 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class LoginRequest(BaseModel):
    username: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=64)]
    password: Annotated[str, StringConstraints(max_length=200)]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    role: str
    is_active: bool


class LoginResult(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user: UserOut


class Me(BaseModel):
    role: str
    name: str
    user_id: int | None
    device_id: int | None
    classroom_id: int | None


class UserCreate(BaseModel):
    username: Username
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    role: Literal["admin", "doctor"]
    password: Password


class UserUpdate(BaseModel):
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    is_active: bool | None = None
    password: Password | None = None


class DeviceCreate(BaseModel):
    name: Name64
    classroom_id: DbId


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    classroom_id: int
    is_active: bool
    last_seen_at: datetime | None
    created_at: datetime


class DeviceKey(BaseModel):
    """Returned ONCE when a device is created or its key is replaced; only a hash is kept."""

    device: DeviceOut
    key: str
