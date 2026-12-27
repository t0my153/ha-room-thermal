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

# v0.7.0: ceiling-heating switch actuator and heat-demand helpers.
try:  # allow standalone import from tests (no package context)
    from .const import (
        SWITCH_MIN_OFF_SECONDS,
        SWITCH_MIN_ON_SECONDS,
        TARGET_TOLERANCE,
    )
except ImportError:  # pragma: no cover - tests import this module top-level
    from const import (  # type: ignore[no-redef]
        SWITCH_MIN_OFF_SECONDS,
        SWITCH_MIN_ON_SECONDS,
        TARGET_TOLERANCE,
    )

DEMAND_ON_OFFSET = 0.6
DEMAND_OFF_OFFSET = 0.3


def switch_decision(
    current_on: bool,
    temp: float | None,
    target: float | None,
    allow: bool,
    now: float,
    last_change: float | None = None,
    min_on_seconds: float = SWITCH_MIN_ON_SECONDS,
    min_off_seconds: float = SWITCH_MIN_OFF_SECONDS,
    tolerance: float = TARGET_TOLERANCE,
    passive: bool = False,
) -> bool:
    """Decide the ceiling-heating switch state with hysteresis and min runtimes.

    * Off -> On when temp < target - tolerance.
    * On -> Off when temp >= target.
    * Minimum on/off times are honoured for normal control decisions only.
    * allow=False (control disabled, health red, no target) forces the switch off
      as a fail-safe and bypasses the minimum runtimes.
    * passive=True keeps the circuit hydraulically open while control is off,
      so the ceiling can absorb heat from other rooms without creating demand.
    """
    if passive:
        return True
    if not allow:
        return False
    if temp is None or target is None:
        return False
    if current_on:
        if temp < float(target):
            return True
        if last_change is not None and float(now) - float(last_change) < float(min_on_seconds):
            return True
        return False
    if temp < float(target) - float(tolerance):
        if last_change is not None and float(now) - float(last_change) < float(min_off_seconds):
            return False
        return True
    return False


def demand_decision(
    temp: float | None,
    target: float | None,
    previous_on: bool,
    allow: bool,
) -> bool:
    """Decide whether a room currently needs heat (hysteresis -0.6 K / -0.3 K)."""
    if not allow or temp is None or target is None:
        return False
    if previous_on:
        return float(temp) < float(target) - DEMAND_OFF_OFFSET
    return float(temp) < float(target) - DEMAND_ON_OFFSET
