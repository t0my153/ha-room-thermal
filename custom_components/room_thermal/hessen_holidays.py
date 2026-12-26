"""Static Hessian school-holiday ranges.

Source: schulferien.org (Hessen). Ranges are inclusive. 2030 autumn and
Christmas holidays were not yet published there, so they are intentionally
left out instead of being invented.
"""
from __future__ import annotations

from datetime import date, datetime

HESSE_SCHOOL_HOLIDAYS: tuple[tuple[date, date], ...] = (
    (date(2025, 12, 22), date(2026, 1, 10)),
    (date(2026, 3, 30), date(2026, 4, 10)),
    (date(2026, 6, 29), date(2026, 8, 7)),
    (date(2026, 10, 5), date(2026, 10, 17)),
    (date(2026, 12, 23), date(2027, 1, 12)),
    (date(2027, 3, 22), date(2027, 4, 2)),
    (date(2027, 6, 28), date(2027, 8, 6)),
    (date(2027, 10, 4), date(2027, 10, 16)),
    (date(2027, 12, 23), date(2028, 1, 11)),
    (date(2028, 4, 3), date(2028, 4, 14)),
    (date(2028, 7, 3), date(2028, 8, 11)),
    (date(2028, 10, 9), date(2028, 10, 20)),
    (date(2028, 12, 27), date(2029, 1, 12)),
    (date(2029, 3, 29), date(2029, 4, 13)),
    (date(2029, 7, 16), date(2029, 8, 24)),
    (date(2029, 10, 15), date(2029, 10, 26)),
    (date(2029, 12, 24), date(2030, 1, 11)),
    (date(2030, 4, 6), date(2030, 4, 22)),
    (date(2030, 7, 22), date(2030, 8, 30)),
)


def is_school_holiday(day: date) -> bool:
    """Return True when *day* falls inside a published Hesse holiday range."""
    if isinstance(day, datetime):
        day = day.date()
    return any(start <= day <= end for start, end in HESSE_SCHOOL_HOLIDAYS)
