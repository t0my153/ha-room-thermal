"""Offline tests for Hesse school-holiday table. Run: python3 -m pytest -q tests/test_hessen_holidays.py"""
import os
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from hessen_holidays import HESSE_SCHOOL_HOLIDAYS, is_school_holiday  # noqa: E402


def test_holiday_table_size():
    assert len(HESSE_SCHOOL_HOLIDAYS) == 19


def test_inside_published_ranges():
    assert is_school_holiday(date(2026, 1, 1))
    assert is_school_holiday(date(2026, 7, 15))
    assert is_school_holiday(date(2029, 10, 20))
    assert is_school_holiday(date(2030, 7, 22))
    assert is_school_holiday(date(2030, 8, 30))


def test_range_boundaries_inclusive():
    assert is_school_holiday(date(2026, 6, 28)) is False
    assert is_school_holiday(date(2026, 6, 29)) is True
    assert is_school_holiday(date(2026, 8, 7)) is True
    assert is_school_holiday(date(2026, 8, 8)) is False
    assert is_school_holiday(date(2026, 3, 30)) is True
    assert is_school_holiday(date(2026, 4, 10)) is True
    assert is_school_holiday(date(2026, 4, 11)) is False


def test_school_days_outside_holidays():
    assert is_school_holiday(date(2025, 12, 21)) is False
    assert is_school_holiday(date(2026, 5, 12)) is False
    assert is_school_holiday(date(2030, 9, 2)) is False


def test_unpublished_2030_ranges_are_not_invented():
    assert is_school_holiday(date(2030, 10, 14)) is False
    assert is_school_holiday(date(2030, 12, 24)) is False


def test_accepts_datetime():
    assert is_school_holiday(datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)) is True


if __name__ == "__main__":
    test_holiday_table_size()
    test_inside_published_ranges()
    test_range_boundaries_inclusive()
    test_school_days_outside_holidays()
    test_unpublished_2030_ranges_are_not_invented()
    test_accepts_datetime()
    print("hessen_holidays tests ok")
