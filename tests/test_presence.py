"""Offline tests for tag-based presence helpers. Run: python3 -m pytest -q tests/test_presence.py"""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from presence import (  # noqa: E402
    ABSENCE_TAG_CARE,
    ABSENCE_TAG_SCHOOL,
    ABSENCE_TAG_WORK,
    AbsenceEvent,
    PersonPresence,
    all_absences,
    evaluate_presence,
    parse_event_title,
    parse_persons,
)

NOW = datetime(2026, 5, 12, 10, 0, tzinfo=timezone.utc)


def _event(person, tag="Arbeit", start_hour=8, end_hour=16):
    start = datetime(2026, 5, 12, start_hour, 0, tzinfo=timezone.utc)
    end = datetime(2026, 5, 12, end_hour, 0, tzinfo=timezone.utc)
    return AbsenceEvent(person=person, tag=tag, start=start, end=end)


def _no_holiday(_day):
    return False


def _holiday(_day):
    return True


def test_parse_event_title_variants():
    assert parse_event_title("Arbeit Person A") == ("Arbeit", "Person A")
    assert parse_event_title("Schule Person B") == ("Schule", "Person B")
    assert parse_event_title("Arbeit: Person A") == ("Arbeit", "Person A")
    assert parse_event_title("Schule - Person B") == ("Schule", "Person B")
    assert parse_event_title("  arbeit:   Person A  ") == ("Arbeit", "Person A")
    assert parse_event_title("SCHULE Person B") == ("Schule", "Person B")
    assert parse_event_title("Schule: Person B") == ("Schule", "Person B")
    assert parse_event_title("Betreuung Person C") == ("Betreuung", "Person C")


def test_parse_event_title_rejects_unknown_or_empty():
    assert parse_event_title("Urlaub Person A") is None
    assert parse_event_title("Arbeit") is None
    assert parse_event_title("Arbeit:") is None
    assert parse_event_title("Schule -   ") is None
    assert parse_event_title("") is None


def test_same_tag_people_remain_separate():
    events = [_event("Person A"), _event("Person B")]
    result = evaluate_presence(NOW, events, _no_holiday)
    assert list(result) == ["Person A", "Person B"]
    assert result["Person A"].absent is True
    assert result["Person B"].absent is True
    assert result["Person A"].tags == ("Arbeit",)
    assert result["Person B"].tags == ("Arbeit",)
    assert len(result["Person A"].events) == 1


def test_arbeit_and_schule_tags():
    events = [_event("Person A", tag=ABSENCE_TAG_WORK), _event("Person B", tag=ABSENCE_TAG_SCHOOL)]
    result = evaluate_presence(NOW, events, _no_holiday)
    assert result["Person A"].tags == ("Arbeit",)
    assert result["Person B"].tags == ("Schule",)
    assert all(p.absent for p in result.values())


def test_schule_suppressed_on_holiday_arbeit_stays():
    events = [_event("Person A", tag=ABSENCE_TAG_SCHOOL), _event("Person B", tag=ABSENCE_TAG_WORK)]
    result = evaluate_presence(NOW, events, _holiday)
    assert result["Person A"].absent is False
    assert result["Person A"].tags == ()
    assert result["Person A"].events == ()
    assert result["Person B"].absent is True
    assert result["Person B"].tags == ("Arbeit",)


def test_schule_active_outside_holiday():
    events = [_event("Person A", tag=ABSENCE_TAG_SCHOOL)]
    result = evaluate_presence(NOW, events, _no_holiday)
    assert result["Person A"].absent is True
    assert result["Person A"].tags == ("Schule",)


def test_betreuung_stays_active_on_holiday():
    events = [_event("Person A", tag=ABSENCE_TAG_CARE)]
    result = evaluate_presence(NOW, events, _holiday)
    assert result["Person A"].absent is True
    assert result["Person A"].tags == ("Betreuung",)


def test_boundary_start_inclusive_end_exclusive():
    start = datetime(2026, 5, 12, 8, 0, tzinfo=timezone.utc)
    end = datetime(2026, 5, 12, 16, 0, tzinfo=timezone.utc)
    events = [AbsenceEvent(person="Person A", tag="Arbeit", start=start, end=end)]
    assert evaluate_presence(start, events, _no_holiday)["Person A"].absent is True
    assert evaluate_presence(end, events, _no_holiday)["Person A"].absent is False


def test_inactive_person_still_listed_as_present():
    past = AbsenceEvent(
        person="Person A",
        tag="Arbeit",
        start=datetime(2026, 5, 11, 8, 0, tzinfo=timezone.utc),
        end=datetime(2026, 5, 11, 16, 0, tzinfo=timezone.utc),
    )
    result = evaluate_presence(NOW, [past], _no_holiday)
    assert result["Person A"].absent is False
    assert result["Person A"].tags == ()
    assert result["Person A"].events == ()


def test_case_insensitive_grouping_keeps_first_spelling_and_sorted_order():
    events = [_event("person b"), _event("Person A"), _event("PERSON A", start_hour=9)]
    result = evaluate_presence(NOW, events, _no_holiday)
    assert list(result) == ["Person A", "person b"]
    assert result["Person A"].absent is True
    assert len(result["Person A"].events) == 2


def test_all_absences():
    events = [_event("Person A"), _event("Person B")]
    both_absent = evaluate_presence(NOW, events, _no_holiday)
    assert all_absences(both_absent) is True
    assert all_absences({}) is False
    present = PersonPresence(person="Person A", absent=False, tags=(), events=())
    assert all_absences([present]) is False
    assert all_absences(both_absent.values()) is True


def test_holiday_check_only_suppresses_school_tag():
    calls = []

    def check(day):
        calls.append(day)
        return True

    events = [_event("Person A", tag=ABSENCE_TAG_SCHOOL)]
    result = evaluate_presence(NOW, events, check)
    assert calls == [NOW.date()]
    assert result["Person A"].absent is False


def test_parse_persons_splits_strips_and_dedupes():
    assert parse_persons("Person A, Person B; person a ,, ") == ("Person A", "Person B")
    assert parse_persons("") == ()
    assert parse_persons(None) == ()
    assert parse_persons(["Person A", "person a", " ", "Person B"]) == (
        "Person A",
        "Person B",
    )


def test_configured_persons_always_included():
    events = [_event("Person A")]
    result = evaluate_presence(NOW, events, _no_holiday, persons=("Person B",))
    assert list(result) == ["Person A", "Person B"]
    assert result["Person A"].absent is True
    assert result["Person B"].absent is False
    assert result["Person B"].tags == ()


def test_configured_person_merges_with_event_case_insensitively():
    events = [_event("person a")]
    result = evaluate_presence(NOW, events, _no_holiday, persons=("Person A",))
    assert list(result) == ["Person A"]
    assert result["Person A"].absent is True


if __name__ == "__main__":
    test_parse_event_title_variants()
    test_parse_event_title_rejects_unknown_or_empty()
    test_same_tag_people_remain_separate()
    test_arbeit_and_schule_tags()
    test_schule_suppressed_on_holiday_arbeit_stays()
    test_schule_active_outside_holiday()
    test_betreuung_stays_active_on_holiday()
    test_boundary_start_inclusive_end_exclusive()
    test_inactive_person_still_listed_as_present()
    test_case_insensitive_grouping_keeps_first_spelling_and_sorted_order()
    test_all_absences()
    test_holiday_check_only_suppresses_school_tag()
    test_parse_persons_splits_strips_and_dedupes()
    test_configured_persons_always_included()
    test_configured_person_merges_with_event_case_insensitively()
    print("presence tests ok")
