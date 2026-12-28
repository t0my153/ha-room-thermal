"""Offline tests for v0.11.0 active plant control decisions. Run: python3 tests/test_plant_control.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from plant_control import (  # noqa: E402
    STATUS_BLOCKED,
    STATUS_DISABLED,
    STATUS_HOLD,
    STATUS_WRITE,
    automations_to_pause,
    automations_to_restore,
    boiler_safe_expected,
    decide_boiler_write,
    decide_pump_write,
    plan_plant_control,
)
from plant_model import plant_settings  # noqa: E402


def _settings(**overrides):
    return plant_settings(overrides)


def _boiler(**overrides):
    params = dict(
        enabled=True,
        manual_override=False,
        demand=True,
        ww_temperature=40.0,
        outdoor_temperature=10.0,
        boiler_available=True,
        boiler_actual_mode="auto",
        boiler_actual_target=21.0,
        settings=_settings(),
        now_ts=10000.0,
    )
    params.update(overrides)
    return decide_boiler_write(**params)


def _pump(**overrides):
    params = dict(
        enabled=True,
        manual_override=False,
        pump_available=True,
        pump_actual_state="off",
        hydraulic_available=True,
        hydraulic_open=True,
        flow_temperature=30.5,
        settings=_settings(),
        now_ts=10000.0,
    )
    params.update(overrides)
    return decide_pump_write(**params)


def _plan(**overrides):
    params = dict(
        enabled=True,
        manual_override=False,
        demand=True,
        settings=_settings(),
        boiler_available=True,
        boiler_actual_mode="auto",
        boiler_actual_target=21.0,
        pump_available=True,
        pump_actual_state="off",
        hydraulic_available=True,
        hydraulic_open=True,
        flow_temperature=30.5,
        ww_temperature=40.0,
        outdoor_temperature=10.0,
        now_ts=10000.0,
    )
    params.update(overrides)
    return plan_plant_control(**params)


def test_master_off_disables_every_write():
    plan = _plan(enabled=False)
    assert plan["boiler"]["status"] == STATUS_DISABLED
    assert plan["boiler"]["reason"] == "control_off"
    assert plan["pump"]["status"] == STATUS_DISABLED
    assert plan["pump"]["reason"] == "control_off"
    assert plan["blocked"] is None


def test_manual_override_blocks_writes_without_restoring():
    plan = _plan(manual_override=True)
    assert plan["boiler"]["status"] == STATUS_DISABLED
    assert plan["boiler"]["reason"] == "manual_override"
    assert plan["pump"]["status"] == STATUS_DISABLED
    assert plan["pump"]["reason"] == "manual_override"
    assert plan["blocked"] == "manual_override"
    assert _boiler(enabled=True, manual_override=True)["status"] == STATUS_DISABLED
    assert _pump(enabled=True, manual_override=True)["status"] == STATUS_DISABLED


def test_boiler_demand_and_idle_actions():
    demand = _boiler(demand=True, boiler_actual_mode="auto", boiler_actual_target=15.0)
    assert demand["status"] == STATUS_WRITE
    assert demand["mode"] == "auto"
    assert demand["target"] == 21.0
    assert demand["write_mode"] is False
    assert demand["write_target"] is True
    assert demand["reason"] == "demand"

    idle = _boiler(
        demand=False,
        ww_temperature=40.0,
        boiler_actual_mode="auto",
        boiler_actual_target=15.0,
    )
    assert idle["expected_mode"] == "auto"
    assert idle["expected_target"] == 15.0
    assert idle["status"] == STATUS_HOLD
    assert idle["reason"] == "match"

    move_to_idle = _boiler(
        demand=False,
        ww_temperature=40.0,
        boiler_actual_mode="auto",
        boiler_actual_target=21.0,
    )
    assert move_to_idle["status"] == STATUS_WRITE
    assert move_to_idle["mode"] == "auto"
    assert move_to_idle["target"] == 15.0
    assert move_to_idle["write_mode"] is False
    assert move_to_idle["write_target"] is True


def test_boiler_off_only_when_ww_reached_and_not_frosty():
    reached = _boiler(
        demand=False,
        ww_temperature=50.0,
        outdoor_temperature=10.0,
        boiler_actual_mode="auto",
        boiler_actual_target=15.0,
    )
    assert reached["expected_mode"] == "off"
    assert reached["expected_target"] is None
    assert reached["status"] == STATUS_WRITE
    assert reached["mode"] == "off"
    assert reached["write_mode"] is True
    assert reached["write_target"] is False

    already_off = _boiler(
        demand=False,
        ww_temperature=50.0,
        outdoor_temperature=10.0,
        boiler_actual_mode="off",
        boiler_actual_target=None,
    )
    assert already_off["status"] == STATUS_HOLD
    assert already_off["reason"] == "match"


def test_missing_ww_never_switches_boiler_off():
    missing = _boiler(
        demand=False,
        ww_temperature=None,
        outdoor_temperature=10.0,
        boiler_actual_mode="auto",
        boiler_actual_target=15.0,
    )
    assert missing["expected_mode"] == "auto"
    assert missing["expected_target"] == 15.0
    assert missing["status"] == STATUS_HOLD
    assert missing["expected_target"] is not None


def test_frost_and_missing_outdoor_keep_idle():
    frost = boiler_safe_expected(
        demand=False,
        ww_temperature=50.0,
        outdoor_temperature=-2.0,
        settings=_settings(),
    )
    assert frost == {"mode": "auto", "target": 15.0, "reason": "frost_protection"}

    frost_actual_off = _boiler(
        demand=False,
        ww_temperature=50.0,
        outdoor_temperature=-2.0,
        boiler_actual_mode="off",
        boiler_actual_target=None,
    )
    assert frost_actual_off["status"] == STATUS_WRITE
    assert frost_actual_off["mode"] == "auto"
    assert frost_actual_off["target"] == 15.0
    assert frost_actual_off["reason"] == "frost_protection"

    missing_outdoor = boiler_safe_expected(
        demand=False,
        ww_temperature=50.0,
        outdoor_temperature=None,
        settings=_settings(),
    )
    assert missing_outdoor == {
        "mode": "auto",
        "target": 15.0,
        "reason": "outdoor_missing",
    }
    missing_actual_off = _boiler(
        demand=False,
        ww_temperature=50.0,
        outdoor_temperature=None,
        boiler_actual_mode="off",
        boiler_actual_target=None,
    )
    assert missing_actual_off["mode"] == "auto"
    assert missing_actual_off["target"] == 15.0

    at_threshold = boiler_safe_expected(
        demand=False,
        ww_temperature=50.0,
        outdoor_temperature=0.0,
        settings=_settings(),
        frost_threshold=0.0,
    )
    assert at_threshold["mode"] == "off"

    custom_frost = boiler_safe_expected(
        demand=False,
        ww_temperature=50.0,
        outdoor_temperature=2.0,
        settings=_settings(),
        frost_threshold=5.0,
    )
    assert custom_frost["mode"] == "auto"
    assert custom_frost["reason"] == "frost_protection"


def test_pump_hydraulic_and_flow_hysteresis():
    closed = _pump(
        hydraulic_open=False, pump_actual_state="on", flow_temperature=35.0
    )
    assert closed["status"] == STATUS_WRITE
    assert closed["state"] == "off"
    assert closed["reason"] == "hydraulic_closed"

    above = _pump(pump_actual_state="off", flow_temperature=30.0)
    assert above["status"] == STATUS_WRITE
    assert above["state"] == "on"
    assert above["reason"] == "flow_above_on"

    below = _pump(pump_actual_state="on", flow_temperature=28.0)
    assert below["status"] == STATUS_WRITE
    assert below["state"] == "off"
    assert below["reason"] == "flow_below_off"

    hold_on = _pump(pump_actual_state="on", flow_temperature=29.5)
    assert hold_on["status"] == STATUS_HOLD
    assert hold_on["reason"] == "hysteresis_hold"
    assert hold_on["expected_state"] == "on"

    hold_off = _pump(pump_actual_state="off", flow_temperature=29.5)
    assert hold_off["status"] == STATUS_HOLD
    assert hold_off["reason"] == "hysteresis_hold"
    assert hold_off["expected_state"] == "off"


def test_missing_pump_data_blocks_or_holds():
    no_pump = _pump(pump_available=False, pump_actual_state=None)
    assert no_pump["status"] == STATUS_BLOCKED
    assert no_pump["reason"] == "pump_unavailable"

    no_hydraulic = _pump(hydraulic_available=False)
    assert no_hydraulic["status"] == STATUS_BLOCKED
    assert no_hydraulic["reason"] == "hydraulic_unavailable"

    missing_flow = _pump(pump_actual_state="on", flow_temperature=None)
    assert missing_flow["status"] == STATUS_HOLD
    assert missing_flow["reason"] == "flow_missing"
    assert missing_flow["hold"] is True


def test_missing_boiler_blocks_write():
    missing = _boiler(boiler_available=False, demand=True)
    assert missing["status"] == STATUS_BLOCKED
    assert missing["reason"] == "boiler_unavailable"

    unknown_mode = _boiler(boiler_actual_mode=None, demand=True)
    assert unknown_mode["status"] == STATUS_BLOCKED
    assert unknown_mode["reason"] == "boiler_unavailable"


def test_write_cooldown_per_entity():
    now = 10000.0
    recent = _boiler(boiler_actual_target=15.0, now_ts=now, last_write_ts=now - 100)
    assert recent["status"] == STATUS_HOLD
    assert recent["reason"] == "cooldown"

    expired = _boiler(boiler_actual_target=15.0, now_ts=now, last_write_ts=now - 301)
    assert expired["status"] == STATUS_WRITE

    pump_recent = _pump(
        flow_temperature=30.5, pump_actual_state="off", now_ts=now, last_write_ts=now - 100
    )
    assert pump_recent["status"] == STATUS_HOLD
    assert pump_recent["reason"] == "cooldown"

    pump_expired = _pump(
        flow_temperature=30.5, pump_actual_state="off", now_ts=now, last_write_ts=now - 301
    )
    assert pump_expired["status"] == STATUS_WRITE


def test_pump_minimum_on_and_off_times():
    now = 10000.0
    min_on = _pump(
        flow_temperature=28.0,
        pump_actual_state="on",
        now_ts=now,
        last_change_ts=now - 100,
        min_on_seconds=900,
    )
    assert min_on["status"] == STATUS_HOLD
    assert min_on["reason"] == "min_on_time"

    # Hydraulic closed is a safety off and bypasses the pump minimum on time.
    hydraulic = _pump(
        hydraulic_open=False,
        pump_actual_state="on",
        flow_temperature=35.0,
        now_ts=now,
        last_change_ts=now - 100,
        min_on_seconds=900,
    )
    assert hydraulic["status"] == STATUS_WRITE
    assert hydraulic["state"] == "off"

    min_off = _pump(
        flow_temperature=30.5,
        pump_actual_state="off",
        now_ts=now,
        last_change_ts=now - 100,
        min_off_seconds=300,
    )
    assert min_off["status"] == STATUS_HOLD
    assert min_off["reason"] == "min_off_time"

    after_off = _pump(
        flow_temperature=30.5,
        pump_actual_state="off",
        now_ts=now,
        last_change_ts=now - 301,
        min_off_seconds=300,
    )
    assert after_off["status"] == STATUS_WRITE


def test_plan_combines_blocked_reason():
    plan = _plan(boiler_available=False)
    assert plan["blocked"] == "boiler_unavailable"
    assert plan["boiler"]["status"] == STATUS_BLOCKED
    assert plan["pump"]["status"] == STATUS_WRITE


def test_legacy_automation_tracking_helpers():
    states = {
        "automation.a": "on",
        "automation.b": "off",
        "automation.c": "on",
        "automation.d": None,
    }
    assert automations_to_pause(states, []) == ["automation.a", "automation.c"]
    assert automations_to_pause(states, {"automation.c"}) == ["automation.a"]
    assert automations_to_restore(["automation.b", "automation.a"]) == [
        "automation.a",
        "automation.b",
    ]


if __name__ == "__main__":
    test_master_off_disables_every_write()
    test_manual_override_blocks_writes_without_restoring()
    test_boiler_demand_and_idle_actions()
    test_boiler_off_only_when_ww_reached_and_not_frosty()
    test_missing_ww_never_switches_boiler_off()
    test_frost_and_missing_outdoor_keep_idle()
    test_pump_hydraulic_and_flow_hysteresis()
    test_missing_pump_data_blocks_or_holds()
    test_missing_boiler_blocks_write()
    test_write_cooldown_per_entity()
    test_pump_minimum_on_and_off_times()
    test_plan_combines_blocked_reason()
    test_legacy_automation_tracking_helpers()
    print("plant control tests ok")
