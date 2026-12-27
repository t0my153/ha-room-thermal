"""Offline tests for schedule/preheat helpers. Run: python3 tests/test_control.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from control import (  # noqa: E402
    demand_decision,
    in_window,
    next_window_start_min,
    parse_hhmm,
    preheat_lead,
    switch_decision,
)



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


def test_switch_decision_hysteresis():
    now = 10_000.0
    # Off -> on only below target - 0.3 K.
    assert switch_decision(False, 19.7, 20.0, True, now) is False
    assert switch_decision(False, 19.71, 20.0, True, now) is False
    assert switch_decision(False, 19.69, 20.0, True, now) is True
    # On -> off only at/above target.
    assert switch_decision(True, 19.99, 20.0, True, now) is True
    assert switch_decision(True, 20.0, 20.0, True, now) is False
    assert switch_decision(True, 20.2, 20.0, True, now) is False


def test_switch_decision_min_runtimes():
    # Minimum on time (900 s) delays turning off.
    assert switch_decision(True, 21.0, 20.0, True, 1000.0 + 899.0, last_change=1000.0) is True
    assert switch_decision(True, 21.0, 20.0, True, 1000.0 + 900.0, last_change=1000.0) is False
    # Minimum off time (900 s) delays turning on.
    assert switch_decision(False, 19.0, 20.0, True, 1000.0 + 899.0, last_change=1000.0) is False
    assert switch_decision(False, 19.0, 20.0, True, 1000.0 + 900.0, last_change=1000.0) is True
    # Without a known change timestamp the runtime limits are not applied.
    assert switch_decision(True, 21.0, 20.0, True, 1000.0, last_change=None) is False
    assert switch_decision(False, 19.0, 20.0, True, 1000.0, last_change=None) is True


def test_switch_decision_failsafe():
    # allow=False forces off and bypasses the minimum on time.
    assert switch_decision(True, 10.0, 20.0, False, 1001.0, last_change=1000.0) is False
    assert switch_decision(True, 25.0, 20.0, False, 1001.0, last_change=1000.0) is False
    assert switch_decision(False, 10.0, 20.0, False, 1001.0, last_change=1000.0) is False
    # Missing values fail safe.
    assert switch_decision(True, None, 20.0, True, 1001.0) is False
    assert switch_decision(True, 10.0, None, True, 1001.0) is False


def test_switch_decision_passive():
    # Control off means passive EG: keep the ceiling circuit hydraulically open.
    assert switch_decision(True, 10.0, None, False, 1001.0, passive=True) is True
    assert switch_decision(False, 25.0, 20.0, False, 1001.0, passive=True) is True
    assert switch_decision(False, None, None, True, 1001.0, passive=True) is True


def test_demand_decision_hysteresis():
    # Off -> on below target - 0.6 K.
    assert demand_decision(19.6, 20.0, False, True) is False
    assert demand_decision(19.4, 20.0, False, True) is False
    assert demand_decision(19.39, 20.0, False, True) is True
    # On -> off at/above target - 0.3 K.
    assert demand_decision(19.5, 20.0, True, True) is True
    assert demand_decision(19.7, 20.0, True, True) is False
    assert demand_decision(20.0, 20.0, True, True) is False
    # Band between -0.6 and -0.3 keeps the previous state.
    assert demand_decision(19.5, 20.0, False, True) is False
    assert demand_decision(19.5, 20.0, True, True) is True


def test_demand_decision_not_allowed():
    assert demand_decision(10.0, 20.0, True, False) is False
    assert demand_decision(10.0, 20.0, False, False) is False
    assert demand_decision(None, 20.0, True, True) is False
    assert demand_decision(10.0, None, True, True) is False


if __name__ == "__main__":
    test_parse_hhmm()
    test_in_window_normal()
    test_in_window_overnight()
    test_in_window_whole_day_and_24()
    test_next_start_weekday()
    test_next_start_weekend()
    test_next_start_overnight_and_whole_day()
    test_preheat_lead()
    test_switch_decision_hysteresis()
    test_switch_decision_min_runtimes()
    test_switch_decision_failsafe()
    test_switch_decision_passive()
    test_demand_decision_hysteresis()
    test_demand_decision_not_allowed()
    print("ALL CONTROL TESTS PASSED")
