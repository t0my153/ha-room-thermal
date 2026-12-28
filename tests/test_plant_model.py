"""Offline tests for the v0.10.0 read-only plant model. Run: python3 tests/test_plant_model.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from const import (  # noqa: E402
    CONF_PLANT_BOILER_CLIMATE,
    CONF_PLANT_BOILER_DEMAND_TARGET,
    CONF_PLANT_BOILER_IDLE_TARGET,
    CONF_PLANT_FLOW_SENSOR,
    CONF_PLANT_HYDRAULIC_SENSOR,
    CONF_PLANT_PUMP_OFF_BELOW,
    CONF_PLANT_PUMP_ON_ABOVE,
    CONF_PLANT_PUMP_SWITCH,
    CONF_PLANT_WW_SENSOR,
    CONF_PLANT_WW_THRESHOLD,
)
from plant_model import (  # noqa: E402
    STATE_DEVIATION,
    STATE_OK,
    evaluate_plant,
    expected_boiler,
    expected_pump,
    plant_settings,
)


def _settings():
    return plant_settings({})


def _evaluate(**overrides):
    params = dict(
        demand=False,
        heat_demand_rooms=[],
        boost_rooms=[],
        settings=_settings(),
        boiler_actual_mode="auto",
        boiler_actual_target=15.0,
        pump_actual_state="off",
        hydraulic_open=True,
        flow_temperature=25.0,
        ww_temperature=40.0,
    )
    params.update(overrides)
    return evaluate_plant(**params)


def test_plant_defaults_match_live_ha_setup():
    settings = plant_settings({})
    assert settings["boiler_climate"] == "climate.e3_vitodens_200_04202_heizung"
    assert settings["flow_sensor"] == "sensor.e3_vitodens_200_04202_vorlauftemperatur"
    assert settings["ww_sensor"] == "sensor.e3_vitodens_200_04202_ww_speichertemperatur"
    assert settings["pump_switch"] == "switch.heizkreisverteiler_umwalzpumpe"
    assert settings["hydraulic_sensor"] == "binary_sensor.deckenheizung_hydraulisch_offen"
    assert settings["boiler_demand_target"] == 21.0
    assert settings["boiler_idle_target"] == 15.0
    assert settings["ww_threshold"] == 48.0
    assert settings["pump_on_above"] == 29.9
    assert settings["pump_off_below"] == 29.0


def test_plant_settings_override_and_bad_values():
    settings = plant_settings(
        {
            CONF_PLANT_BOILER_CLIMATE: "climate.example_boiler",
            CONF_PLANT_FLOW_SENSOR: "sensor.example_flow",
            CONF_PLANT_WW_SENSOR: "sensor.example_ww",
            CONF_PLANT_PUMP_SWITCH: "switch.example_pump",
            CONF_PLANT_HYDRAULIC_SENSOR: "binary_sensor.example_hydraulic",
            CONF_PLANT_BOILER_DEMAND_TARGET: "22.5",
            CONF_PLANT_BOILER_IDLE_TARGET: "14",
            CONF_PLANT_WW_THRESHOLD: 50,
            CONF_PLANT_PUMP_ON_ABOVE: "35.5",
            CONF_PLANT_PUMP_OFF_BELOW: "34.0",
        }
    )
    assert settings["boiler_climate"] == "climate.example_boiler"
    assert settings["boiler_demand_target"] == 22.5
    assert settings["boiler_idle_target"] == 14.0
    assert settings["ww_threshold"] == 50.0
    assert settings["pump_on_above"] == 35.5
    assert settings["pump_off_below"] == 34.0
    fallback = plant_settings({CONF_PLANT_WW_THRESHOLD: "not-a-number"})
    assert fallback["ww_threshold"] == 48.0


def test_expected_boiler_modes():
    demand = expected_boiler(True, 60.0, 48.0, 21.0, 15.0)
    assert demand == {"mode": "auto", "target": 21.0, "reason": "demand"}
    idle = expected_boiler(False, 47.9, 48.0, 21.0, 15.0)
    assert idle == {"mode": "auto", "target": 15.0, "reason": "idle"}
    off = expected_boiler(False, 48.0, 48.0, 21.0, 15.0)
    assert off == {"mode": "off", "target": None, "reason": "ww_reached"}
    # Unknown WW never switches the boiler off.
    unknown = expected_boiler(False, None, 48.0, 21.0, 15.0)
    assert unknown == {"mode": "auto", "target": 15.0, "reason": "idle"}


def test_expected_pump_hysteresis_and_hydraulic_gate():
    closed = expected_pump(False, 40.0, "on", 29.9, 29.0)
    assert closed == {"state": "off", "hold": False, "reason": "hydraulic_closed"}
    above = expected_pump(True, 30.0, "off", 29.9, 29.0)
    assert above == {"state": "on", "hold": False, "reason": "flow_above_on"}
    at_on_threshold = expected_pump(True, 29.9, "off", 29.9, 29.0)
    assert at_on_threshold == {"state": "off", "hold": True, "reason": "hysteresis_hold"}
    deadband = expected_pump(True, 29.5, "on", 29.9, 29.0)
    assert deadband == {"state": "on", "hold": True, "reason": "hysteresis_hold"}
    at_off_threshold = expected_pump(True, 29.0, "on", 29.9, 29.0)
    assert at_off_threshold == {"state": "on", "hold": True, "reason": "hysteresis_hold"}
    below = expected_pump(True, 28.9, "on", 29.9, 29.0)
    assert below == {"state": "off", "hold": False, "reason": "flow_below_off"}
    missing_flow = expected_pump(True, None, "on", 29.9, 29.0)
    assert missing_flow == {"state": "on", "hold": True, "reason": "flow_missing"}


def test_evaluate_plant_matching_state_is_ok():
    snapshot = _evaluate(
        demand=True,
        heat_demand_rooms=["Room B", "Room A"],
        boost_rooms=["Room C"],
        boiler_actual_mode="auto",
        boiler_actual_target=21.0,
        pump_actual_state="on",
        hydraulic_open=True,
        flow_temperature=31.0,
        ww_temperature=45.0,
    )
    assert snapshot["state"] == STATE_OK
    assert snapshot["deviations"] == []
    assert snapshot["demand"] is True
    assert snapshot["heat_demand_rooms"] == ["Room A", "Room B"]
    assert snapshot["boost_rooms"] == ["Room C"]
    assert snapshot["boiler_expected_mode"] == "auto"
    assert snapshot["boiler_expected_target"] == 21.0
    assert snapshot["boiler_actual_mode"] == "auto"
    assert snapshot["boiler_actual_target"] == 21.0
    assert snapshot["boiler_match"] is True
    assert snapshot["pump_expected"] == "on"
    assert snapshot["pump_actual"] == "on"
    assert snapshot["pump_match"] is True
    assert snapshot["pump_hold"] is False
    assert snapshot["hydraulic_open"] is True
    assert snapshot["flow_temperature"] == 31.0
    assert snapshot["ww_temperature"] == 45.0
    assert snapshot["ww_threshold"] == 48.0


def test_evaluate_plant_off_mode_only_compares_mode():
    snapshot = _evaluate(
        demand=False,
        ww_temperature=52.0,
        boiler_actual_mode="off",
        boiler_actual_target=15.0,
        pump_actual_state="off",
        hydraulic_open=True,
        flow_temperature=28.0,
    )
    assert snapshot["boiler_expected_mode"] == "off"
    assert snapshot["boiler_expected_target"] is None
    assert snapshot["boiler_match"] is True
    assert snapshot["pump_expected"] == "off"
    assert snapshot["pump_match"] is True
    assert snapshot["state"] == STATE_OK


def test_evaluate_plant_detects_boiler_mode_and_target_deviations():
    mode = _evaluate(
        demand=False,
        ww_temperature=52.0,
        boiler_actual_mode="auto",
        boiler_actual_target=15.0,
        pump_actual_state="off",
        hydraulic_open=True,
        flow_temperature=25.0,
    )
    assert mode["state"] == STATE_DEVIATION
    assert mode["boiler_match"] is False
    assert "boiler_mode" in mode["deviations"]

    target = _evaluate(
        demand=True,
        boiler_actual_mode="auto",
        boiler_actual_target=17.0,
        pump_actual_state="on",
        hydraulic_open=True,
        flow_temperature=31.0,
    )
    assert target["state"] == STATE_DEVIATION
    assert target["boiler_match"] is False
    assert target["deviations"] == ["boiler_target"]

    # Small target differences within the 0.1 K tolerance count as a match.
    close = _evaluate(
        demand=True,
        boiler_actual_mode="AUTO",
        boiler_actual_target=21.05,
        pump_actual_state="on",
        hydraulic_open=True,
        flow_temperature=31.0,
    )
    assert close["state"] == STATE_OK
    assert "boiler_target" in _evaluate(
        demand=True,
        boiler_actual_mode="auto",
        boiler_actual_target=21.2,
        pump_actual_state="on",
        hydraulic_open=True,
        flow_temperature=31.0,
    )["deviations"]


def test_evaluate_plant_pump_hold_and_deviation():
    hold_on = _evaluate(
        pump_actual_state="on", hydraulic_open=True, flow_temperature=29.5
    )
    assert hold_on["pump_hold"] is True
    assert hold_on["pump_expected"] == "on"
    assert hold_on["pump_match"] is True
    assert hold_on["state"] == STATE_OK

    hold_off = _evaluate(
        pump_actual_state="off", hydraulic_open=True, flow_temperature=29.5
    )
    assert hold_off["pump_hold"] is True
    assert hold_off["pump_expected"] == "off"
    assert hold_off["pump_match"] is True
    assert hold_off["state"] == STATE_OK

    hydraulic = _evaluate(
        pump_actual_state="on", hydraulic_open=False, flow_temperature=35.0
    )
    assert hydraulic["pump_expected"] == "off"
    assert hydraulic["pump_match"] is False
    assert hydraulic["deviations"] == ["pump"]
    assert hydraulic["state"] == STATE_DEVIATION


def test_evaluate_plant_missing_actual_values_are_deviations():
    missing = _evaluate(
        demand=True,
        boiler_actual_mode=None,
        boiler_actual_target=None,
        pump_actual_state=None,
    )
    assert missing["state"] == STATE_DEVIATION
    assert "boiler_state_missing" in missing["deviations"]
    assert "boiler_target_missing" in missing["deviations"]
    assert "pump_state_missing" in missing["deviations"]
    assert missing["boiler_match"] is False
    assert missing["pump_match"] is False


def test_evaluate_plant_uses_custom_settings():
    settings = plant_settings(
        {
            CONF_PLANT_BOILER_DEMAND_TARGET: 22.0,
            CONF_PLANT_BOILER_IDLE_TARGET: 16.0,
            CONF_PLANT_WW_THRESHOLD: 50.0,
            CONF_PLANT_PUMP_ON_ABOVE: 35.0,
            CONF_PLANT_PUMP_OFF_BELOW: 33.0,
        }
    )
    demand = _evaluate(
        demand=True,
        settings=settings,
        boiler_actual_mode="auto",
        boiler_actual_target=22.0,
        pump_actual_state="off",
        hydraulic_open=True,
        flow_temperature=36.0,
    )
    assert demand["boiler_expected_target"] == 22.0
    assert demand["pump_expected"] == "on"
    assert demand["state"] == STATE_DEVIATION  # actual pump is still off
    idle = _evaluate(
        demand=False,
        settings=settings,
        ww_temperature=49.0,
        boiler_actual_mode="auto",
        boiler_actual_target=16.0,
        pump_actual_state="off",
        hydraulic_open=True,
        flow_temperature=34.0,
    )
    assert idle["boiler_expected_target"] == 16.0
    assert idle["pump_hold"] is True
    assert idle["state"] == STATE_OK


if __name__ == "__main__":
    test_plant_defaults_match_live_ha_setup()
    test_plant_settings_override_and_bad_values()
    test_expected_boiler_modes()
    test_expected_pump_hysteresis_and_hydraulic_gate()
    test_evaluate_plant_matching_state_is_ok()
    test_evaluate_plant_off_mode_only_compares_mode()
    test_evaluate_plant_detects_boiler_mode_and_target_deviations()
    test_evaluate_plant_pump_hold_and_deviation()
    test_evaluate_plant_missing_actual_values_are_deviations()
    test_evaluate_plant_uses_custom_settings()
    print("plant model tests ok")
