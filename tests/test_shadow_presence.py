"""Offline tests for v0.9.1 shadow presence helpers. Run: python3 tests/test_shadow_presence.py"""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from presence import (  # noqa: E402
    ABSENCE_TAG_SCHOOL,
    AbsenceEvent,
    evaluate_presence,
    house_mode_fields,
    normalize_haus_modus,
    resolve_room_person,
    room_person_absent,
)
from shadow import compute_shadow_target  # noqa: E402


def test_haus_modus_fallback_and_normalization():
    assert normalize_haus_modus(None) == "zuhause"
    assert normalize_haus_modus("") == "zuhause"
    assert normalize_haus_modus("unknown") == "zuhause"
    assert normalize_haus_modus("unavailable") == "zuhause"
    assert normalize_haus_modus(" Abwesend ") == "abwesend"
    assert normalize_haus_modus("NACHT") == "nacht"


def test_house_mode_comparison():
    abwesend = house_mode_fields(True, "abwesend")
    assert abwesend == {
        "haus_modus": "abwesend",
        "expected_abwesend": True,
        "house_absent_matches_haus_modus": True,
    }
    mismatch = house_mode_fields(False, "abwesend")
    assert mismatch["expected_abwesend"] is True
    assert mismatch["house_absent_matches_haus_modus"] is False
    zuhause = house_mode_fields(False, None)
    assert zuhause["haus_modus"] == "zuhause"
    assert zuhause["expected_abwesend"] is False
    assert zuhause["house_absent_matches_haus_modus"] is True
    # Calendar says absent while the house mode is not 'abwesend' -> mismatch.
    assert house_mode_fields(True, "urlaub")["house_absent_matches_haus_modus"] is False


def test_room_person_mapping_explicit_and_room_name_fallback():
    persons = ("Person A", "Person B", "Person C", "Person D")
    assert resolve_room_person(None, ["Person C"], persons) == "Person C"
    assert resolve_room_person("", ["person d"], persons) == "Person D"
    assert resolve_room_person(None, ["Raum X"], persons) is None
    assert resolve_room_person("person c", ["Raum Y"], persons) == "Person C"
    assert resolve_room_person("Gast", ["Person C"], persons) == "Gast"
    # Explicit option wins over a matching room name.
    assert resolve_room_person("Person D", ["Person C"], persons) == "Person D"


def test_room_person_absent_from_snapshot():
    snapshot = {
        "persons": {
            "Person C": {"absent": True, "tags": ["Schule"]},
            "Person D": {"absent": False, "tags": []},
        },
        "house_absent": False,
    }
    assert room_person_absent(snapshot, "Person C") is True
    assert room_person_absent(snapshot, "person c") is True
    assert room_person_absent(snapshot, "Person D") is False
    assert room_person_absent(snapshot, "Person A") is False
    assert room_person_absent(snapshot, None) is False
    assert room_person_absent(None, "Person C") is False
    assert room_person_absent({}, "Person C") is False


def test_school_holiday_suppresses_school_mapping_for_room_person():
    now = datetime(2026, 5, 12, 10, 0, tzinfo=timezone.utc)
    start = datetime(2026, 5, 12, 8, 0, tzinfo=timezone.utc)
    end = datetime(2026, 5, 12, 16, 0, tzinfo=timezone.utc)
    events = [AbsenceEvent("Person C", ABSENCE_TAG_SCHOOL, start, end)]
    persons = ("Person C", "Person D")

    school_day = evaluate_presence(now, events, lambda _d: False, persons=persons)
    holiday = evaluate_presence(now, events, lambda _d: True, persons=persons)
    assert room_person_absent(
        {"persons": {p: {"absent": v.absent} for p, v in school_day.items()}}, "Person C"
    ) is True
    assert room_person_absent(
        {"persons": {p: {"absent": v.absent} for p, v in holiday.items()}}, "Person C"
    ) is False


def test_shadow_precedence_boost_and_overrides():
    result = compute_shadow_target(
        boost_active=True,
        override_mode="comfort",
        haus_modus="urlaub",
        room_person_absent=True,
        comfort_window_active=True,
    )
    assert (result.mode, result.target, result.reason) == ("boost", 21.0, "boost")

    result = compute_shadow_target(
        override_mode="comfort",
        haus_modus="urlaub",
        room_person_absent=True,
        comfort_temp=21.0,
        eco_temp=17.5,
    )
    assert (result.mode, result.target, result.reason) == (
        "comfort", 21.0, "override_comfort"
    )

    result = compute_shadow_target(
        override_mode="eco", haus_modus="urlaub", comfort_temp=21.0, eco_temp=17.5
    )
    assert (result.mode, result.target, result.reason) == ("eco", 17.5, "override_eco")


def test_shadow_precedence_house_modes_and_comfort_window():
    base = dict(comfort_temp=21.0, eco_temp=19.5, absent_temp=20.0, night_temp=18.0)

    urlaub = compute_shadow_target(haus_modus="urlaub", **base)
    assert (urlaub.mode, urlaub.target, urlaub.reason) == ("urlaub", 7.0, "urlaub")

    person_absent = compute_shadow_target(
        haus_modus="abwesend", room_person_absent=True, **base
    )
    assert (person_absent.mode, person_absent.target, person_absent.reason) == (
        "eco", 19.5, "room_person_absent"
    )

    abwesend = compute_shadow_target(haus_modus="abwesend", **base)
    assert (abwesend.mode, abwesend.target, abwesend.reason) == (
        "abwesend", 20.0, "house_mode_abwesend"
    )

    nacht = compute_shadow_target(haus_modus="nacht", **base)
    assert (nacht.mode, nacht.target, nacht.reason) == ("nacht", 18.0, "house_mode_nacht")

    comfort = compute_shadow_target(
        haus_modus="zuhause", comfort_window_active=True, **base
    )
    assert (comfort.mode, comfort.target, comfort.reason) == (
        "comfort", 21.0, "comfort_window"
    )

    eco = compute_shadow_target(haus_modus="zuhause", comfort_window_active=False, **base)
    assert (eco.mode, eco.target, eco.reason) == ("eco", 19.5, "eco")

    unknown = compute_shadow_target(haus_modus="unbekannt", **base)
    assert (unknown.mode, unknown.target, unknown.reason) == ("eco", 19.5, "eco")

    calendar_absent = compute_shadow_target(
        haus_modus="zuhause", house_absent=True, comfort_window_active=True, **base
    )
    assert (calendar_absent.mode, calendar_absent.target, calendar_absent.reason) == (
        "abwesend", 20.0, "house_presence_absent"
    )

    night_wins = compute_shadow_target(
        haus_modus="nacht", house_absent=True, **base
    )
    assert (night_wins.mode, night_wins.target, night_wins.reason) == (
        "nacht", 18.0, "house_mode_nacht"
    )


def test_shadow_falls_back_to_eco_when_absent_or_night_unset():
    abwesend = compute_shadow_target(
        haus_modus="abwesend", eco_temp=19.5, absent_temp=None
    )
    assert (abwesend.mode, abwesend.target, abwesend.reason) == (
        "abwesend", 19.5, "house_mode_abwesend"
    )
    abwesend_empty = compute_shadow_target(
        haus_modus="abwesend", eco_temp=19.5, absent_temp=""
    )
    assert abwesend_empty.target == 19.5
    nacht = compute_shadow_target(haus_modus="nacht", eco_temp=19.5, night_temp=None)
    assert (nacht.mode, nacht.target, nacht.reason) == (
        "nacht", 19.5, "house_mode_nacht"
    )
    nacht_bad = compute_shadow_target(haus_modus="nacht", eco_temp=19.5, night_temp="abc")
    assert nacht_bad.target == 19.5


if __name__ == "__main__":
    test_haus_modus_fallback_and_normalization()
    test_house_mode_comparison()
    test_room_person_mapping_explicit_and_room_name_fallback()
    test_room_person_absent_from_snapshot()
    test_school_holiday_suppresses_school_mapping_for_room_person()
    test_shadow_precedence_boost_and_overrides()
    test_shadow_precedence_house_modes_and_comfort_window()
    test_shadow_falls_back_to_eco_when_absent_or_night_unset()
    print("shadow presence tests ok")
