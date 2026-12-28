"""Read-only plant model: expected boiler/pump vs actual HA state (v0.10.0).

Pure Python (no Home Assistant imports) so the decision logic runs offline in tests.
The model never writes: callers pass in observed values and compare them.
"""
from __future__ import annotations

from typing import Any

try:  # Home Assistant package import
    from .const import (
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
        DEFAULT_PLANT_BOILER_CLIMATE,
        DEFAULT_PLANT_BOILER_DEMAND_TARGET,
        DEFAULT_PLANT_BOILER_IDLE_TARGET,
        DEFAULT_PLANT_FLOW_SENSOR,
        DEFAULT_PLANT_HYDRAULIC_SENSOR,
        DEFAULT_PLANT_PUMP_OFF_BELOW,
        DEFAULT_PLANT_PUMP_ON_ABOVE,
        DEFAULT_PLANT_PUMP_SWITCH,
        DEFAULT_PLANT_WW_SENSOR,
        DEFAULT_PLANT_WW_THRESHOLD,
    )
except ImportError:  # offline tests import modules from the package directory
    from const import (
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
        DEFAULT_PLANT_BOILER_CLIMATE,
        DEFAULT_PLANT_BOILER_DEMAND_TARGET,
        DEFAULT_PLANT_BOILER_IDLE_TARGET,
        DEFAULT_PLANT_FLOW_SENSOR,
        DEFAULT_PLANT_HYDRAULIC_SENSOR,
        DEFAULT_PLANT_PUMP_OFF_BELOW,
        DEFAULT_PLANT_PUMP_ON_ABOVE,
        DEFAULT_PLANT_PUMP_SWITCH,
        DEFAULT_PLANT_WW_SENSOR,
        DEFAULT_PLANT_WW_THRESHOLD,
    )

STATE_OK = "ok"
STATE_DEVIATION = "abweichung"
TARGET_TOLERANCE = 0.1

_PUMP_ON = "on"
_PUMP_OFF = "off"


def _as_text(value: Any, default: str) -> str:
    if value in (None, ""):
        return default
    text = str(value).strip()
    return text or default


def _as_float(value: Any, default: float) -> float:
    if value in (None, ""):
        return float(default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def plant_settings(config: dict[str, Any]) -> dict[str, Any]:
    """Resolve plant-model options with defaults matching the current HA setup."""
    return {
        "boiler_climate": _as_text(
            config.get(CONF_PLANT_BOILER_CLIMATE), DEFAULT_PLANT_BOILER_CLIMATE
        ),
        "flow_sensor": _as_text(
            config.get(CONF_PLANT_FLOW_SENSOR), DEFAULT_PLANT_FLOW_SENSOR
        ),
        "ww_sensor": _as_text(config.get(CONF_PLANT_WW_SENSOR), DEFAULT_PLANT_WW_SENSOR),
        "pump_switch": _as_text(
            config.get(CONF_PLANT_PUMP_SWITCH), DEFAULT_PLANT_PUMP_SWITCH
        ),
        "hydraulic_sensor": _as_text(
            config.get(CONF_PLANT_HYDRAULIC_SENSOR), DEFAULT_PLANT_HYDRAULIC_SENSOR
        ),
        "boiler_demand_target": _as_float(
            config.get(CONF_PLANT_BOILER_DEMAND_TARGET),
            DEFAULT_PLANT_BOILER_DEMAND_TARGET,
        ),
        "boiler_idle_target": _as_float(
            config.get(CONF_PLANT_BOILER_IDLE_TARGET),
            DEFAULT_PLANT_BOILER_IDLE_TARGET,
        ),
        "ww_threshold": _as_float(
            config.get(CONF_PLANT_WW_THRESHOLD), DEFAULT_PLANT_WW_THRESHOLD
        ),
        "pump_on_above": _as_float(
            config.get(CONF_PLANT_PUMP_ON_ABOVE), DEFAULT_PLANT_PUMP_ON_ABOVE
        ),
        "pump_off_below": _as_float(
            config.get(CONF_PLANT_PUMP_OFF_BELOW), DEFAULT_PLANT_PUMP_OFF_BELOW
        ),
    }


def expected_boiler(
    demand: bool,
    ww_temperature: float | None,
    ww_threshold: float,
    demand_target: float,
    idle_target: float,
) -> dict[str, Any]:
    """Expected boiler mode/target from house heat demand and WW temperature.

    Unknown WW is treated like "WW not reached" so the boiler stays in auto idle
    rather than being switched off on missing data.
    """
    if demand:
        return {"mode": "auto", "target": float(demand_target), "reason": "demand"}
    if ww_temperature is not None and ww_temperature >= float(ww_threshold):
        return {"mode": "off", "target": None, "reason": "ww_reached"}
    return {"mode": "auto", "target": float(idle_target), "reason": "idle"}


def expected_pump(
    hydraulic_open: bool,
    flow_temperature: float | None,
    actual_state: str | None,
    on_above: float,
    off_below: float,
) -> dict[str, Any]:
    """Expected pump state using the existing flow hysteresis.

    Hydraulic closed always wins. In the deadband (or with missing flow) the
    actual pump state is preserved as hold.
    """
    if not hydraulic_open:
        return {"state": _PUMP_OFF, "hold": False, "reason": "hydraulic_closed"}
    if flow_temperature is None:
        return {"state": actual_state, "hold": True, "reason": "flow_missing"}
    if flow_temperature > float(on_above):
        return {"state": _PUMP_ON, "hold": False, "reason": "flow_above_on"}
    if flow_temperature < float(off_below):
        return {"state": _PUMP_OFF, "hold": False, "reason": "flow_below_off"}
    return {"state": actual_state, "hold": True, "reason": "hysteresis_hold"}


def _mode_matches(expected: str, actual: str | None) -> bool:
    return actual is not None and str(actual).strip().lower() == expected


def _target_matches(expected: float | None, actual: float | None) -> bool:
    if expected is None:
        return True
    if actual is None:
        return False
    return abs(float(actual) - float(expected)) <= TARGET_TOLERANCE


def _pump_matches(
    expected: str | None, actual: str | None, hold: bool
) -> bool:
    if actual not in (_PUMP_ON, _PUMP_OFF):
        return False
    if expected is None:
        return False
    return str(expected).lower() == actual


def evaluate_plant(
    *,
    demand: bool,
    heat_demand_rooms: list[str],
    boost_rooms: list[str],
    settings: dict[str, Any],
    boiler_actual_mode: str | None,
    boiler_actual_target: float | None,
    pump_actual_state: str | None,
    hydraulic_open: bool,
    flow_temperature: float | None,
    ww_temperature: float | None,
) -> dict[str, Any]:
    """Build the complete read-only plant snapshot (expected vs actual)."""
    boiler = expected_boiler(
        demand,
        ww_temperature,
        float(settings["ww_threshold"]),
        float(settings["boiler_demand_target"]),
        float(settings["boiler_idle_target"]),
    )
    pump = expected_pump(
        hydraulic_open,
        flow_temperature,
        pump_actual_state,
        float(settings["pump_on_above"]),
        float(settings["pump_off_below"]),
    )
    boiler_mode_match = _mode_matches(boiler["mode"], boiler_actual_mode)
    boiler_target_match = _target_matches(boiler["target"], boiler_actual_target)
    pump_match = _pump_matches(pump["state"], pump_actual_state, bool(pump["hold"]))

    deviations: list[str] = []
    if boiler_actual_mode is None:
        deviations.append("boiler_state_missing")
    elif not boiler_mode_match:
        deviations.append("boiler_mode")
    if boiler["target"] is not None:
        if boiler_actual_target is None:
            deviations.append("boiler_target_missing")
        elif not boiler_target_match:
            deviations.append("boiler_target")
    if pump_actual_state not in (_PUMP_ON, _PUMP_OFF):
        deviations.append("pump_state_missing")
    elif not pump_match:
        deviations.append("pump")

    return {
        "state": STATE_OK if not deviations else STATE_DEVIATION,
        "demand": bool(demand),
        "heat_demand_rooms": sorted(heat_demand_rooms),
        "boost_rooms": sorted(boost_rooms),
        "boiler_expected_mode": boiler["mode"],
        "boiler_expected_target": boiler["target"],
        "boiler_expected_reason": boiler["reason"],
        "boiler_actual_mode": boiler_actual_mode,
        "boiler_actual_target": boiler_actual_target,
        "boiler_match": bool(boiler_mode_match and boiler_target_match),
        "pump_expected": pump["state"],
        "pump_expected_reason": pump["reason"],
        "pump_hold": bool(pump["hold"]),
        "pump_actual": pump_actual_state,
        "pump_match": bool(pump_match),
        "hydraulic_open": bool(hydraulic_open),
        "flow_temperature": flow_temperature,
        "ww_temperature": ww_temperature,
        "ww_threshold": float(settings["ww_threshold"]),
        "boiler_demand_target": float(settings["boiler_demand_target"]),
        "boiler_idle_target": float(settings["boiler_idle_target"]),
        "pump_on_above": float(settings["pump_on_above"]),
        "pump_off_below": float(settings["pump_off_below"]),
        "deviations": deviations,
    }
