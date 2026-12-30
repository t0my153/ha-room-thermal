"""Pure calendar schedule helpers for v1.1.0 calendar/presence control.

No Home Assistant imports: parsing, fallback week standard, house-mode
precedence and write/pause decisions stay deterministic and testable offline.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Callable, Iterable, Mapping

try:
    from .hessen_holidays import is_school_holiday
    from .presence import (
        ABSENCE_TAG_SCHOOL,
        ABSENCE_TAG_WORK,
        AbsenceEvent,
        parse_event_title,
    )
except ImportError:  # loaded flat from the component directory in tests
    from hessen_holidays import is_school_holiday
    from presence import (
        ABSENCE_TAG_SCHOOL,
        ABSENCE_TAG_WORK,
        AbsenceEvent,
        parse_event_title,
    )

TAG_FERIEN = "Ferien"
TAG_URLAUB = "Urlaub"

HOUSE_MODE_ZUHAUSE = "zuhause"
HOUSE_MODE_ABWESEND = "abwesend"
HOUSE_MODE_NACHT = "nacht"
HOUSE_MODE_URLAUB = "urlaub"
HOUSE_MODES = (
    HOUSE_MODE_ZUHAUSE,
    HOUSE_MODE_ABWESEND,
    HOUSE_MODE_NACHT,
    HOUSE_MODE_URLAUB,
)

HOUSE_MODE_OVERRIDE_ENTITY = "input_boolean.heizung_zeitplan_ubersteuern"
LEGACY_HOUSE_MODE_AUTOMATIONS: tuple[str, ...] = (
    "automation.heizung_zeitplan_haus_modus",
)

# Fallback week standard (minutes after local midnight)
NIGHT_START_MIN = 22 * 60 + 30  # 22:30
NIGHT_END_MIN = 5 * 60 + 30  # 05:30
ABSENT_START_MIN = 7 * 60 + 30  # 07:30
ABSENT_END_MIN = 15 * 60 + 30  # 15:30
ABSENT_WEEKDAYS = (0, 1, 2)  # Monday, Tuesday, Wednesday

_GLOBAL_TITLE_RE = re.compile(
    r"^\s*(ferien|urlaub)(?:(?:\s*[:\-\u2013\u2014]\s*|\s+)(.*?))?\s*$",
    re.IGNORECASE,
)
_GLOBAL_TAGS = {
    TAG_FERIEN.casefold(): TAG_FERIEN,
    TAG_URLAUB.casefold(): TAG_URLAUB,
}


def parse_schedule_title(title: str) -> tuple[str, str] | None:
    """Parse a calendar title into (canonical tag, detail).

    Work/school entries keep the existing contract: ('Arbeit', person) and
    ('Schule', person). Global entries return ('Ferien', optional suffix) and
    ('Urlaub', optional suffix) where the suffix may be an empty string.
    """
    if not isinstance(title, str):
        return None
    person_entry = parse_event_title(title)
    if person_entry is not None:
        return person_entry
    match = _GLOBAL_TITLE_RE.match(title)
    if match is None:
        return None
    tag = _GLOBAL_TAGS.get(match.group(1).casefold())
    if tag is None:
        return None
    detail = (match.group(2) or "").strip()
    return tag, detail


def _event_active(event: AbsenceEvent, now: datetime) -> bool:
    return bool(event.start <= now < event.end)


def active_global_events(
    now: datetime, events: Iterable[AbsenceEvent], tag: str
) -> tuple[AbsenceEvent, ...]:
    """Return active global events (Ferien/Urlaub) with the given tag."""
    wanted = tag.casefold()
    return tuple(
        event
        for event in events
        if str(event.tag).strip().casefold() == wanted and _event_active(event, now)
    )


def in_night_window(now: datetime) -> bool:
    minutes = now.hour * 60 + now.minute
    return minutes >= NIGHT_START_MIN or minutes < NIGHT_END_MIN


def fallback_house_mode(now: datetime) -> str:
    """Week standard used when no matching calendar entry applies."""
    if in_night_window(now):
        return HOUSE_MODE_NACHT
    minutes = now.hour * 60 + now.minute
    if now.weekday() in ABSENT_WEEKDAYS and ABSENT_START_MIN <= minutes < ABSENT_END_MIN:
        return HOUSE_MODE_ABWESEND
    return HOUSE_MODE_ZUHAUSE


def holiday_flags(
    now: datetime,
    events: Iterable[AbsenceEvent],
    holiday_check: Callable[[Any], bool] = is_school_holiday,
) -> tuple[bool, bool]:
    """Return (ferien_event_active, school_holiday_active)."""
    events = tuple(events)
    ferien_active = bool(active_global_events(now, events, TAG_FERIEN))
    hessen_holiday = bool(holiday_check(now.date()))
    return ferien_active, bool(ferien_active or hessen_holiday)


def adult_work_states(
    now: datetime, events: Iterable[AbsenceEvent], adults: Iterable[str]
) -> tuple[bool, bool]:
    """Return (any_adult_work_active, all_adults_absent_via_work)."""
    adult_keys = [
        str(adult).strip().casefold()
        for adult in adults
        if str(adult).strip()
    ]
    if not adult_keys:
        return False, False
    active_keys = {
        str(event.person).strip().casefold()
        for event in events
        if str(event.tag).strip().casefold() == ABSENCE_TAG_WORK.casefold()
        and _event_active(event, now)
        and str(event.person).strip()
    }
    adult_set = set(adult_keys)
    any_active = bool(adult_set & active_keys)
    all_absent = any_active and all(key in active_keys for key in adult_set)
    return any_active, bool(all_absent)


def evaluate_schedule(
    now: datetime,
    events: Iterable[AbsenceEvent],
    adults: Iterable[str],
    holiday_check: Callable[[Any], bool] = is_school_holiday,
) -> dict[str, Any]:
    """Compute the desired house mode with the agreed v1.1.0 precedence.

    Urlaub > night window (22:30-05:30) > active adult work entries
    (all adults absent -> abwesend, else zuhause) > fallback week standard.
    """
    events = tuple(events)
    ferien_active, school_holiday = holiday_flags(now, events, holiday_check)
    vacation_active = bool(active_global_events(now, events, TAG_URLAUB))
    fallback = fallback_house_mode(now)
    any_work, all_work_absent = adult_work_states(now, events, adults)

    if vacation_active:
        desired = HOUSE_MODE_URLAUB
        source = "calendar_urlaub"
    elif in_night_window(now):
        desired = HOUSE_MODE_NACHT
        source = "night_window"
    elif any_work:
        if all_work_absent:
            desired = HOUSE_MODE_ABWESEND
            source = "calendar_arbeit"
        else:
            desired = HOUSE_MODE_ZUHAUSE
            source = "calendar_arbeit_partial"
    else:
        desired = fallback
        if fallback == HOUSE_MODE_ABWESEND:
            source = "fallback_abwesend"
        else:
            source = "fallback_zuhause"

    return {
        "desired_house_mode": desired,
        "fallback_mode": fallback,
        "mode_source": source,
        "ferien_active": ferien_active,
        "school_holiday": school_holiday,
        "vacation_active": vacation_active,
        "adult_work_active": any_work,
        "all_adults_absent_work": bool(all_work_absent),
        "night_window": in_night_window(now),
    }


def adults_absent(
    presences: Mapping[str, Any] | Iterable[Any], adults: Iterable[str]
) -> bool:
    """True only when there is at least one adult and all adults are absent."""
    items = presences.values() if isinstance(presences, Mapping) else presences
    absent_keys = {
        str(getattr(item, "person", "")).strip().casefold()
        for item in items
        if bool(getattr(item, "absent", False))
    }
    adult_keys = [
        str(adult).strip().casefold()
        for adult in adults
        if str(adult).strip()
    ]
    return bool(adult_keys) and all(key in absent_keys for key in adult_keys)


def derive_adults(
    configured_persons: Iterable[Any],
    mapped_room_persons: Iterable[Any],
) -> tuple[str, ...]:
    """Configured people without a room mapping (presence_person/room name)."""
    configured: list[str] = []
    seen: set[str] = set()
    for raw in configured_persons or ():
        person = str(raw).strip()
        if not person:
            continue
        key = person.casefold()
        if key in seen:
            continue
        seen.add(key)
        configured.append(person)
    mapped = {
        str(raw).strip().casefold()
        for raw in (mapped_room_persons or ())
        if str(raw).strip()
    }
    return tuple(person for person in configured if person.casefold() not in mapped)


def next_events(
    now: datetime,
    events: Iterable[AbsenceEvent],
    horizon_days: int = 7,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Return upcoming/active events within the planning horizon."""
    horizon = now + timedelta(days=horizon_days)
    upcoming = [
        event
        for event in events
        if event.end > now and event.start < horizon
    ]
    upcoming.sort(
        key=lambda event: (
            event.start,
            event.end,
            str(event.tag).casefold(),
            str(event.person).casefold(),
        )
    )
    result: list[dict[str, Any]] = []
    for event in upcoming[: max(0, int(limit))]:
        person = str(event.person).strip()
        note = str(getattr(event, "note", "") or "").strip()
        title = f"{event.tag} {note or person}".strip()
        result.append(
            {
                "tag": event.tag,
                "person": person,
                "note": note,
                "title": title,
                "start": event.start.isoformat(),
                "end": event.end.isoformat(),
                "active": bool(event.start <= now < event.end),
            }
        )
    return result


def plan_house_mode_write(
    *,
    enabled: bool,
    desired: Any,
    current: Any,
    override_on: bool = False,
    blocked: str | None = None,
    calendar_ok: bool = True,
    now_ts: float = 0.0,
    last_write_ts: float | None = None,
    min_interval: float = 300.0,
) -> dict[str, Any]:
    """Decide whether input_select.haus_modus may be written now."""
    desired_mode = str(desired).strip().casefold() if desired is not None else ""
    current_mode = str(current).strip().casefold() if current is not None else ""
    base: dict[str, Any] = {
        "desired": desired_mode,
        "current": current_mode,
        "blocked": None,
        "reason": None,
    }
    if not enabled:
        return {**base, "write": False, "status": "disabled", "reason": "calendar_control_off"}
    if not calendar_ok:
        return {
            **base,
            "write": False,
            "status": "blocked",
            "blocked": "calendar_unavailable",
            "reason": "calendar_unavailable",
        }
    if blocked:
        return {
            **base,
            "write": False,
            "status": "blocked",
            "blocked": str(blocked),
            "reason": str(blocked),
        }
    if desired_mode not in HOUSE_MODES:
        return {
            **base,
            "write": False,
            "status": "blocked",
            "blocked": "invalid_mode",
            "reason": "invalid_mode",
        }
    if override_on:
        return {
            **base,
            "write": False,
            "status": "skipped",
            "reason": "override_active",
        }
    if desired_mode == current_mode:
        return {
            **base,
            "write": False,
            "status": "unchanged",
            "reason": "already_desired",
        }
    if last_write_ts is not None and (
        float(now_ts) - float(last_write_ts)
    ) < float(min_interval):
        return {
            **base,
            "write": False,
            "status": "cooldown",
            "reason": "cooldown",
        }
    return {**base, "write": True, "status": "write", "reason": "mode_change"}


def legacy_automation_active(
    states: Mapping[str, str | None],
    automations: Iterable[str] = LEGACY_HOUSE_MODE_AUTOMATIONS,
) -> bool:
    """True when any tracked legacy automation is still ON."""
    for entity_id in automations:
        value = states.get(entity_id)
        if value is not None and str(value).strip().casefold() == "on":
            return True
    return False


def plan_legacy_pause(
    states: Mapping[str, str | None],
    automations: Iterable[str] = LEGACY_HOUSE_MODE_AUTOMATIONS,
) -> dict[str, tuple[str, ...]]:
    """Legacy automations that are ON and need to be paused."""
    pause: list[str] = []
    skip: list[str] = []
    for entity_id in automations:
        value = states.get(entity_id)
        if value is not None and str(value).strip().casefold() == "on":
            pause.append(entity_id)
        else:
            skip.append(entity_id)
    return {"pause": tuple(pause), "skip": tuple(skip)}


def plan_legacy_restore(
    paused: Iterable[str],
    states: Mapping[str, str | None],
    automations: Iterable[str] = LEGACY_HOUSE_MODE_AUTOMATIONS,
) -> dict[str, tuple[str, ...]]:
    """Paused automations to restore, skipping ones already ON again."""
    allowed = {str(entity_id) for entity_id in automations}
    restore: list[str] = []
    already_on: list[str] = []
    for entity_id in sorted({str(item) for item in paused}):
        if entity_id not in allowed:
            continue
        value = states.get(entity_id)
        if value is not None and str(value).strip().casefold() == "on":
            already_on.append(entity_id)
        else:
            restore.append(entity_id)
    return {"restore": tuple(restore), "already_on": tuple(already_on)}
