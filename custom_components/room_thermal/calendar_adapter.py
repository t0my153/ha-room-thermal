"""Adapter from Home Assistant calendar.get_events payloads to AbsenceEvent."""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

try:
    from .presence import ABSENCE_TAGS, AbsenceEvent
    from .presence_schedule import parse_schedule_title
except ImportError:  # loaded flat from the component directory in tests
    from presence import ABSENCE_TAGS, AbsenceEvent
    from presence_schedule import parse_schedule_title

_LOGGER = logging.getLogger(__name__)


def _parse_start_end(value: Any, tzinfo) -> datetime | None:
    """Return a datetime for an ISO date or datetime value."""
    if isinstance(value, dict):
        value = value.get("dateTime") or value.get("date")
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if len(raw) == 10:
        try:
            day = date.fromisoformat(raw)
        except ValueError:
            pass
        else:
            return datetime(day.year, day.month, day.day, tzinfo=tzinfo)
    text = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tzinfo)
    elif tzinfo is not None:
        parsed = parsed.astimezone(tzinfo)
    return parsed


def parse_calendar_payload(payload: dict, entity_id: str, tzinfo) -> list[AbsenceEvent]:
    """Convert a calendar.get_events response into AbsenceEvents.

    Malformed entries and events without an Arbeit/Schule tag are ignored.
    All-day (date-only) events run from local midnight to the next midnight.
    """
    if not isinstance(payload, dict):
        return []
    entity_payload = payload.get(entity_id)
    if not isinstance(entity_payload, dict):
        entity_payload = payload if "events" in payload else None
    if not isinstance(entity_payload, dict):
        return []
    raw_events = entity_payload.get("events")
    if not isinstance(raw_events, list):
        return []

    result: list[AbsenceEvent] = []
    for raw in raw_events:
        try:
            if not isinstance(raw, dict):
                continue
            parsed_title = parse_schedule_title(raw.get("summary", raw.get("title", "")))
            if parsed_title is None:
                continue
            tag, detail = parsed_title
            if tag in ABSENCE_TAGS:
                person, note = detail, ""
            else:
                person, note = "", detail
            start_info = _parse_start_end(raw.get("start"), tzinfo)
            end_info = _parse_start_end(raw.get("end"), tzinfo)
            if start_info is None or end_info is None:
                continue
            start = start_info
            end = end_info
            if end <= start:
                continue
            result.append(
                AbsenceEvent(person=person, tag=tag, start=start, end=end, note=note)
            )
        except Exception:  # noqa: BLE001 - one bad event must not break parsing
            continue
    return result


async def fetch_calendar_events(hass, entity_id, start, end, tzinfo) -> list[AbsenceEvent]:
    """Call calendar.get_events defensively; return [] when unavailable."""
    if hass is None or not entity_id:
        return []
    try:
        response = await hass.services.async_call(
            "calendar",
            "get_events",
            {
                "start_date_time": start.isoformat() if hasattr(start, "isoformat") else start,
                "end_date_time": end.isoformat() if hasattr(end, "isoformat") else end,
            },
            target={"entity_id": entity_id},
            blocking=True,
            return_response=True,
        )
    except Exception as err:  # noqa: BLE001 - unavailable service/entity
        _LOGGER.debug("calendar.get_events failed for %s: %s", entity_id, err)
        return []
    if not response:
        return []
    try:
        return parse_calendar_payload(response, entity_id, tzinfo)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("calendar payload parse failed for %s: %s", entity_id, err)
        return []
