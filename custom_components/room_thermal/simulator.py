"""Pure-Python read-only savings what-if simulator (v1.3.0).

No Home Assistant imports: every calculation can be tested offline. The module
never writes to devices, automations or heaters. It only answers "what would
happen if the mean indoor temperature level were lowered by X K?" using a
simple linear regression of historical daily gas consumption on the daily mean
outdoor temperature.

Approximation (documented, not a guarantee): a 1 K lower mean indoor
temperature level is treated as +1 K outdoor temperature in the regression
model. The result is a scenario band, never a savings promise.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import Any, Iterable

TZ_NAME = "Europe/Berlin"

# Model minimum: at least 10 complete days with gas AND weather.
MIN_MODEL_DAYS = 10

# Document values from docs/analyse_daten.md (25 days, 2026-11-23..2026-12-17).
FALLBACK_INTERCEPT = 10.83
FALLBACK_SLOPE = -0.564
FALLBACK_SLOPE_HDD18 = 0.606
FALLBACK_R2 = 0.80
FALLBACK_BASELINE_M3_PER_DAY = 9.77

SOURCE_MODEL = "model"
SOURCE_FALLBACK = "fallback_document"
SOURCE_UNAVAILABLE = "unavailable"

DEFAULT_KWH_PER_M3 = 10.0
DEFAULT_PRICE_EUR_PER_KWH = 0.0

# Scenario definitions: temperature-equivalent reduction of the mean indoor level.
SCENARIO_DEFS: tuple[dict[str, Any], ...] = (
    {"key": "komfort_05", "label": "Komfort -0,5 K", "reduction_k": 0.5},
    {"key": "komfort_10", "label": "Komfort -1,0 K", "reduction_k": 1.0},
    {"key": "nacht_10", "label": "Nacht -1,0 K", "reduction_k": 1.0},
    {"key": "abwesenheit_10", "label": "Abwesenheit -1,0 K", "reduction_k": 1.0},
)

NON_QUANTIFIABLE = (
    "vorheizen: nicht quantifizierbar",
    "ventilverhalten: nicht quantifizierbar",
    "pumpenverhalten: nicht quantifizierbar",
)

DISCLAIMERS = (
    "Read-only Was-waere-wenn-Rechnung; keine Automatik, keine Schreibzugriffe.",
    "Naeherung: 1 K niedrigeres mittleres Raumtemperaturniveau entspricht "
    "naeherungsweise +1 K Aussentemperatur im Regressionsmodell; keine Garantie.",
    "Bandbreite aus Slope-Streuung (1 Sigma) bzw. sichtbarem Dokument-Fallback; "
    "Vorheizen, Ventil- und Pumpenverhalten sind nicht quantifizierbar.",
    "Keine Sparprognose pro Raum, kein Sparversprechen; Warmwasser, Verhalten "
    "und Lueften sind in den Tageswerten enthalten.",
)


def _finite(value: Any) -> float | None:
    try:
        val = float(value)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _day_key(key: Any) -> date | None:
    if isinstance(key, datetime):
        return key.date()
    if isinstance(key, date):
        return key
    text = str(key or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def training_days(
    records: dict[Any, dict[str, Any]] | None,
) -> tuple[list[tuple[date, float, float]], list[dict[str, Any]]]:
    """Collect complete days with gas volume and outdoor mean temperature."""
    valid: list[tuple[date, float, float]] = []
    excluded: list[dict[str, Any]] = []
    for raw_day, rec in sorted((records or {}).items(), key=lambda kv: str(kv[0])):
        if not isinstance(rec, dict):
            continue
        day = _day_key(rec.get("date", raw_day))
        if day is None:
            continue
        gas = _finite(rec.get("total_m3"))
        outdoor = _finite(rec.get("mean_outdoor_c"))
        complete = bool(rec.get("complete"))
        if not complete or gas is None or outdoor is None:
            reasons = list(rec.get("complete_reasons") or [])
            if gas is None:
                reasons.append("gas_missing")
            if outdoor is None:
                reasons.append("weather_missing")
            excluded.append({"date": day.isoformat(), "reasons": sorted(set(reasons))})
            continue
        valid.append((day, gas, outdoor))
    return valid, excluded


def linear_regression(
    xs: Iterable[float], ys: Iterable[float]
) -> dict[str, Any] | None:
    """Ordinary least squares y = intercept + slope * x with basic diagnostics."""
    x_list = [float(x) for x in xs]
    y_list = [float(y) for y in ys]
    n = len(x_list)
    if n < 2 or n != len(y_list):
        return None
    mean_x = sum(x_list) / n
    mean_y = sum(y_list) / n
    sxx = sum((x - mean_x) ** 2 for x in x_list)
    if sxx <= 0:
        return None
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(x_list, y_list))
    slope = sxy / sxx
    intercept = mean_y - slope * mean_x
    fitted = [intercept + slope * x for x in x_list]
    residuals = [y - f for y, f in zip(y_list, fitted)]
    sse = sum(r * r for r in residuals)
    sst = sum((y - mean_y) ** 2 for y in y_list)
    r2 = (1.0 - sse / sst) if sst > 0 else None
    mae = sum(abs(r) for r in residuals) / n
    residual_std = math.sqrt(sse / (n - 2)) if n > 2 else None
    slope_se = (residual_std / math.sqrt(sxx)) if residual_std is not None else None
    return {
        "intercept": intercept,
        "slope": slope,
        "slope_se": slope_se,
        "residual_std": residual_std,
        "r2": r2,
        "mae": mae,
        "max_abs_error": max(abs(r) for r in residuals),
        "n": n,
        "mean_x": mean_x,
        "mean_y": mean_y,
    }


def _confidence(source: str, n_days: int, r2: float | None) -> str:
    """Conservative confidence label; never 'high' without a long basis."""
    if source != SOURCE_MODEL:
        return "low"
    if n_days >= 28 and r2 is not None and r2 >= 0.8:
        return "medium-high"
    if n_days >= MIN_MODEL_DAYS and r2 is not None and r2 >= 0.5:
        return "medium"
    return "low"


def _round_or_none(value: float | None, digits: int = 3) -> float | None:
    return round(value, digits) if value is not None else None


def _build_scenarios(
    *,
    slope_abs: float,
    slope_low_abs: float,
    slope_high_abs: float,
    baseline_m3: float | None,
    source: str,
    confidence: str,
    data_days: int,
    kwh_per_m3: float,
    price_eur_per_kwh: float,
    cost_configured: bool,
) -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []
    for spec in SCENARIO_DEFS:
        red = float(spec["reduction_k"])
        point = max(0.0, slope_abs * red)
        low = max(0.0, slope_low_abs * red)
        high = max(0.0, slope_high_abs * red)
        low = min(low, point)
        high = max(high, point)
        kwh = point * kwh_per_m3
        pct = (point / baseline_m3 * 100.0) if baseline_m3 and baseline_m3 > 0 else None
        scenarios.append(
            {
                "key": spec["key"],
                "label": spec["label"],
                "reduction_k": red,
                "delta_m3_per_day": round(point, 3),
                "delta_m3_per_day_low": round(low, 3),
                "delta_m3_per_day_high": round(high, 3),
                "delta_kwh_per_day": round(kwh, 2),
                "delta_kwh_per_day_low": round(low * kwh_per_m3, 2),
                "delta_kwh_per_day_high": round(high * kwh_per_m3, 2),
                "delta_eur_per_day": round(kwh * price_eur_per_kwh, 2)
                if cost_configured
                else None,
                "percent_of_baseline": round(pct, 1) if pct is not None else None,
                "basis": source,
                "confidence": confidence,
                "data_days": data_days,
                "disclaimer": (
                    "Szenario-Bandbreite, keine Garantie; positive Werte = "
                    "moegliche Einsparung gegenueber dem historischen Mittel."
                ),
            }
        )
    return scenarios


def build_simulator(
    records: dict[Any, dict[str, Any]] | None,
    *,
    now: datetime | None = None,
    tz_name: str = TZ_NAME,
    kwh_per_m3: float = DEFAULT_KWH_PER_M3,
    price_eur_per_kwh: float = DEFAULT_PRICE_EUR_PER_KWH,
    data_basis_ok: bool = False,
    min_days: int = MIN_MODEL_DAYS,
    allow_fallback: bool = True,
) -> dict[str, Any]:
    """Build the read-only simulator payload from daily records."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    factor = _finite(kwh_per_m3)
    if factor is None or factor <= 0:
        factor = DEFAULT_KWH_PER_M3
    price = _finite(price_eur_per_kwh)
    if price is None or price < 0:
        price = 0.0
    cost_configured = price > 0

    valid, excluded = training_days(records)
    data_days = len(valid)
    last_update = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    base: dict[str, Any] = {
        "source": SOURCE_UNAVAILABLE,
        "available": False,
        "data_days": data_days,
        "data_basis_ok": bool(data_basis_ok),
        "gas_kwh_per_m3": factor,
        "gas_price_eur_per_kwh": price,
        "cost_configured": cost_configured,
        "non_quantifiable": list(NON_QUANTIFIABLE),
        "disclaimers": list(DISCLAIMERS),
        "assumptions": [
            "1 K niedrigeres mittleres Raumtemperaturniveau ~ +1 K Aussentemperatur "
            "im linearen Regressionsmodell (Naeherung, keine Garantie).",
            "Lineares Modell: Gas [m3/Tag] = intercept + slope * T_aussen_Tagesmittel.",
            "Szenarien sind Temperatur-aequivalente Absenkungen, kein Zeitplan und "
            "keine Automatik.",
        ],
        "last_update": last_update,
    }

    if not valid:
        base["model"] = {
            "available": False,
            "source": SOURCE_UNAVAILABLE,
            "formula": "gas_m3_per_day = intercept + slope * mean_outdoor_c",
            "reason": "no_complete_days",
            "excluded_days": excluded,
        }
        base["backtest"] = {
            "available": False,
            "source": SOURCE_UNAVAILABLE,
            "note": "Keine vollstaendigen Tage mit Gas und Wetter; keine Schaetzung.",
        }
        base["scenarios"] = []
        base["message"] = (
            "Spar-Simulator nicht verfuegbar: keine vollstaendigen Tage mit Gas "
            "und Aussentemperatur; keine Schaetzung."
        )
        return base

    reg = linear_regression(
        [x for _, _, x in valid], [y for _, y, _ in valid]
    )
    period = {
        "start": valid[0][0].isoformat(),
        "end": valid[-1][0].isoformat(),
    }
    source: str
    reason: str | None = None

    if reg is not None and data_days >= min_days and reg["slope"] < 0:
        source = SOURCE_MODEL
        slope = reg["slope"]
        intercept = reg["intercept"]
        slope_se = reg["slope_se"]
        model: dict[str, Any] = {
            "available": True,
            "source": SOURCE_MODEL,
            "formula": "gas_m3_per_day = intercept + slope * mean_outdoor_c",
            "intercept": round(intercept, 3),
            "slope": round(slope, 3),
            "slope_per_k_reduction_m3": round(-slope, 3),
            "slope_se": _round_or_none(slope_se),
            "residual_std": _round_or_none(reg["residual_std"]),
            "r2": _round_or_none(reg["r2"], 3),
            "training_days": data_days,
            "training_period": period,
            "excluded_days": excluded,
        }
        backtest = {
            "available": True,
            "scope": "in_sample_training_history",
            "days": data_days,
            "mae_m3_per_day": round(reg["mae"], 3),
            "r2": _round_or_none(reg["r2"], 3),
            "max_abs_error_m3": round(reg["max_abs_error"], 3),
            "note": (
                "In-Sample-Backtest auf den Historien-Tagen; keine Prognoseguete "
                "fuer kuenftige Tage."
            ),
        }
        baseline_m3 = reg["mean_y"]
        slope_abs = -slope
        if slope_se is not None:
            slope_low_abs = max(0.0, slope_abs - slope_se)
            slope_high_abs = slope_abs + slope_se
        else:
            slope_low_abs = slope_abs
            slope_high_abs = slope_abs
        confidence = _confidence(source, data_days, reg["r2"])
        base["model"] = model
        base["backtest"] = backtest
    elif allow_fallback:
        source = SOURCE_FALLBACK
        if reg is None:
            reason = "regression_not_possible"
        elif data_days < min_days:
            reason = "too_few_days"
        elif reg["slope"] >= 0:
            reason = "slope_non_negative"
        else:
            reason = "model_not_available"
        slope_abs = abs(FALLBACK_SLOPE)
        slope_low_abs = abs(FALLBACK_SLOPE)
        slope_high_abs = abs(FALLBACK_SLOPE_HDD18)
        baseline_m3 = FALLBACK_BASELINE_M3_PER_DAY
        confidence = "low"
        base["model"] = {
            "available": False,
            "source": SOURCE_FALLBACK,
            "reason": reason,
            "formula": "gas_m3_per_day = 10.83 - 0.564 * mean_outdoor_c",
            "intercept": FALLBACK_INTERCEPT,
            "slope": FALLBACK_SLOPE,
            "slope_per_k_reduction_m3": abs(FALLBACK_SLOPE),
            "slope_band_per_k_m3": [abs(FALLBACK_SLOPE), FALLBACK_SLOPE_HDD18],
            "hdd18_m3_per_degree_day": FALLBACK_SLOPE_HDD18,
            "documented_r2": FALLBACK_R2,
            "documented_mean_m3_per_day": FALLBACK_BASELINE_M3_PER_DAY,
            "training_days": data_days,
            "training_period": period,
            "excluded_days": excluded,
            "note": (
                "Fallback auf Dokumentwerte aus docs/analyse_daten.md "
                "(25 Tage, 2026-11-23..2026-12-17); sichtbar markiert."
            ),
        }
        base["backtest"] = {
            "available": False,
            "source": SOURCE_FALLBACK,
            "documented_r2": FALLBACK_R2,
            "mae_m3_per_day": None,
            "note": (
                "Kein Influx-Backtest moeglich; nur dokumentierter r2=0.80 aus "
                "docs/analyse_daten.md."
            ),
        }
    else:
        base["model"] = {
            "available": False,
            "source": SOURCE_UNAVAILABLE,
            "reason": reason or "model_not_available",
            "excluded_days": excluded,
        }
        base["backtest"] = {
            "available": False,
            "source": SOURCE_UNAVAILABLE,
            "note": "Keine Schaetzung ohne Datenbasis.",
        }
        base["scenarios"] = []
        base["message"] = (
            f"Spar-Simulator nicht verfuegbar: {reason or 'model_not_available'}; "
            "keine Schaetzung."
        )
        return base

    scenarios = _build_scenarios(
        slope_abs=slope_abs,
        slope_low_abs=slope_low_abs,
        slope_high_abs=slope_high_abs,
        baseline_m3=baseline_m3,
        source=source,
        confidence=confidence,
        data_days=data_days,
        kwh_per_m3=factor,
        price_eur_per_kwh=price,
        cost_configured=cost_configured,
    )

    base["source"] = source
    base["available"] = True
    base["scenarios"] = scenarios
    base["baseline_m3_per_day"] = round(baseline_m3, 2) if baseline_m3 is not None else None
    base["confidence"] = confidence
    base["message"] = (
        f"Spar-Simulator ({source}): {data_days} vollstaendige Tage; "
        "read-only Szenario-Bandbreiten, keine Spargarantie."
    )
    if source == SOURCE_FALLBACK:
        base["message"] += " Fallback auf Dokumentwerte."
    if not data_basis_ok:
        base["message"] += " Datenbasis-Gate noch nicht erfuellt."
    return base


def unavailable_simulator(reason: str = "not_computed", *, data_basis_ok: bool = False) -> dict[str, Any]:
    """Explicit unavailable payload (used when the coordinator isolates errors)."""
    payload = build_simulator({}, data_basis_ok=data_basis_ok, allow_fallback=False)
    payload["source"] = SOURCE_UNAVAILABLE
    payload["model"]["reason"] = reason
    payload["message"] = f"Spar-Simulator nicht verfuegbar: {reason}; keine Schaetzung."
    return payload
