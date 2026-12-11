"""Pure attendance rules (no database, no HTTP).

Kept dependency-free on purpose: the offline edge device must apply exactly the same
rules as the server, so this module is the one that will later be shared by both.
"""

from datetime import datetime, timedelta

from app.models.attendance import AttendanceStatus


def classify_status(
    occurred_at: datetime,
    scheduled_start: datetime,
    late_after_minutes: int,
) -> AttendanceStatus:
    """PRESENT up to and including start + threshold; LATE strictly after."""
    try:
        deadline = scheduled_start + timedelta(minutes=late_after_minutes)
    except OverflowError:
        return AttendanceStatus.PRESENT  # deadline past year 9999: nothing is after it
    return AttendanceStatus.LATE if occurred_at > deadline else AttendanceStatus.PRESENT
