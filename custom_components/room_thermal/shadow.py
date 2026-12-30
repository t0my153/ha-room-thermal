"""Pure presence-aware target computation.

compute_shadow_target is read-only and exposed for comparison. When the opt-in
calendar control switch is ON, compute_active_target reuses the same
precedence for the active room target path. With the switch OFF the legacy
active path is used unchanged.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

try:
    from .presence import normalize_haus_modus
except ImportError:  # loaded flat from the component directory in tests
    from presence import normalize_haus_modus

SHADOW_URLAUB_TARGET = 7.0


@dataclass(frozen=True)
class ShadowTarget:
    mode: str
    target: float
    reason: str


def _number_or_fallback(value: Any, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(fallback)
    if not math.isfinite(number):
        return float(fallback)
    return number


def compute_shadow_target(
    *,
    boost_active: bool = False,
    override_mode: str | None = None,
    haus_modus: Any = "zuhause",
    house_absent: bool = False,
    room_person_absent: bool = False,
    comfort_window_active: bool = False,
    comfort_temp: float = 20.0,
    eco_temp: float = 17.0,
    absent_temp: Any = None,
    night_temp: Any = None,
) -> ShadowTarget:
    """Propose a shadow-only target following the agreed precedence.

    boost > explicit comfort/eco override > urlaub (7 C) > room person absent
    > nacht (night_temp, fallback eco) > abwesend (house_absent or
    haus_modus abwesend; absent_temp, fallback eco) > zuhause comfort window
    (comfort_temp) > eco_temp.
    """
    comfort = _number_or_fallback(comfort_temp, 20.0)
    eco = _number_or_fallback(eco_temp, 17.0)
    mode = normalize_haus_modus(haus_modus)
    if boost_active:
        return ShadowTarget("boost", 21.0, "boost")
    if override_mode == "comfort":
        return ShadowTarget("comfort", comfort, "override_comfort")
    if override_mode == "eco":
        return ShadowTarget("eco", eco, "override_eco")
    if mode == "urlaub":
        return ShadowTarget("urlaub", SHADOW_URLAUB_TARGET, "urlaub")
    if room_person_absent:
        return ShadowTarget("eco", eco, "room_person_absent")
    if mode == "nacht":
        return ShadowTarget(
            "nacht", _number_or_fallback(night_temp, eco), "house_mode_nacht"
        )
    if mode == "abwesend" or (house_absent and mode == "zuhause"):
        reason = "house_mode_abwesend" if mode == "abwesend" else "house_presence_absent"
        return ShadowTarget(
            "abwesend", _number_or_fallback(absent_temp, eco), reason
        )
    if mode == "zuhause" and comfort_window_active:
        return ShadowTarget("comfort", comfort, "comfort_window")
    return ShadowTarget("eco", eco, "eco")


def compute_active_target(
    *,
    calendar_control_enabled: bool = False,
    boost_active: bool = False,
    override_mode: str | None = None,
    haus_modus: Any = "zuhause",
    house_absent: bool = False,
    room_person_absent: bool = False,
    comfort_window_active: bool = False,
    comfort_temp: float = 20.0,
    eco_temp: float = 17.0,
    absent_temp: Any = None,
    night_temp: Any = None,
) -> ShadowTarget:
    """Return the active base target for the current room.

    With calendar control enabled this is exactly the shadow precedence
    (boost > override > urlaub > room person absent > nacht > abwesend >
    comfort window > eco). With calendar control disabled the previous
    active path stays unchanged: boost > override > urlaub > comfort window
    > eco.
    """
    if calendar_control_enabled:
        return compute_shadow_target(
            boost_active=boost_active,
            override_mode=override_mode,
            haus_modus=haus_modus,
            house_absent=house_absent,
            room_person_absent=room_person_absent,
            comfort_window_active=comfort_window_active,
            comfort_temp=comfort_temp,
            eco_temp=eco_temp,
            absent_temp=absent_temp,
            night_temp=night_temp,
        )
    comfort = _number_or_fallback(comfort_temp, 20.0)
    eco = _number_or_fallback(eco_temp, 17.0)
    mode = normalize_haus_modus(haus_modus)
    if boost_active:
        return ShadowTarget("boost", 21.0, "boost")
    if override_mode == "comfort":
        return ShadowTarget("comfort", comfort, "override_comfort")
    if override_mode == "eco":
        return ShadowTarget("eco", eco, "override_eco")
    if mode == "urlaub":
        return ShadowTarget("urlaub", SHADOW_URLAUB_TARGET, "urlaub")
    if mode == "zuhause" and comfort_window_active:
        return ShadowTarget("comfort", comfort, "comfort_window")
    return ShadowTarget("eco", eco, "eco")
