from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings. Values come from environment variables or backend/.env."""

    # backend/.env by absolute path: scripts run from any folder must use the same database.
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / ".env", extra="ignore")

    app_name: str = "Smart University Attendance"
    database_url: str = "sqlite:///./attendance.db"

    # Business rules (configurable; NOT university-approved yet).
    late_after_minutes: int = 15
    future_tolerance_minutes: int = 5

    # Login: token lifetime, and lockout after repeated wrong passwords.
    token_hours: int = 12
    login_max_failures: int = 5
    login_lockout_minutes: int = 5
    # A lecture may last at most this long (scheduled_end - scheduled_start).
    max_session_hours: int = 8


@lru_cache
def get_settings() -> Settings:
    return Settings()
