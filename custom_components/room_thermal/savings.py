"""Pure-Python gas tracker calculations (v1.2.0, read-only, gas only).

Deliberately free of Home Assistant imports so every formula can be tested
offline. The module never writes to devices, automations or the heating system.

Scope: gas consumption only. No pump electricity, no savings claims before the
post-v1.0 data gate (>= 28 complete, comparable days) is satisfied.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

TZ_NAME = "Europe/Berlin"

# Weather normalisation
DEGREE_DAY_BASE = 15.0

# Historical baseline from the InfluxDB evaluation (docs/analyse_daten.md).
# Period 23.11.-17.12. inclusive; half-open: 2026-11-23 <= day < 2026-12-18.
GAS_BASELINE_START = date(2026, 11, 23)
GAS_BASELINE_END = date(2026, 12, 18)
FALLBACK_BASELINE_TOTAL_M3 = 244.3
FALLBACK_BASELINE_DAYS = 25
FALLBACK_BASELINE_AVG_M3 = round(FALLBACK_BASELINE_TOTAL_M3 / FALLBACK_BASELINE_DAYS, 2)
BASELINE_SOURCE_INFLUX = "influx"
BASELINE_SOURCE_FALLBACK = "fallback_document"

# Data gate after v1.0 went live on 2026-12-29 09:37 CET: only full days after
# the activation day count (i.e. starting 2026-12-30).
GATE_START = date(2026, 12, 29)
GATE_REQUIRED_DAYS = 28

# Completeness heuristics for daily "today" counter values.
MIN_DAILY_SAMPLES = 10
MIN_TEMP_SAMPLES = 10
COMPLETE_START_HOUR = 2
COMPLETE_END_HOUR = 22

# Cost defaults (price 0.0 => costs disabled / cost_eur = None)
DEFAULT_KWH_PER_M3 = 10.0
DEFAULT_PRICE_EUR_PER_KWH = 0.0

_FRACTION_RE = re.compile(r"(\.\d{6})\d+")


def _parse_ts(value: Any) -> float | None:
    """Parse an InfluxDB timestamp into a UTC epoch float; tolerate junk."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        val = float(value)
        return val if math.isfinite(val) else None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    text = _FRACTION_RE.sub(r"\1", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            val = float(text)
        except ValueError:
            return None
        return val if math.isfinite(val) else None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _finite_float(value: Any) -> float | None:
    try:
        val = float(value)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def local_day(ts: float, tz_name: str = TZ_NAME) -> date:
    """Local calendar day (Europe/Berlin by default) for a UTC epoch."""
    return datetime.fromtimestamp(ts, ZoneInfo(tz_name)).date()


def daily_max_from_points(
    points: Iterable[tuple[Any, Any]], tz_name: str = TZ_NAME
) -> dict[date, dict[str, Any]]:
    """Max value per local day from raw (timestamp, value) samples.

    Negative and non-finite values are ignored. The "heute" sensors reset
    around local midnight, so the daily maximum is the day's consumption.
    """
    tz = ZoneInfo(tz_name)
    out: dict[date, dict[str, Any]] = {}
    for raw_ts, raw_val in points:
        ts = _parse_ts(raw_ts)
        val = _finite_float(raw_val)
        if ts is None or val is None or val < 0:
            continue
        day = datetime.fromtimestamp(ts, tz).date()
        rec = out.get(day)
        if rec is None:
            out[day] = {"max": val, "count": 1, "first_ts": ts, "last_ts": ts}
        else:
            rec["count"] += 1
            rec["max"] = max(rec["max"], val)
            rec["first_ts"] = min(rec["first_ts"], ts)
            rec["last_ts"] = max(rec["last_ts"], ts)
    return out


def daily_mean_from_points(
    points: Iterable[tuple[Any, Any]], tz_name: str = TZ_NAME
) -> dict[date, dict[str, Any]]:
    """Mean value per local day from raw (timestamp, value) temperature samples."""
    tz = ZoneInfo(tz_name)
    sums: dict[date, float] = {}
    counts: dict[date, int] = {}
    firsts: dict[date, float] = {}
    lasts: dict[date, float] = {}
    for raw_ts, raw_val in points:
        ts = _parse_ts(raw_ts)
        val = _finite_float(raw_val)
        if ts is None or val is None:
            continue
        day = datetime.fromtimestamp(ts, tz).date()
        sums[day] = sums.get(day, 0.0) + val
        counts[day] = counts.get(day, 0) + 1
        firsts[day] = min(firsts.get(day, ts), ts)
        lasts[day] = max(lasts.get(day, ts), ts)
    return {
        day: {
            "mean": sums[day] / counts[day],
            "count": counts[day],
            "first_ts": firsts[day],
            "last_ts": lasts[day],
        }
        for day in counts
    }


def parse_influx_values(payload: Any) -> list[dict[str, Any]]:
    """Parse an InfluxQL JSON payload into rows with parsed 'time' epochs.

    Raises ValueError when InfluxDB reports a query error so callers can mark
    the data as incomplete instead of silently using partial data.
    """
    if not isinstance(payload, dict):
        return []
    results = payload.get("results") or []
    if not results:
        return []
    first = results[0]
    if first.get("error"):
        raise ValueError(str(first.get("error")))
    rows: list[dict[str, Any]] = []
    for series in first.get("series") or []:
        columns = series.get("columns") or []
        index = {name: i for i, name in enumerate(columns)}
        for values in series.get("values") or []:
            if not isinstance(values, (list, tuple)):
                continue
            row: dict[str, Any] = {}
            for name, i in index.items():
                value = values[i] if i < len(values) else None
                row[name] = _parse_ts(value) if name == "time" else value
            rows.append(row)
    return rows


def daily_buckets_from_rows(
    rows: Iterable[dict[str, Any]],
    *,
    value_key: str = "v",
    count_key: str = "n",
    mode: str = "max",
    tz_name: str = TZ_NAME,
) -> dict[date, dict[str, Any]]:
    """Aggregate Influx rows (hourly or daily buckets) into local-day buckets.

    mode="max": keeps the maximum value and sums sample counts.
    mode="mean": count-weighted mean value and summed counts.
    """
    tz = ZoneInfo(tz_name)
    acc: dict[date, dict[str, Any]] = {}
    for row in rows:
        ts = row.get("time")
        if ts is None:
            ts = _parse_ts(row.get("time"))
        if ts is None:
            continue
        val = _finite_float(row.get(value_key))
        count = int(_finite_float(row.get(count_key)) or 0)
        day = datetime.fromtimestamp(ts, tz).date()
        rec = acc.setdefault(
            day, {"max": None, "mean_sum": 0.0, "mean_weight": 0.0, "count": 0}
        )
        rec["count"] += max(count, 0)
        if val is None:
            continue
        if mode == "mean":
            weight = count if count > 0 else 1
            rec["mean_sum"] += val * weight
            rec["mean_weight"] += weight
        else:
            rec["max"] = val if rec["max"] is None else max(rec["max"], val)
    out: dict[date, dict[str, Any]] = {}
    for day, rec in acc.items():
        if mode == "mean":
            mean = (
                rec["mean_sum"] / rec["mean_weight"]
                if rec["mean_weight"] > 0
                else None
            )
            out[day] = {"mean": mean, "count": rec["count"]}
        else:
            out[day] = {"max": rec["max"], "count": rec["count"]}
    return out


def _stream_quality(
    stream: dict[str, Any] | None, day: date, min_samples: int, tz: ZoneInfo
) -> tuple[float | None, list[str]]:
    if not stream or stream.get("max") is None:
        return None, ["missing"]
    value = _finite_float(stream.get("max"))
    if value is None or value < 0:
        return None, ["invalid"]
    reasons: list[str] = []
    count = int(_finite_float(stream.get("count")) or 0)
    if count < min_samples:
        reasons.append("few_samples")
    first_ts = stream.get("first_ts")
    if first_ts is not None:
        first_local = datetime.fromtimestamp(float(first_ts), tz)
        if first_local.date() == day and first_local.hour > COMPLETE_START_HOUR:
            reasons.append("late_start")
    last_ts = stream.get("last_ts")
    if last_ts is not None:
        last_local = datetime.fromtimestamp(float(last_ts), tz)
        if last_local.date() == day and last_local.hour < COMPLETE_END_HOUR:
            reasons.append("early_end")
    return value, reasons


def build_daily_records(
    heating_daily: dict[date, dict[str, Any]] | None,
    ww_daily: dict[date, dict[str, Any]] | None,
    weather_daily: dict[date, dict[str, Any]] | None,
    now: datetime,
    tz_name: str = TZ_NAME,
    min_samples: int = MIN_DAILY_SAMPLES,
    min_temp_samples: int = MIN_TEMP_SAMPLES,
) -> dict[date, dict[str, Any]]:
    """Combine heating + hot-water daily maxima and outdoor temperature.

    A day is complete only when both gas streams exist, have enough samples,
    span the start and end of the local day and the day is not today/future.
    Comparable additionally requires outdoor temperature data.
    """
    tz = ZoneInfo(tz_name)
    heating_daily = heating_daily or {}
    ww_daily = ww_daily or {}
    weather_daily = weather_daily or {}
    today = now.astimezone(tz).date()

    days = sorted(set(heating_daily) | set(ww_daily) | set(weather_daily))
    records: dict[date, dict[str, Any]] = {}
    for day in days:
        reasons: list[str] = []
        heating_m3, heating_quality = _stream_quality(
            heating_daily.get(day), day, min_samples, tz
        )
        ww_m3, ww_quality = _stream_quality(ww_daily.get(day), day, min_samples, tz)
        if heating_m3 is None:
            reasons.append("heating_missing")
        else:
            reasons.extend(f"heating_{r}" for r in heating_quality)
        if ww_m3 is None:
            reasons.append("ww_missing")
        else:
            reasons.extend(f"ww_{r}" for r in ww_quality)
        if day == today:
            reasons.append("partial_today")
        elif day > today:
            reasons.append("future")
        values = [v for v in (heating_m3, ww_m3) if v is not None]
        total_m3 = round(sum(values), 3) if values else None
        complete = (
            heating_m3 is not None
            and ww_m3 is not None
            and not any(not r.startswith("partial_today") for r in reasons)
            and day < today
        )

        weather = weather_daily.get(day)
        mean_outdoor = None
        if weather and weather.get("mean") is not None:
            count = int(_finite_float(weather.get("count")) or 0)
            if count >= min_temp_samples:
                mean_outdoor = _finite_float(weather.get("mean"))
        degree_day = (
            round(max(0.0, DEGREE_DAY_BASE - mean_outdoor), 3)
            if mean_outdoor is not None
            else None
        )
        records[day] = {
            "date": day.isoformat(),
            "heating_m3": heating_m3,
            "ww_m3": ww_m3,
            "total_m3": total_m3,
            "complete": complete,
            "complete_reasons": sorted(set(reasons)),
            "mean_outdoor_c": mean_outdoor,
            "degree_day": degree_day,
            "weather_ok": mean_outdoor is not None,
            "comparable": bool(complete and degree_day is not None),
        }
    return records


def compute_baseline(
    records: dict[date, dict[str, Any]],
    baseline_start: date = GAS_BASELINE_START,
    baseline_end: date = GAS_BASELINE_END,
) -> dict[str, Any]:
    """Average gas consumption of the reference period, else document fallback."""
    days = [
        rec
        for day, rec in records.items()
        if baseline_start <= day < baseline_end
        and rec.get("complete")
        and rec.get("total_m3") is not None
    ]
    period = {
        "start": baseline_start.isoformat(),
        "end": baseline_end.isoformat(),
        "end_exclusive": True,
    }
    if days:
        total = sum(float(rec["total_m3"]) for rec in days)
        period["days"] = len(days)
        return {
            "source": BASELINE_SOURCE_INFLUX,
            "fallback": False,
            "avg_m3": round(total / len(days), 2),
            "total_m3": round(total, 2),
            "days": len(days),
            "period": period,
        }
    period["days"] = FALLBACK_BASELINE_DAYS
    return {
        "source": BASELINE_SOURCE_FALLBACK,
        "fallback": True,
        "avg_m3": FALLBACK_BASELINE_AVG_M3,
        "total_m3": FALLBACK_BASELINE_TOTAL_M3,
        "days": FALLBACK_BASELINE_DAYS,
        "period": period,
    }


def cost_breakdown(
    volume_m3: float | None,
    kwh_per_m3: float = DEFAULT_KWH_PER_M3,
    price_eur_per_kwh: float = DEFAULT_PRICE_EUR_PER_KWH,
) -> dict[str, Any]:
    """Separate m3, kWh and EUR; EUR stays None unless a price > 0 is configured."""
    factor = _finite_float(kwh_per_m3)
    if factor is None or factor <= 0:
        factor = DEFAULT_KWH_PER_M3
    price = _finite_float(price_eur_per_kwh)
    if price is None or price < 0:
        price = 0.0
    configured = price > 0
    volume = _finite_float(volume_m3)
    kwh = round(volume * factor, 2) if volume is not None else None
    cost_eur = round(kwh * price, 2) if configured and kwh is not None else None
    return {
        "m3": volume,
        "kwh": kwh,
        "cost_eur": cost_eur,
        "cost_configured": configured,
        "gas_price_eur_per_kwh": price,
        "gas_kwh_per_m3": factor,
        "kwh_factor": factor,
    }


def _iso_days(start: date, end_exclusive: date) -> list[date]:
    out: list[date] = []
    day = start
    while day < end_exclusive:
        out.append(day)
        day += timedelta(days=1)
    return out


def build_summary(
    *,
    heating_daily: dict[date, dict[str, Any]] | None = None,
    ww_daily: dict[date, dict[str, Any]] | None = None,
    weather_daily: dict[date, dict[str, Any]] | None = None,
    now: datetime | None = None,
    tz_name: str = TZ_NAME,
    kwh_per_m3: float = DEFAULT_KWH_PER_M3,
    price_eur_per_kwh: float = DEFAULT_PRICE_EUR_PER_KWH,
    baseline_start: date = GAS_BASELINE_START,
    baseline_end: date = GAS_BASELINE_END,
    gate_start: date = GATE_START,
    gate_required_days: int = GATE_REQUIRED_DAYS,
    issues: Iterable[str] = (),
) -> dict[str, Any]:
    """Assemble the gas tracker sensor payload (state + attributes)."""
    tz = ZoneInfo(tz_name)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_local = now.astimezone(tz)
    today = now_local.date()

    records = build_daily_records(
        heating_daily, ww_daily, weather_daily, now, tz_name=tz_name
    )

    today_record = records.get(today)
    yesterday_record = records.get(today - timedelta(days=1))
    today_m3 = today_record["total_m3"] if today_record else None
    yesterday_m3 = yesterday_record["total_m3"] if yesterday_record else None

    window_start = today - timedelta(days=7)
    recent = [
        rec
        for day, rec in sorted(records.items())
        if window_start <= day < today
        and rec.get("complete")
        and rec.get("total_m3") is not None
    ]
    last_7_days_m3 = round(sum(float(r["total_m3"]) for r in recent), 3) if recent else None
    avg_7d_m3 = round(last_7_days_m3 / len(recent), 3) if recent else None

    baseline = compute_baseline(records, baseline_start, baseline_end)

    baseline_dd = [
        float(rec["degree_day"])
        for day, rec in records.items()
        if baseline_start <= day < baseline_end and rec.get("degree_day") is not None
    ]
    baseline_degree_days_avg = (
        round(sum(baseline_dd) / len(baseline_dd), 2) if baseline_dd else None
    )

    normalized_days = [r for r in recent if (r.get("degree_day") or 0) > 0]
    if not normalized_days:
        normalized_days = [
            rec
            for _, rec in sorted(records.items())
            if rec.get("complete")
            and rec.get("total_m3") is not None
            and (rec.get("degree_day") or 0) > 0
        ]
    if normalized_days:
        dd_sum = sum(float(r["degree_day"]) for r in normalized_days)
        m3_sum = sum(float(r["total_m3"]) for r in normalized_days)
        weather_normalized = round(m3_sum / dd_sum, 3) if dd_sum > 0 else None
    else:
        weather_normalized = None

    post_v1_days = sorted(
        day
        for day, rec in records.items()
        if day > gate_start and day < today and rec.get("comparable")
    )
    data_days_post_v1 = len(post_v1_days)
    data_basis_ok = data_days_post_v1 >= gate_required_days

    missing: list[str] = []
    for day in _iso_days(gate_start + timedelta(days=1), today):
        rec = records.get(day)
        if rec is None or not rec.get("comparable"):
            missing.append(day.isoformat())

    cost = cost_breakdown(today_m3, kwh_per_m3, price_eur_per_kwh)
    degree_days_today = today_record["degree_day"] if today_record else None

    issue_list = [str(i) for i in issues if i]
    reasons: list[str] = list(issue_list)
    if baseline["source"] == BASELINE_SOURCE_FALLBACK:
        reasons.append("baseline_fallback_document")
    if baseline["source"] == BASELINE_SOURCE_INFLUX and baseline["days"] < 21:
        reasons.append("baseline_short")
    if not data_basis_ok:
        reasons.append("data_basis_incomplete")
    if missing:
        reasons.append("missing_days")
    if today_record is None or today_m3 is None:
        reasons.append("today_missing")
    elif not today_record.get("complete"):
        reasons.append("today_partial")
    if degree_days_today is None:
        reasons.append("weather_today_missing")
    if len(recent) < 7:
        reasons.append("window_7d_incomplete")

    if today_m3 is None:
        level = "high"
    elif not data_basis_ok or baseline["source"] == BASELINE_SOURCE_FALLBACK or missing:
        level = "medium"
    else:
        level = "low"

    gate_label = (gate_start + timedelta(days=1)).isoformat()
    if today_m3 is None:
        message = (
            "Keine aktuellen Gasdaten verfuegbar; Gas-Tracker ist read-only "
            "(nur Gas, kein Pumpenstrom)."
        )
    elif not data_basis_ok:
        message = (
            f"Datenbasis unvollstaendig: {data_days_post_v1} von {gate_required_days} "
            f"vollstaendigen, vergleichbaren Tagen seit {gate_label} "
            f"(volle Tage nach v1.0-Aktivierung {gate_start.isoformat()}); "
            "keine Aussage zu Einsparungen."
        )
    else:
        message = (
            f"Datenbasis vollstaendig: {data_days_post_v1} vergleichbare Tage seit "
            f"{gate_label}; nur Ist-Werte, keine Sparbehauptung."
        )
    if baseline["source"] == BASELINE_SOURCE_FALLBACK:
        message += " Baseline: Dokument-Fallback (keine Influx-Baseline)."

    return {
        "today_m3": today_m3,
        "yesterday_m3": yesterday_m3,
        "last_7_days_m3": last_7_days_m3,
        "last_7_days_count": len(recent),
        "avg_7d_m3": avg_7d_m3,
        "baseline_avg_m3": baseline["avg_m3"],
        "baseline_source": baseline["source"],
        "baseline_fallback": baseline["fallback"],
        "baseline_period": baseline["period"],
        "baseline_days": baseline["days"],
        "degree_days_today": degree_days_today,
        "baseline_degree_days_avg": baseline_degree_days_avg,
        "weather_normalized_m3_per_degree_day": weather_normalized,
        "data_days_post_v1": data_days_post_v1,
        "data_days_required": gate_required_days,
        "data_basis_ok": data_basis_ok,
        "missing_days": missing,
        "uncertainty": {
            "level": level,
            "reasons": sorted(set(reasons)),
            "today_partial": bool(today_record and not today_record.get("complete")),
            "missing_days_count": len(missing),
            "baseline_days": baseline["days"],
            "baseline_source": baseline["source"],
        },
        "today_kwh": cost["kwh"],
        "cost_eur": cost["cost_eur"],
        "cost_configured": cost["cost_configured"],
        "gas_price_eur_per_kwh": cost["gas_price_eur_per_kwh"],
        "gas_kwh_per_m3": cost["gas_kwh_per_m3"],
        "kwh_factor": cost["kwh_factor"],
        "last_update": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "message": message,
    }
