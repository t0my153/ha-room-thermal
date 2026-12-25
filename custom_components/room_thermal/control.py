"""Pure schedule and preheat helpers for Raum-Thermik (no Home Assistant imports)."""
from __future__ import annotations

import re

_HHMM_RE = re.compile(r"^(\d{1,2}):(\d{2})$")

MINUTES_PER_DAY = 1440


def parse_hhmm(value: object) -> int:
    """Parse "HH:MM" (or "24:00" as end of day) into minutes 0..1440."""
    if not isinstance(value, str):
        raise ValueError(f"invalid time: {value!r}")
    match = _HHMM_RE.match(value.strip())
    if not match:
        raise ValueError(f"invalid time: {value!r}")
    hours = int(match.group(1))
    minutes = int(match.group(2))
    if minutes > 59:
        raise ValueError(f"invalid minutes: {value!r}")
    total = hours * 60 + minutes
    if total > MINUTES_PER_DAY:
        raise ValueError(f"time out of range: {value!r}")
    if hours == 24 and minutes != 0:
        raise ValueError(f"invalid time: {value!r}")
    return total


def in_window(minute: int, start: int, end: int) -> bool:
    """Return True if minute lies inside [start, end); start==end means whole day."""
    if start == end:
        return True
    current = int(minute) % MINUTES_PER_DAY
    if start < end:
        return start <= current < end
    # Window crosses midnight.
    return current >= start or current < end


def _day_bounds(day: int, wd_start: int, wd_end: int, we_start: int, we_end: int) -> tuple[int, int]:
    if int(day) % 7 >= 5:
        return we_start, we_end
    return wd_start, wd_end


def next_window_start_min(
    now_min: int,
    weekday: int,
    wd_start: int,
    wd_end: int,
    we_start: int,
    we_end: int,
) -> int | None:
    """Minutes until the next comfort window start, or None if currently inside one."""
    current = int(now_min) % MINUTES_PER_DAY
    day = int(weekday) % 7
    start, end = _day_bounds(day, wd_start, wd_end, we_start, we_end)
    if in_window(current, start, end):
        return None
    if current < start:
        return start - current
    next_start, _ = _day_bounds(day + 1, wd_start, wd_end, we_start, we_end)
    return MINUTES_PER_DAY - current + next_start


def preheat_lead(
    diff_k: float | None,
    heat_rate: float | None,
    safety_margin_min: float,
    max_lead_min: float,
) -> float | None:
    """Return required preheat lead time in minutes, or None if impossible/unknown."""
    if heat_rate is None or heat_rate <= 0.1:
        return None
    if diff_k is None or diff_k <= 0.2:
        return None
    lead = float(diff_k) / float(heat_rate) * 60.0 + float(safety_margin_min)
    return min(float(max_lead_min), lead)
