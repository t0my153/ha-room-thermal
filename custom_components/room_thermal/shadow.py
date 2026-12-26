"""Pure shadow target computation for presence-aware setpoints.

This module is read-only: its result is exposed for comparison only and must
never feed the actual coordinator control path, boiler demand or writes.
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
