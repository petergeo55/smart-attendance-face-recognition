from datetime import datetime, timedelta, timezone

from app.models import AttendanceStatus
from app.services.rules import classify_status

START = datetime(2026, 11, 12, 8, 0, tzinfo=timezone.utc)


def test_before_start_is_present():
    assert classify_status(START - timedelta(minutes=10), START, 15) == AttendanceStatus.PRESENT


def test_exactly_at_threshold_is_present():
    assert classify_status(START + timedelta(minutes=15), START, 15) == AttendanceStatus.PRESENT


def test_one_second_after_threshold_is_late():
    at = START + timedelta(minutes=15, seconds=1)
    assert classify_status(at, START, 15) == AttendanceStatus.LATE


def test_zero_threshold_means_late_right_after_start():
    assert classify_status(START + timedelta(seconds=1), START, 0) == AttendanceStatus.LATE
