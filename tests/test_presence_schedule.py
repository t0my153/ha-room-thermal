"""Offline tests for v1.1.0 calendar schedule helpers. Run: python3 tests/test_presence_schedule.py"""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from calendar_adapter import parse_calendar_payload  # noqa: E402
from presence import AbsenceEvent, evaluate_presence  # noqa: E402
from presence_schedule import (  # noqa: E402
    HOUSE_MODE_OVERRIDE_ENTITY,
    LEGACY_HOUSE_MODE_AUTOMATIONS,
    adults_absent,
    derive_adults,
    evaluate_schedule,
    fallback_house_mode,
    holiday_flags,
    legacy_automation_active,
    next_events,
    parse_schedule_title,
    plan_house_mode_write,
    plan_legacy_pause,
    plan_legacy_restore,
)
from shadow import compute_active_target, compute_shadow_target  # noqa: E402

TZ = timezone(timedelta(hours=2))
MONDAY = datetime(2026, 5, 11, 8, 0, tzinfo=TZ)
TUESDAY = datetime(2026, 5, 12, 10, 0, tzinfo=TZ)
THURSDAY = datetime(2026, 5, 14, 8, 0, tzinfo=TZ)
SATURDAY = datetime(2026, 5, 16, 8, 0, tzinfo=TZ)
EVENT_ENTITY = "calendar.absences"


def _event(person, tag="Arbeit", start_hour=8, end_hour=16, day=12):
    return AbsenceEvent(
        person=person,
        tag=tag,
        start=datetime(2026, 5, day, start_hour, 0, tzinfo=TZ),
        end=datetime(2026, 5, day, end_hour, 0, tzinfo=TZ),
    )


def _global(tag, start=None, end=None, note=""):
    return AbsenceEvent(
        person="",
        tag=tag,
        start=start or datetime(2026, 5, 12, 0, 0, tzinfo=TZ),
        end=end or datetime(2026, 5, 13, 0, 0, tzinfo=TZ),
        note=note,
    )


def _no_holiday(_day):
    return False


def _holiday(_day):
    return True


def test_parse_schedule_title_extends_work_school_and_global_entries():
    assert parse_schedule_title("Arbeit Person A") == ("Arbeit", "Person A")
    assert parse_schedule_title("Schule: Person B") == ("Schule", "Person B")
    assert parse_schedule_title("Ferien") == ("Ferien", "")
    assert parse_schedule_title("Ferien Sommer") == ("Ferien", "Sommer")
    assert parse_schedule_title("Urlaub") == ("Urlaub", "")
    assert parse_schedule_title("Urlaub: Weihnachten") == ("Urlaub", "Weihnachten")
    assert parse_schedule_title("Urlaub - Ostsee") == ("Urlaub", "Ostsee")
    assert parse_schedule_title("Urlaubsreise") is None
    assert parse_schedule_title("Arbeit") is None
    assert parse_schedule_title("Zahnarzt Person A") is None


def test_calendar_adapter_parses_global_entries():
    payload = {
        EVENT_ENTITY: {
            "events": [
                {
                    "summary": "Ferien Sommer",
                    "start": "2026-07-01",
                    "end": "2026-07-15",
                },
                {
                    "summary": "Urlaub",
                    "start": "2026-08-01",
                    "end": "2026-08-08",
                },
                {
                    "summary": "Arbeit Person A",
                    "start": "2026-05-12T08:00:00+02:00",
                    "end": "2026-05-12T16:00:00+02:00",
                },
            ]
        }
    }
    events = parse_calendar_payload(payload, EVENT_ENTITY, TZ)
    assert len(events) == 3
    assert (events[0].tag, events[0].person, events[0].note) == (
        "Ferien",
        "",
        "Sommer",
    )
    assert (events[1].tag, events[1].person, events[1].note) == ("Urlaub", "", "")
    assert (events[2].tag, events[2].person, events[2].note) == (
        "Arbeit",
        "Person A",
        "",
    )


def test_fallback_house_mode_week_standard():
    assert fallback_house_mode(MONDAY.replace(hour=7, minute=29)) == "zuhause"
    assert fallback_house_mode(MONDAY) == "abwesend"
    assert fallback_house_mode(MONDAY.replace(hour=15, minute=29)) == "abwesend"
    assert fallback_house_mode(MONDAY.replace(hour=15, minute=30)) == "zuhause"
    assert fallback_house_mode(THURSDAY) == "zuhause"
    assert fallback_house_mode(SATURDAY) == "zuhause"
    assert fallback_house_mode(MONDAY.replace(hour=22, minute=29)) == "zuhause"
    assert fallback_house_mode(MONDAY.replace(hour=22, minute=30)) == "nacht"
    assert fallback_house_mode(MONDAY.replace(hour=5, minute=29)) == "nacht"
    assert fallback_house_mode(MONDAY.replace(hour=5, minute=30)) == "zuhause"


def test_evaluate_schedule_adult_work_precedence():
    adults = ("Person A", "Person B")
    both = [_event("Person A", start_hour=8, end_hour=16), _event("Person B", start_hour=8, end_hour=16)]
    info = evaluate_schedule(TUESDAY, both, adults, _no_holiday)
    assert info["desired_house_mode"] == "abwesend"
    assert info["mode_source"] == "calendar_arbeit"

    partial = [_event("Person A", start_hour=8, end_hour=16)]
    info = evaluate_schedule(TUESDAY, partial, adults, _no_holiday)
    assert info["desired_house_mode"] == "zuhause"
    assert info["mode_source"] == "calendar_arbeit_partial"

    # A child work/school entry does not make the house absent.
    child_only = [_event("Person C", tag="Schule", start_hour=8, end_hour=16)]
    info = evaluate_schedule(THURSDAY, child_only, adults, _no_holiday)
    assert info["desired_house_mode"] == "zuhause"
    assert info["adult_work_active"] is False


def test_evaluate_schedule_night_beats_work_but_urlaub_beats_night():
    adults = ("Person A", "Person B")
    night = TUESDAY.replace(hour=23, minute=0)
    events = [_event("Person A", start_hour=8, end_hour=16), _event("Person B", start_hour=8, end_hour=16)]
    info = evaluate_schedule(night, events, adults, _no_holiday)
    assert info["desired_house_mode"] == "nacht"
    assert info["mode_source"] == "night_window"

    vacation = [_global("Urlaub", start=datetime(2026, 5, 10, tzinfo=TZ), end=datetime(2026, 5, 20, tzinfo=TZ))]
    info = evaluate_schedule(night, events + vacation, adults, _no_holiday)
    assert info["desired_house_mode"] == "urlaub"
    assert info["mode_source"] == "calendar_urlaub"
    assert info["vacation_active"] is True


def test_ferien_and_hessen_holidays_suppress_school_only():
    now = TUESDAY
    ferien = _global("Ferien", start=datetime(2026, 5, 11, tzinfo=TZ), end=datetime(2026, 5, 18, tzinfo=TZ))
    school = _event("Person C", tag="Schule", start_hour=8, end_hour=16)
    ferien_active, school_holiday = holiday_flags(now, [ferien, school], _no_holiday)
    assert ferien_active is True
    assert school_holiday is True
    presences = evaluate_presence(now, [ferien, school], lambda _d: school_holiday, persons=("Person C",))
    assert presences["Person C"].absent is False

    # Hessen list stays authoritative even without a Ferien event.
    summer = datetime(2026, 7, 15, 10, 0, tzinfo=TZ)
    ferien_active, school_holiday = holiday_flags(summer, [school], _holiday)
    assert ferien_active is False
    assert school_holiday is True
    # Ferien suppresses Schule, never Arbeit.
    work = _event("Person A", start_hour=8, end_hour=16, day=12)
    presences = evaluate_presence(
        now, [ferien, work], lambda _d: True, persons=("Person A",)
    )
    assert presences["Person A"].absent is True


def test_adults_absent_only_when_all_adults_absent():
    now = TUESDAY
    persons = ("Person A", "Person B", "Person C")
    adults = ("Person A", "Person B")
    events = [
        _event("Person A", start_hour=8, end_hour=16),
        _event("Person B", start_hour=8, end_hour=16),
        _event("Person C", tag="Schule", start_hour=8, end_hour=16),
    ]
    presences = evaluate_presence(now, events, _no_holiday, persons=persons)
    assert adults_absent(presences, adults) is True
    assert adults_absent(presences, ("Person A",)) is True
    assert adults_absent(presences, ("Person A", "Person B", "Person D")) is False
    assert adults_absent(presences, ()) is False

    only_one_adult = evaluate_presence(
        now, [_event("Person A", start_hour=8, end_hour=16)], _no_holiday, persons=persons
    )
    assert adults_absent(only_one_adult, adults) is False

    only_child = evaluate_presence(
        now, [_event("Person C", tag="Schule", start_hour=8, end_hour=16)], _no_holiday, persons=persons
    )
    assert adults_absent(only_child, adults) is False
    assert adults_absent(only_child, ("Person C",)) is True


def test_derive_adults_from_persons_without_room_mapping():
    configured = ("Person A", "Person B", "Person C", "Person D")
    assert derive_adults(configured, ["person c", "Person D"]) == (
        "Person A",
        "Person B",
    )
    assert derive_adults(configured, []) == configured
    assert derive_adults((), ["Person C"]) == ()


def test_next_events_horizon_and_titles():
    now = TUESDAY.replace(hour=9)
    events = [
        _event("Person A", start_hour=8, end_hour=16),
        _event("Person B", start_hour=8, end_hour=16, day=15),
        _event("Person C", tag="Schule", start_hour=8, end_hour=16, day=30),
        _global("Urlaub", start=datetime(2026, 5, 18, tzinfo=TZ), end=datetime(2026, 5, 23, tzinfo=TZ), note="Ostsee"),
    ]
    upcoming = next_events(now, events, horizon_days=7)
    assert [item["tag"] for item in upcoming] == ["Arbeit", "Arbeit", "Urlaub"]
    assert upcoming[0]["active"] is True
    assert upcoming[2]["title"] == "Urlaub Ostsee"


def test_legacy_pause_and_restore_plans():
    automation = LEGACY_HOUSE_MODE_AUTOMATIONS[0]
    assert plan_legacy_pause({automation: "on"}) == {
        "pause": (automation,),
        "skip": (),
    }
    assert plan_legacy_pause({automation: "off"}) == {
        "pause": (),
        "skip": (automation,),
    }
    assert plan_legacy_pause({automation: None}) == {
        "pause": (),
        "skip": (automation,),
    }
    assert legacy_automation_active({automation: "on"}) is True
    assert legacy_automation_active({automation: "off"}) is False

    assert plan_legacy_restore({automation}, {automation: "off"}) == {
        "restore": (automation,),
        "already_on": (),
    }
    assert plan_legacy_restore({automation}, {automation: "on"}) == {
        "restore": (),
        "already_on": (automation,),
    }
    assert plan_legacy_restore({"automation.other"}, {automation: "off"}) == {
        "restore": (),
        "already_on": (),
    }


def test_calendar_write_blocking_cooldown_and_override():
    base = dict(
        enabled=True,
        desired="abwesend",
        current="zuhause",
        calendar_ok=True,
        now_ts=1000.0,
    )
    assert plan_house_mode_write(**{**base, "enabled": False})["write"] is False
    blocked = plan_house_mode_write(**base, blocked="legacy_automation_active")
    assert blocked["write"] is False
    assert blocked["blocked"] == "legacy_automation_active"
    assert plan_house_mode_write(**{**base, "calendar_ok": False})["blocked"] == "calendar_unavailable"
    assert plan_house_mode_write(**base, override_on=True)["reason"] == "override_active"
    assert plan_house_mode_write(**{**base, "desired": "zuhause"})["status"] == "unchanged"
    cooldown = plan_house_mode_write(**base, last_write_ts=900.0, min_interval=300.0)
    assert cooldown["write"] is False
    assert cooldown["status"] == "cooldown"
    allowed = plan_house_mode_write(**base, last_write_ts=100.0, min_interval=300.0)
    assert allowed["write"] is True
    assert allowed["desired"] == "abwesend"


def test_active_target_calendar_precedence_uses_absent_and_night_helpers():
    base = dict(
        comfort_temp=21.0,
        eco_temp=19.5,
        absent_temp=20.0,
        night_temp=18.0,
    )
    enabled = dict(calendar_control_enabled=True, **base)

    boost = compute_active_target(
        **enabled, boost_active=True, override_mode="comfort", haus_modus="urlaub"
    )
    assert (boost.mode, boost.target) == ("boost", 21.0)

    override = compute_active_target(**enabled, override_mode="comfort", haus_modus="urlaub")
    assert (override.mode, override.target, override.reason) == (
        "comfort",
        21.0,
        "override_comfort",
    )

    urlaub = compute_active_target(**enabled, haus_modus="urlaub", room_person_absent=True)
    assert (urlaub.mode, urlaub.target) == ("urlaub", 7.0)

    person_absent = compute_active_target(
        **enabled, haus_modus="nacht", room_person_absent=True
    )
    assert (person_absent.mode, person_absent.target) == ("eco", 19.5)

    nacht = compute_active_target(**enabled, haus_modus="nacht")
    assert (nacht.mode, nacht.target, nacht.reason) == ("nacht", 18.0, "house_mode_nacht")

    abwesend = compute_active_target(**enabled, haus_modus="abwesend")
    assert (abwesend.mode, abwesend.target) == ("abwesend", 20.0)

    comfort = compute_active_target(
        **enabled, haus_modus="zuhause", comfort_window_active=True
    )
    assert (comfort.mode, comfort.target) == ("comfort", 21.0)

    eco = compute_active_target(**enabled, haus_modus="zuhause")
    assert (eco.mode, eco.target) == ("eco", 19.5)

    # Shadow and active paths agree when calendar control is enabled.
    shadow = compute_shadow_target(
        haus_modus="abwesend", comfort_temp=21.0, eco_temp=19.5, absent_temp=20.0
    )
    assert shadow == abwesend


def test_active_target_with_switch_off_keeps_legacy_path():
    base = dict(
        calendar_control_enabled=False,
        comfort_temp=21.0,
        eco_temp=19.5,
        absent_temp=20.0,
        night_temp=18.0,
    )
    assert compute_active_target(**base, haus_modus="urlaub").mode == "urlaub"
    # Legacy path ignores room person absence and nacht/abwesend targets.
    assert compute_active_target(**base, haus_modus="nacht").mode == "eco"
    assert compute_active_target(
        **base, haus_modus="zuhause", room_person_absent=True
    ).mode == "eco"
    assert compute_active_target(
        **base, haus_modus="zuhause", comfort_window_active=True
    ).target == 21.0
    assert compute_active_target(**base, boost_active=True).target == 21.0


if __name__ == "__main__":
    test_parse_schedule_title_extends_work_school_and_global_entries()
    test_calendar_adapter_parses_global_entries()
    test_fallback_house_mode_week_standard()
    test_evaluate_schedule_adult_work_precedence()
    test_evaluate_schedule_night_beats_work_but_urlaub_beats_night()
    test_ferien_and_hessen_holidays_suppress_school_only()
    test_adults_absent_only_when_all_adults_absent()
    test_derive_adults_from_persons_without_room_mapping()
    test_next_events_horizon_and_titles()
    test_legacy_pause_and_restore_plans()
    test_calendar_write_blocking_cooldown_and_override()
    test_active_target_calendar_precedence_uses_absent_and_night_helpers()
    test_active_target_with_switch_off_keeps_legacy_path()
    print("presence schedule tests ok")
