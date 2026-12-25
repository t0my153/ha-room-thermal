"""Offline tests for schedule/preheat helpers. Run: python3 tests/test_control.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from control import in_window, next_window_start_min, parse_hhmm, preheat_lead  # noqa: E402


def _raises_value_error(value):
    try:
        parse_hhmm(value)
    except ValueError:
        return True
    return False


def test_parse_hhmm():
    assert parse_hhmm("00:00") == 0
    assert parse_hhmm("06:30") == 390
    assert parse_hhmm("23:59") == 1439
    assert parse_hhmm("24:00") == 1440
    for bad in ("24:30", "24:01", "25:00", "12:60", "12:5", "", "abc", "12", None, 630):
        assert _raises_value_error(bad), bad
    # Starts must reject 24:00; handled by callers via minutes >= 1440.
    assert parse_hhmm("24:00") >= 1440


def test_in_window_normal():
    start, end = parse_hhmm("06:00"), parse_hhmm("22:00")
    assert in_window(360, start, end)
    assert in_window(600, start, end)
    assert not in_window(359, start, end)
    assert not in_window(1320, start, end)


def test_in_window_overnight():
    start, end = parse_hhmm("22:00"), parse_hhmm("06:00")
    assert in_window(1320, start, end)
    assert in_window(1380, start, end)
    assert in_window(0, start, end)
    assert in_window(359, start, end)
    assert not in_window(360, start, end)
    assert not in_window(720, start, end)


def test_in_window_whole_day_and_24():
    assert in_window(0, 0, 0)
    assert in_window(720, 600, 600)
    assert in_window(0, 0, 1440)
    assert in_window(1439, 0, 1440)
    assert in_window(600, 360, 1440)
    assert not in_window(359, 360, 1440)


def test_next_start_weekday():
    wd_s, wd_e = parse_hhmm("06:00"), parse_hhmm("22:00")
    we_s, we_e = parse_hhmm("08:00"), parse_hhmm("23:00")
    assert next_window_start_min(300, 0, wd_s, wd_e, we_s, we_e) == 60
    assert next_window_start_min(600, 0, wd_s, wd_e, we_s, we_e) is None
    assert next_window_start_min(360, 0, wd_s, wd_e, we_s, we_e) is None
    assert next_window_start_min(1380, 0, wd_s, wd_e, we_s, we_e) == 420  # tomorrow 06:00


def test_next_start_weekend():
    wd_s, wd_e = parse_hhmm("06:00"), parse_hhmm("22:00")
    we_s, we_e = parse_hhmm("08:00"), parse_hhmm("23:00")
    # Saturday before the weekend window
    assert next_window_start_min(420, 5, wd_s, wd_e, we_s, we_e) == 60
    # Saturday inside the weekend window
    assert next_window_start_min(540, 5, wd_s, wd_e, we_s, we_e) is None
    # Saturday after window -> Sunday 08:00
    assert next_window_start_min(1410, 5, wd_s, wd_e, we_s, we_e) == 510
    # Friday after window -> Saturday 08:00
    assert next_window_start_min(1380, 4, wd_s, wd_e, we_s, we_e) == 540


def test_next_start_overnight_and_whole_day():
    start, end = parse_hhmm("22:00"), parse_hhmm("06:00")
    assert next_window_start_min(120, 0, start, end, start, end) is None
    assert next_window_start_min(420, 0, start, end, start, end) == 900
    assert next_window_start_min(700, 0, start, end, start, end) == 620
    assert next_window_start_min(700, 0, 0, 0, 0, 0) is None


def test_preheat_lead():
    assert preheat_lead(3.0, 2.0, 10.0, 720) == 100.0
    assert preheat_lead(10.0, 1.0, 0.0, 120) == 120.0
    assert preheat_lead(0.5, 0.5, 10.0, 720) == 70.0
    assert preheat_lead(3.0, None, 10.0, 720) is None
    assert preheat_lead(3.0, 0.1, 10.0, 720) is None
    assert preheat_lead(3.0, 0.0, 10.0, 720) is None
    assert preheat_lead(0.2, 2.0, 10.0, 720) is None
    assert preheat_lead(0.0, 2.0, 10.0, 720) is None
    assert preheat_lead(None, 2.0, 10.0, 720) is None


if __name__ == "__main__":
    test_parse_hhmm()
    test_in_window_normal()
    test_in_window_overnight()
    test_in_window_whole_day_and_24()
    test_next_start_weekday()
    test_next_start_weekend()
    test_next_start_overnight_and_whole_day()
    test_preheat_lead()
    print("ALL CONTROL TESTS PASSED")
