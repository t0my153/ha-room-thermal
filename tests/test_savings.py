"""Offline tests for the pure gas tracker formulas. Run: python3 tests/test_savings.py"""
import os
import sys
from datetime import date, datetime, time, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from savings import (  # noqa: E402
    BASELINE_SOURCE_FALLBACK,
    BASELINE_SOURCE_INFLUX,
    FALLBACK_BASELINE_AVG_M3,
    build_daily_records,
    build_summary,
    compute_baseline,
    cost_breakdown,
    daily_buckets_from_rows,
    daily_max_from_points,
    daily_mean_from_points,
    parse_influx_values,
)

TZ = "Europe/Berlin"


def _ts(day: date, hour: int, minute: int = 0) -> float:
    # Local Europe/Berlin timestamps in winter (UTC+1) for deterministic tests.
    local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)
    return (local - timedelta(hours=1)).timestamp()


def _stream(max_value, count=24, first_hour=0, last_hour=23, day=date(2026, 12, 1)):
    return {
        "max": max_value,
        "count": count,
        "first_ts": _ts(day, first_hour),
        "last_ts": _ts(day, last_hour),
    }


def _weather(mean, count=24):
    return {"mean": mean, "count": count}


def _daily(max_value, count=24, day=date(2026, 12, 1)):
    return _stream(max_value, count=count, first_hour=0, last_hour=23, day=day)


def test_daily_max_uses_local_day():
    points = [
        (datetime(2026, 12, 1, 22, 30, tzinfo=timezone.utc).timestamp(), 3.0),  # 23:30 CET
        (datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc).timestamp(), 3.5),  # 00:30 CET next day
        (datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc).timestamp(), 4.0),   # 11:00 CET
    ]
    days = daily_max_from_points(points)
    assert days[date(2026, 12, 1)]["max"] == 3.0
    assert days[date(2026, 12, 2)]["max"] == 4.0
    assert days[date(2026, 12, 2)]["count"] == 2
    print("local day maxima ok")


def test_heating_plus_ww_summed():
    day = date(2026, 12, 5)
    heating = {day: _stream(4.0, day=day)}
    ww = {day: _stream(1.5, day=day)}
    weather = {day: _weather(2.0)}
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    records = build_daily_records(heating, ww, weather, now)
    rec = records[day]
    assert rec["complete"] is True
    assert rec["total_m3"] == 5.5
    assert rec["degree_day"] == 13.0
    assert rec["comparable"] is True
    print("heating+ww ok")


def test_incomplete_day_flagged_and_not_comparable():
    day = date(2026, 12, 5)
    heating = {day: _stream(4.0, first_hour=5, last_hour=23, day=day)}
    ww = {day: _stream(1.0, count=2, day=day)}
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    records = build_daily_records(heating, ww, {}, now)
    rec = records[day]
    assert rec["complete"] is False
    assert "heating_late_start" in rec["complete_reasons"]
    assert "ww_few_samples" in rec["complete_reasons"]
    assert rec["comparable"] is False
    print("incomplete day ok")


def test_missing_sensor_day_marked_missing():
    day = date(2026, 12, 5)
    heating = {day: _stream(4.0, day=day)}
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    records = build_daily_records(heating, {}, {}, now)
    rec = records[day]
    assert rec["complete"] is False
    assert "ww_missing" in rec["complete_reasons"]
    assert rec["total_m3"] == 4.0  # partial value stays visible
    print("missing ww ok")


def test_today_partial():
    day = date(2026, 12, 5)
    heating = {day: _stream(2.0, count=8, day=day)}
    ww = {day: _stream(0.5, count=8, day=day)}
    now = datetime(2026, 12, 5, 11, 0, tzinfo=timezone.utc)
    summary = build_summary(heating_daily=heating, ww_daily=ww, weather_daily={day: _weather(1.0)}, now=now)
    assert summary["today_m3"] == 2.5
    assert summary["uncertainty"]["today_partial"] is True
    assert "today_partial" in summary["uncertainty"]["reasons"]
    print("today partial ok")


def test_degree_days_and_normalized_metric():
    day1, day2 = date(2026, 12, 4), date(2026, 12, 5)
    heating = {d: _daily(10.0, day=d) for d in (day1, day2)}
    ww = {d: _daily(0.0, day=d) for d in (day1, day2)}
    weather = {day1: _weather(5.0), day2: _weather(1.0)}  # HDD 10 and 14
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    summary = build_summary(heating_daily=heating, ww_daily=ww, weather_daily=weather, now=now)
    assert summary["last_7_days_m3"] == 20.0
    assert summary["avg_7d_m3"] == 10.0
    # 20 m3 / 24 HDD = 0.833
    assert summary["weather_normalized_m3_per_degree_day"] == round(20.0 / 24.0, 3)
    assert summary["degree_days_today"] is None
    records = build_daily_records(heating, ww, weather, now)
    assert records[day2]["degree_day"] == 14.0
    print("degree days ok")


def test_baseline_fallback_marked():
    day = date(2026, 12, 20)
    records = build_daily_records(
        {day: _daily(8.0, day=day)},
        {day: _daily(1.0, day=day)},
        {},
        datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
    )
    baseline = compute_baseline(records)
    assert baseline["source"] == BASELINE_SOURCE_FALLBACK
    assert baseline["fallback"] is True
    assert baseline["avg_m3"] == FALLBACK_BASELINE_AVG_M3 == 9.77
    assert baseline["days"] == 25
    summary = build_summary(
        heating_daily={day: _daily(8.0, day=day)},
        ww_daily={day: _daily(1.0, day=day)},
        weather_daily={},
        now=datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
    )
    assert summary["baseline_source"] == "fallback_document"
    assert summary["baseline_fallback"] is True
    assert "baseline_fallback_document" in summary["uncertainty"]["reasons"]
    print("baseline fallback ok")


def test_baseline_from_influx_complete_days():
    days = [date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25)]
    heating = {d: _daily(v, day=d) for d, v in zip(days, (8.0, 9.0, 10.0))}
    ww = {d: _daily(2.0, day=d) for d in days}
    records = build_daily_records(
        heating, ww, {}, datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    )
    baseline = compute_baseline(records)
    assert baseline["source"] == BASELINE_SOURCE_INFLUX
    assert baseline["days"] == 3
    assert baseline["avg_m3"] == 11.0  # (10 + 11 + 12) / 3
    assert baseline["period"]["end"] == "2026-12-18"
    print("baseline influx ok")


def test_gate_requires_28_comparable_days():
    start = date(2026, 12, 30)
    heating, ww, weather = {}, {}, {}
    for i in range(27):
        day = start + timedelta(days=i)
        heating[day] = _daily(5.0, day=day)
        ww[day] = _daily(1.0, day=day)
        weather[day] = _weather(2.0)
    today = date(2027, 1, 27)
    heating[today] = _daily(5.0, day=today)
    ww[today] = _daily(1.0, day=today)
    now = datetime(2027, 1, 27, 12, 0, tzinfo=timezone.utc)
    summary = build_summary(heating_daily=heating, ww_daily=ww, weather_daily=weather, now=now)
    assert summary["data_days_post_v1"] == 27
    assert summary["data_days_required"] == 28
    assert summary["data_basis_ok"] is False
    assert "unvollstaendig" in summary["message"]

    day28 = start + timedelta(days=27)  # 2027-01-26
    heating[day28] = _daily(5.0, day=day28)
    ww[day28] = _daily(1.0, day=day28)
    weather[day28] = _weather(2.0)
    summary2 = build_summary(heating_daily=heating, ww_daily=ww, weather_daily=weather, now=now)
    assert summary2["data_days_post_v1"] == 28
    assert summary2["data_basis_ok"] is True
    assert summary2["missing_days"] == []
    print("28-day gate ok")


def test_missing_days_listed_since_gate():
    start = date(2026, 12, 30)
    heating, ww, weather = {}, {}, {}
    for i in range(6):
        day = start + timedelta(days=i)
        if day == date(2027, 1, 2):
            continue
        heating[day] = _daily(5.0, day=day)
        ww[day] = _daily(1.0, day=day)
        weather[day] = _weather(2.0)
    now = datetime(2027, 1, 5, 12, 0, tzinfo=timezone.utc)
    summary = build_summary(heating_daily=heating, ww_daily=ww, weather_daily=weather, now=now)
    assert summary["missing_days"] == ["2027-01-02"]
    assert summary["data_days_post_v1"] == 5
    assert "missing_days" in summary["uncertainty"]["reasons"]
    assert summary["uncertainty"]["missing_days_count"] == 1
    print("missing days ok")


def test_cost_price_zero_vs_configured():
    zero = cost_breakdown(8.0, 10.0, 0.0)
    assert zero["m3"] == 8.0
    assert zero["kwh"] == 80.0
    assert zero["cost_eur"] is None
    assert zero["cost_configured"] is False
    assert zero["kwh_factor"] == 10.0

    priced = cost_breakdown(8.0, 10.0, 0.12)
    assert priced["cost_configured"] is True
    assert priced["gas_price_eur_per_kwh"] == 0.12
    assert priced["cost_eur"] == round(80.0 * 0.12, 2) == 9.6

    day = date(2026, 12, 10)
    summary = build_summary(
        heating_daily={day: _daily(8.0, day=day)},
        ww_daily={day: _daily(1.0, day=day)},
        weather_daily={day: _weather(3.0)},
        now=datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc),
        kwh_per_m3=10.0,
        price_eur_per_kwh=0.0,
    )
    assert summary["today_m3"] == 9.0
    assert summary["today_kwh"] == 90.0
    assert summary["cost_eur"] is None
    assert summary["cost_configured"] is False
    print("costs ok")


def test_influx_parsing_and_daily_buckets():
    payload = {
        "results": [
            {
                "series": [
                    {
                        "name": "m³",
                        "columns": ["time", "v", "n"],
                        "values": [
                            ["2026-12-01T00:00:00+01:00", 4.2, 120],
                            ["2026-12-02T00:00:00+01:00", None, 0],
                            ["2026-12-03T00:00:00+01:00", 5.5, 80],
                        ],
                    }
                ]
            }
        ]
    }
    rows = parse_influx_values(payload)
    assert len(rows) == 3
    buckets = daily_buckets_from_rows(rows, mode="max")
    assert buckets[date(2026, 12, 1)] == {"max": 4.2, "count": 120}
    assert buckets[date(2026, 12, 2)] == {"max": None, "count": 0}
    assert buckets[date(2026, 12, 3)]["max"] == 5.5

    # count-weighted mean across two local-day rows (hourly buckets)
    temp_payload = {
        "results": [
            {
                "series": [
                    {
                        "columns": ["time", "v", "n"],
                        "values": [
                            ["2026-12-01T01:00:00+01:00", 2.0, 10],
                            ["2026-12-01T02:00:00+01:00", 4.0, 30],
                        ],
                    }
                ]
            }
        ]
    }
    temp_rows = parse_influx_values(temp_payload)
    means = daily_buckets_from_rows(temp_rows, mode="mean")
    assert means[date(2026, 12, 1)]["count"] == 40
    assert abs(means[date(2026, 12, 1)]["mean"] - 3.5) < 1e-9

    try:
        parse_influx_values({"results": [{"error": "boom"}]})
    except ValueError:
        pass
    else:
        raise AssertionError("influx error not surfaced")
    print("influx parsing ok")


def test_daily_mean_from_points():
    day = date(2026, 12, 1)
    points = [
        (_ts(day, 1), 2.0),
        (_ts(day, 12), 4.0),
        (_ts(day, 23), 6.0),
    ]
    daily = daily_mean_from_points(points)
    assert abs(daily[day]["mean"] - 4.0) < 1e-9
    assert daily[day]["count"] == 3
    print("temperature mean ok")


def test_summary_contains_required_attributes():
    day = date(2026, 12, 10)
    summary = build_summary(
        heating_daily={day: _daily(8.0, day=day)},
        ww_daily={day: _daily(1.0, day=day)},
        weather_daily={day: _weather(3.0)},
        now=datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc),
    )
    for key in (
        "today_m3",
        "yesterday_m3",
        "last_7_days_m3",
        "avg_7d_m3",
        "baseline_avg_m3",
        "baseline_source",
        "baseline_period",
        "degree_days_today",
        "baseline_degree_days_avg",
        "weather_normalized_m3_per_degree_day",
        "data_days_post_v1",
        "data_days_required",
        "data_basis_ok",
        "missing_days",
        "uncertainty",
        "cost_eur",
        "cost_configured",
        "gas_price_eur_per_kwh",
        "gas_kwh_per_m3",
        "kwh_factor",
        "last_update",
        "message",
    ):
        assert key in summary, key
    assert summary["data_days_required"] == 28
    assert summary["gas_kwh_per_m3"] == summary["kwh_factor"] == 10.0
    print("summary attributes ok")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("all savings tests passed")
