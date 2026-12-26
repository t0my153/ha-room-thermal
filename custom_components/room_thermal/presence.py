"""Tag-based per-person absence detection.

Pure standard library: no Home Assistant imports so the logic stays testable
offline. People are separated by name; tags are shared (Arbeit, Schule).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, Iterable, Mapping

ABSENCE_TAG_WORK = "Arbeit"
ABSENCE_TAG_SCHOOL = "Schule"
ABSENCE_TAGS: tuple[str, ...] = (ABSENCE_TAG_WORK, ABSENCE_TAG_SCHOOL)

_TITLE_RE = re.compile(
    r"^\s*(arbeit|schule)(?:\s*[:\-\u2013\u2014]\s*|\s+)(.+?)\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AbsenceEvent:
    person: str
    tag: str
    start: datetime
    end: datetime


def parse_event_title(title: str) -> tuple[str, str] | None:
    """Parse titles like 'Arbeit Person A', 'Schule: Person B', 'Schule - Person B'.

    Returns (canonical tag, trimmed person) or None for unknown tags / empty
    person names.
    """
    if not isinstance(title, str):
        return None
    match = _TITLE_RE.match(title)
    if match is None:
        return None
    tag = match.group(1).casefold()
    person = match.group(2).strip()
    if not person:
        return None
    if tag == ABSENCE_TAG_WORK.casefold():
        return ABSENCE_TAG_WORK, person
    if tag == ABSENCE_TAG_SCHOOL.casefold():
        return ABSENCE_TAG_SCHOOL, person
    return None


def parse_persons(value: Any) -> tuple[str, ...]:
    """Parse a comma/semicolon separated person list.

    Names are stripped, empty entries ignored and duplicates removed
    case-insensitively while keeping the first spelling.
    """
    if value is None:
        return ()
    if isinstance(value, str):
        raw_parts: list[Any] = re.split(r"[,;]", value)
    elif isinstance(value, (list, tuple, set, frozenset)):
        raw_parts = [item for item in value if item is not None]
    else:
        raw_parts = [value]
    seen: set[str] = set()
    result: list[str] = []
    for raw in raw_parts:
        person = str(raw).strip()
        if not person:
            continue
        key = person.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(person)
    return tuple(result)


@dataclass(frozen=True)
class PersonPresence:
    person: str
    absent: bool
    tags: tuple[str, ...]
    events: tuple[AbsenceEvent, ...]


def _event_sort_key(event: AbsenceEvent) -> tuple:
    return (event.start, event.end, event.tag, event.person.casefold())


def evaluate_presence(
    now: datetime,
    events: Iterable[AbsenceEvent],
    school_holiday_check: Callable[[date], bool],
    persons: Iterable[str] | None = None,
) -> dict[str, PersonPresence]:
    """Evaluate current presence per person from tagged calendar events.

    A person counts as absent when at least one event is active
    (start <= now < end) and not suppressed by the school-holiday rule.
    Every person appearing in *events* or configured in *persons* is
    returned, even when present.
    """
    holiday = bool(school_holiday_check(now.date()))
    display_names: dict[str, str] = {}
    active_events: dict[str, list[AbsenceEvent]] = {}

    if persons is not None:
        for name in persons:
            person = str(name).strip()
            if not person:
                continue
            key = person.casefold()
            display_names.setdefault(key, person)
            active_events.setdefault(key, [])

    for event in events:
        person = (event.person or "").strip()
        if not person:
            continue
        key = person.casefold()
        display_names.setdefault(key, person)
        active_events.setdefault(key, [])
        if not (event.start <= now < event.end):
            continue
        if event.tag == ABSENCE_TAG_SCHOOL and holiday:
            continue
        active_events[key].append(event)

    result: dict[str, PersonPresence] = {}
    for key in sorted(display_names):
        person_events = sorted(active_events.get(key, []), key=_event_sort_key)
        tag_order = {tag: index for index, tag in enumerate(ABSENCE_TAGS)}
        tags = tuple(
            sorted({event.tag for event in person_events}, key=lambda t: (tag_order.get(t, 99), t))
        )
        result[display_names[key]] = PersonPresence(
            person=display_names[key],
            absent=bool(person_events),
            tags=tags,
            events=tuple(person_events),
        )
    return result


def all_absences(presences: Mapping[str, PersonPresence] | Iterable[PersonPresence]) -> bool:
    """True only when there is at least one person and all of them are absent."""
    if isinstance(presences, Mapping):
        items = list(presences.values())
    else:
        items = list(presences)
    return bool(items) and all(item.absent for item in items)
