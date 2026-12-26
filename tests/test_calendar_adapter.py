"""Offline tests for calendar payload adapter. Run: python3 -m pytest -q tests/test_calendar_adapter.py"""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from calendar_adapter import fetch_calendar_events, parse_calendar_payload  # noqa: E402

TZ = timezone(timedelta(hours=1))
ENTITY = "calendar.absences"


class _RaisingServices:
    async def async_call(self, *args, **kwargs):
        raise RuntimeError("entity unavailable")


class _HassRaising:
    services = _RaisingServices()


class _OKServices:
    def __init__(self, response):
        self.response = response
        self.calls = []

    async def async_call(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.response


class _HassOK:
    def __init__(self, response):
        self.services = _OKServices(response)


def test_parse_datetime_and_date_events():
    payload = {
        ENTITY: {
            "events": [
                {
                    "summary": "Arbeit Person A",
                    "start": "2026-05-12T08:00:00+02:00",
                    "end": "2026-05-12T16:00:00+02:00",
                },
                {
                    "summary": "Schule - Person B",
                    "start": "2026-05-12",
                    "end": "2026-05-13",
                },
            ]
        }
    }
    events = parse_calendar_payload(payload, ENTITY, TZ)
    assert len(events) == 2
    assert events[0].tag == "Arbeit" and events[0].person == "Person A"
    assert events[0].start == datetime(2026, 5, 12, 7, 0, tzinfo=TZ)
    assert events[0].end == datetime(2026, 5, 12, 15, 0, tzinfo=TZ)
    assert events[1].tag == "Schule" and events[1].person == "Person B"
    assert events[1].start == datetime(2026, 5, 12, 0, 0, tzinfo=TZ)
    assert events[1].end == datetime(2026, 5, 13, 0, 0, tzinfo=TZ)


def test_naive_datetime_gets_tzinfo():
    payload = {
        ENTITY: {
            "events": [
                {
                    "summary": "Arbeit Person A",
                    "start": "2026-05-12T08:00:00",
                    "end": "2026-05-12T09:00:00",
                }
            ]
        }
    }
    events = parse_calendar_payload(payload, ENTITY, TZ)
    assert len(events) == 1
    assert events[0].start.tzinfo == TZ


def test_non_tag_and_malformed_events_are_ignored():
    payload = {
        ENTITY: {
            "events": [
                {"summary": "Zahnarzt Person A", "start": "2026-05-12", "end": "2026-05-13"},
                {"summary": "Arbeit: Person A", "start": "not-a-date", "end": "2026-05-12"},
                {"summary": "Schule Person B"},
                {"summary": "Arbeit: Person A", "start": "2026-05-13", "end": "2026-05-12"},
                "garbage",
                None,
            ]
        }
    }
    assert parse_calendar_payload(payload, ENTITY, TZ) == []


def test_missing_entity_or_bad_payload():
    assert parse_calendar_payload({}, ENTITY, TZ) == []
    assert parse_calendar_payload({"other": {"events": []}}, ENTITY, TZ) == []
    assert parse_calendar_payload(None, ENTITY, TZ) == []


def test_fetch_returns_empty_on_error():
    result = asyncio.run(
        fetch_calendar_events(
            _HassRaising(),
            ENTITY,
            datetime(2026, 5, 12, tzinfo=TZ),
            datetime(2026, 5, 13, tzinfo=TZ),
            TZ,
        )
    )
    assert result == []


def test_fetch_parses_response():
    response = {
        ENTITY: {
            "events": [
                {
                    "summary": "Schule Person B",
                    "start": "2026-05-12",
                    "end": "2026-05-13",
                }
            ]
        }
    }
    result = asyncio.run(
        fetch_calendar_events(
            _HassOK(response),
            ENTITY,
            datetime(2026, 5, 12, tzinfo=TZ),
            datetime(2026, 5, 13, tzinfo=TZ),
            TZ,
        )
    )
    assert len(result) == 1
    assert result[0].tag == "Schule"
    assert result[0].person == "Person B"


# HA calendar.get_events uses target + *_date_time, not entity_id in data.
def test_fetch_uses_target_and_datetime_fields():
    response = {ENTITY: {"events": []}}
    hass = _HassOK(response)
    asyncio.run(
        fetch_calendar_events(
            hass,
            ENTITY,
            datetime(2026, 5, 12, tzinfo=TZ),
            datetime(2026, 5, 13, tzinfo=TZ),
            TZ,
        )
    )
    args, kwargs = hass.services.calls[0]
    assert args[:2] == ("calendar", "get_events")
    data = args[2]
    assert kwargs["target"] == {"entity_id": ENTITY}
    assert data["start_date_time"].startswith("2026-05-12T00:00:00")
    assert data["end_date_time"].startswith("2026-05-13T00:00:00")
    assert "entity_id" not in data
    assert "start_date" not in data


if __name__ == "__main__":
    test_parse_datetime_and_date_events()
    test_naive_datetime_gets_tzinfo()
    test_non_tag_and_malformed_events_are_ignored()
    test_missing_entity_or_bad_payload()
    test_fetch_returns_empty_on_error()
    test_fetch_parses_response()
    test_fetch_uses_target_and_datetime_fields()
    print("calendar_adapter tests ok")
