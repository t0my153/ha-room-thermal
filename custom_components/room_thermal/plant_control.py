"""Pure decisions for active house plant control (v0.11.0).

No Home Assistant imports: callers pass observations, settings and timestamps.
The module never writes; it only decides whether a boiler or pump write is
allowed and which value it should target.
"""
from __future__ import annotations

from typing import Any

try:  # Home Assistant package import
    from .const import (
        DEFAULT_PLANT_FROST_THRESHOLD,
        PLANT_PUMP_MIN_OFF_SECONDS,
        PLANT_PUMP_MIN_ON_SECONDS,
        PLANT_WRITE_MIN_INTERVAL_SECONDS,
    )
    from .plant_model import TARGET_TOLERANCE, expected_boiler, expected_pump
except ImportError:  # offline tests import modules from the package directory
    from const import (
        DEFAULT_PLANT_FROST_THRESHOLD,
        PLANT_PUMP_MIN_OFF_SECONDS,
        PLANT_PUMP_MIN_ON_SECONDS,
        PLANT_WRITE_MIN_INTERVAL_SECONDS,
    )
    from plant_model import TARGET_TOLERANCE, expected_boiler, expected_pump

STATUS_WRITE = "write"
STATUS_HOLD = "hold"
STATUS_BLOCKED = "blocked"
STATUS_DISABLED = "disabled"

_PUMP_ON = "on"
_PUMP_OFF = "off"


def _normalize(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip().lower()
    return text or None


def boiler_safe_expected(
    *,
    demand: bool,
    ww_temperature: float | None,
    outdoor_temperature: float | None,
    settings: dict[str, Any],
    frost_threshold: float = DEFAULT_PLANT_FROST_THRESHOLD,
) -> dict[str, Any]:
    """Expected boiler mode with frost and missing-sensor safety applied.

    The boiler may only be switched to off when WW has reached its threshold
    AND the outdoor temperature is known and at/above the frost threshold.
    Missing WW, missing outdoor or frost keeps the conservative idle mode.
    """
    expected = expected_boiler(
        demand,
        ww_temperature,
        float(settings["ww_threshold"]),
        float(settings["boiler_demand_target"]),
        float(settings["boiler_idle_target"]),
    )
    if expected["mode"] != "off":
        return expected
    idle_target = float(settings["boiler_idle_target"])
    if ww_temperature is None:
        return {"mode": "auto", "target": idle_target, "reason": "ww_missing"}
    if outdoor_temperature is None:
        return {"mode": "auto", "target": idle_target, "reason": "outdoor_missing"}
    if float(outdoor_temperature) < float(frost_threshold):
        return {"mode": "auto", "target": idle_target, "reason": "frost_protection"}
    return expected


def decide_boiler_write(
    *,
    enabled: bool,
    manual_override: bool,
    demand: bool,
    ww_temperature: float | None,
    outdoor_temperature: float | None,
    boiler_available: bool,
    boiler_actual_mode: str | None,
    boiler_actual_target: float | None,
    settings: dict[str, Any],
    now_ts: float,
    last_write_ts: float | None = None,
    frost_threshold: float = DEFAULT_PLANT_FROST_THRESHOLD,
    min_interval_seconds: float = PLANT_WRITE_MIN_INTERVAL_SECONDS,
    tolerance: float = TARGET_TOLERANCE,
) -> dict[str, Any]:
    """Decide whether the boiler needs a mode/target write."""
    expected = boiler_safe_expected(
        demand=demand,
        ww_temperature=ww_temperature,
        outdoor_temperature=outdoor_temperature,
        settings=settings,
        frost_threshold=frost_threshold,
    )
    result: dict[str, Any] = {
        "status": STATUS_DISABLED,
        "reason": "control_off",
        "expected_mode": expected["mode"],
        "expected_target": expected["target"],
        "expected_reason": expected["reason"],
        "mode": expected["mode"],
        "target": expected["target"],
        "write_mode": False,
        "write_target": False,
    }
    if not enabled:
        return result
    if manual_override:
        result.update(status=STATUS_DISABLED, reason="manual_override")
        return result
    actual_mode = _normalize(boiler_actual_mode)
    if not boiler_available or actual_mode is None:
        result.update(status=STATUS_BLOCKED, reason="boiler_unavailable")
        return result

    write_mode = actual_mode != expected["mode"]
    write_target = False
    if expected["mode"] == "auto" and expected["target"] is not None:
        if boiler_actual_target is None or abs(
            float(boiler_actual_target) - float(expected["target"])
        ) > float(tolerance):
            write_target = True
    if not write_mode and not write_target:
        result.update(status=STATUS_HOLD, reason="match")
        return result
    result.update(write_mode=write_mode, write_target=write_target)
    if last_write_ts is not None and (
        float(now_ts) - float(last_write_ts) < float(min_interval_seconds)
    ):
        result.update(status=STATUS_HOLD, reason="cooldown")
        return result
    result.update(status=STATUS_WRITE, reason=expected["reason"])
    return result


def decide_pump_write(
    *,
    enabled: bool,
    manual_override: bool,
    pump_available: bool,
    pump_actual_state: str | None,
    hydraulic_available: bool,
    hydraulic_open: bool,
    flow_temperature: float | None,
    settings: dict[str, Any],
    now_ts: float,
    last_write_ts: float | None = None,
    last_change_ts: float | None = None,
    min_interval_seconds: float = PLANT_WRITE_MIN_INTERVAL_SECONDS,
    min_on_seconds: float = PLANT_PUMP_MIN_ON_SECONDS,
    min_off_seconds: float = PLANT_PUMP_MIN_OFF_SECONDS,
) -> dict[str, Any]:
    """Decide whether the pump needs an on/off write."""
    actual = _normalize(pump_actual_state)
    if actual not in (_PUMP_ON, _PUMP_OFF):
        actual = None
    expected = expected_pump(
        hydraulic_open,
        flow_temperature,
        actual,
        float(settings["pump_on_above"]),
        float(settings["pump_off_below"]),
    )
    result: dict[str, Any] = {
        "status": STATUS_DISABLED,
        "reason": "control_off",
        "expected_state": expected["state"],
        "expected_reason": expected["reason"],
        "hold": bool(expected["hold"]),
        "state": expected["state"],
        "target": expected["state"],
    }
    if not enabled:
        return result
    if manual_override:
        result.update(status=STATUS_DISABLED, reason="manual_override")
        return result
    if not pump_available or actual is None:
        result.update(status=STATUS_BLOCKED, reason="pump_unavailable")
        return result
    if not hydraulic_available:
        result.update(status=STATUS_BLOCKED, reason="hydraulic_unavailable")
        return result
    if expected["hold"]:
        result.update(status=STATUS_HOLD, reason=expected["reason"])
        return result
    desired = expected["state"]
    if desired not in (_PUMP_ON, _PUMP_OFF):
        result.update(status=STATUS_HOLD, reason="unknown_target")
        return result
    if desired == actual:
        result.update(status=STATUS_HOLD, reason="match")
        return result
    if last_write_ts is not None and (
        float(now_ts) - float(last_write_ts) < float(min_interval_seconds)
    ):
        result.update(status=STATUS_HOLD, reason="cooldown")
        return result
    if last_change_ts is not None:
        age = float(now_ts) - float(last_change_ts)
        reason = expected["reason"]
        if (
            desired == _PUMP_OFF
            and actual == _PUMP_ON
            and reason != "hydraulic_closed"
            and age < float(min_on_seconds)
        ):
            result.update(status=STATUS_HOLD, reason="min_on_time")
            return result
        if (
            desired == _PUMP_ON
            and actual == _PUMP_OFF
            and age < float(min_off_seconds)
        ):
            result.update(status=STATUS_HOLD, reason="min_off_time")
            return result
    result.update(status=STATUS_WRITE, reason=expected["reason"])
    return result


def plan_plant_control(
    *,
    enabled: bool,
    manual_override: bool,
    demand: bool,
    settings: dict[str, Any],
    boiler_available: bool,
    boiler_actual_mode: str | None,
    boiler_actual_target: float | None,
    pump_available: bool,
    pump_actual_state: str | None,
    hydraulic_available: bool,
    hydraulic_open: bool,
    flow_temperature: float | None,
    ww_temperature: float | None,
    outdoor_temperature: float | None,
    now_ts: float,
    last_boiler_write_ts: float | None = None,
    last_pump_write_ts: float | None = None,
    last_pump_change_ts: float | None = None,
    frost_threshold: float = DEFAULT_PLANT_FROST_THRESHOLD,
    min_interval_seconds: float = PLANT_WRITE_MIN_INTERVAL_SECONDS,
    min_on_seconds: float = PLANT_PUMP_MIN_ON_SECONDS,
    min_off_seconds: float = PLANT_PUMP_MIN_OFF_SECONDS,
) -> dict[str, Any]:
    """Combine boiler and pump decisions for one control tick."""
    boiler = decide_boiler_write(
        enabled=enabled,
        manual_override=manual_override,
        demand=demand,
        ww_temperature=ww_temperature,
        outdoor_temperature=outdoor_temperature,
        boiler_available=boiler_available,
        boiler_actual_mode=boiler_actual_mode,
        boiler_actual_target=boiler_actual_target,
        settings=settings,
        now_ts=now_ts,
        last_write_ts=last_boiler_write_ts,
        frost_threshold=frost_threshold,
        min_interval_seconds=min_interval_seconds,
    )
    pump = decide_pump_write(
        enabled=enabled,
        manual_override=manual_override,
        pump_available=pump_available,
        pump_actual_state=pump_actual_state,
        hydraulic_available=hydraulic_available,
        hydraulic_open=hydraulic_open,
        flow_temperature=flow_temperature,
        settings=settings,
        now_ts=now_ts,
        last_write_ts=last_pump_write_ts,
        last_change_ts=last_pump_change_ts,
        min_interval_seconds=min_interval_seconds,
        min_on_seconds=min_on_seconds,
        min_off_seconds=min_off_seconds,
    )
    blocked: str | None = None
    if enabled and manual_override:
        blocked = "manual_override"
    elif enabled:
        for decision in (boiler, pump):
            if decision["status"] == STATUS_BLOCKED:
                blocked = decision["reason"]
                break
    return {
        "enabled": bool(enabled),
        "manual_override": bool(manual_override),
        "boiler": boiler,
        "pump": pump,
        "blocked": blocked,
    }


def automations_to_pause(
    states: dict[str, str | None], already_paused: set[str] | list[str] | None = None
) -> list[str]:
    """Legacy automations that are currently ON and not yet tracked as paused."""
    paused = set(already_paused or ())
    return [
        entity_id
        for entity_id, state in states.items()
        if _normalize(state) == "on" and entity_id not in paused
    ]


def automations_to_restore(paused: set[str] | list[str] | None) -> list[str]:
    """Automations previously paused by room_thermal, in stable order."""
    return sorted(set(paused or ()))
