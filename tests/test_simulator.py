"""Offline tests for the read-only what-if savings simulator. Run: python3 tests/test_simulator.py"""
import math
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from simulator import (  # noqa: E402
    FALLBACK_INTERCEPT,
    FALLBACK_SLOPE,
    FALLBACK_SLOPE_HDD18,
    SCENARIO_DEFS,
    SOURCE_FALLBACK,
    SOURCE_MODEL,
    SOURCE_UNAVAILABLE,
    build_simulator,
    linear_regression,
    unavailable_simulator,
)

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)


def _records(points, *, complete=True, start=date(2026, 11, 20)):
    """points: list of (outdoor_c, gas_m3) or None for a gap day."""
    records = {}
    for i, point in enumerate(points):
        day = start + timedelta(days=i)
        if point is None:
            records[day] = {
                "date": day.isoformat(),
                "total_m3": None,
                "mean_outdoor_c": None,
                "complete": False,
                "complete_reasons": ["heating_missing", "weather_missing"],
            }
            continue
        outdoor, gas = point
        records[day] = {
            "date": day.isoformat(),
            "total_m3": gas,
            "mean_outdoor_c": outdoor,
            "complete": complete,
            "complete_reasons": [] if complete else ["few_samples"],
        }
    return records


def _linear_points(n=15, slope=-0.6, intercept=10.0, noise=0.0):
    pts = []
    for i in range(n):
        x = -3.0 + i * 0.8
        y = intercept + slope * x
        if noise:
            y += noise * math.sin(i * 1.7)
        pts.append((x, y))
    return pts


def test_linear_regression_basic():
    reg = linear_regression([1, 2, 3, 4], [8, 6, 4, 2])
    assert abs(reg["slope"] + 2.0) < 1e-9
    assert abs(reg["intercept"] - 10.0) < 1e-9
    assert abs(reg["r2"] - 1.0) < 1e-9
    assert abs(reg["mae"]) < 1e-9
    assert reg["n"] == 4
    print("linear regression ok")


def test_model_from_enough_days():
    sim = build_simulator(_records(_linear_points(n=12)), now=NOW)
    assert sim["source"] == SOURCE_MODEL
    assert sim["available"] is True
    assert sim["data_days"] == 12
    assert sim["model"]["available"] is True
    assert abs(sim["model"]["slope"] + 0.6) < 0.01
    assert abs(sim["model"]["intercept"] - 10.0) < 0.01
    assert sim["backtest"]["available"] is True
    print("model from 12 days ok")


def test_too_few_days_uses_fallback():
    sim = build_simulator(_records(_linear_points(n=9)), now=NOW)
    assert sim["source"] == SOURCE_FALLBACK
    assert sim["available"] is True
    assert sim["model"]["available"] is False
    assert sim["model"]["reason"] == "too_few_days"
    assert sim["data_days"] == 9
    assert sim["model"]["intercept"] == FALLBACK_INTERCEPT
    assert sim["model"]["slope"] == FALLBACK_SLOPE
    print("too few days fallback ok")


def test_fallback_document_values_and_band():
    sim = build_simulator(_records(_linear_points(n=5)), now=NOW)
    assert sim["source"] == SOURCE_FALLBACK
    by_key = {s["key"]: s for s in sim["scenarios"]}
    s = by_key["komfort_10"]
    assert s["basis"] == SOURCE_FALLBACK
    assert abs(s["delta_m3_per_day"] - abs(FALLBACK_SLOPE)) < 1e-9
    assert abs(s["delta_m3_per_day_low"] - abs(FALLBACK_SLOPE)) < 1e-9
    assert abs(s["delta_m3_per_day_high"] - FALLBACK_SLOPE_HDD18) < 1e-9
    assert sim["backtest"]["available"] is False
    assert sim["backtest"]["documented_r2"] == 0.8
    print("fallback document ok")


def test_scenarios_structure_and_band():
    sim = build_simulator(
        _records(_linear_points(n=20, noise=0.5)),
        now=NOW,
    )
    assert sim["source"] == SOURCE_MODEL
    keys = [s["key"] for s in sim["scenarios"]]
    assert keys == [spec["key"] for spec in SCENARIO_DEFS]
    for s in sim["scenarios"]:
        assert s["delta_m3_per_day_low"] <= s["delta_m3_per_day"] <= s["delta_m3_per_day_high"]
        assert s["basis"] == SOURCE_MODEL
        assert s["confidence"] in ("low", "medium", "medium-high")
        assert s["data_days"] == 20
        assert s["disclaimer"]
        assert s["delta_kwh_per_day"] > 0
    half = {s["key"]: s for s in sim["scenarios"]}["komfort_05"]
    full = {s["key"]: s for s in sim["scenarios"]}["komfort_10"]
    assert abs(full["delta_m3_per_day"] - 2 * half["delta_m3_per_day"]) < 0.002
    print("scenario band ok")


def test_price_zero_vs_configured():
    recs = _records(_linear_points(n=15))
    off = build_simulator(recs, now=NOW, price_eur_per_kwh=0.0)
    assert off["cost_configured"] is False
    assert all(s["delta_eur_per_day"] is None for s in off["scenarios"])
    on = build_simulator(recs, now=NOW, price_eur_per_kwh=0.10, kwh_per_m3=10.0)
    assert on["cost_configured"] is True
    for s in on["scenarios"]:
        expected = round(s["delta_kwh_per_day"] * 0.10, 2)
        assert abs(s["delta_eur_per_day"] - expected) <= 0.01
    print("price handling ok")


def test_backtest_metrics_present():
    sim = build_simulator(_records(_linear_points(n=15, noise=0.3)), now=NOW)
    bt = sim["backtest"]
    assert bt["available"] is True
    assert bt["days"] == 15
    assert bt["mae_m3_per_day"] > 0
    assert "r2" in bt and bt["r2"] is not None
    assert bt["scope"] == "in_sample_training_history"
    print("backtest ok")


def test_no_negative_savings():
    # Slightly noisy data with weak slope: low band must be clamped to >= 0.
    pts = _linear_points(n=12, slope=-0.05, noise=0.8)
    sim = build_simulator(_records(pts), now=NOW)
    for s in sim["scenarios"]:
        assert s["delta_m3_per_day"] >= 0
        assert s["delta_m3_per_day_low"] >= 0
        assert s["delta_m3_per_day_high"] >= s["delta_m3_per_day"]
    # Positive slope is non-physical -> visible document fallback, still >= 0.
    pos = build_simulator(_records(_linear_points(n=12, slope=0.4)), now=NOW)
    assert pos["source"] == SOURCE_FALLBACK
    for s in pos["scenarios"]:
        assert s["delta_m3_per_day"] > 0
        assert s["delta_m3_per_day_low"] >= 0
    print("non-negative savings ok")


def test_data_gaps_excluded():
    pts = _linear_points(n=15)
    pts[2] = None
    pts[5] = None
    sim = build_simulator(_records(pts), now=NOW)
    assert sim["data_days"] == 13
    assert len(sim["model"]["excluded_days"]) == 2
    dates = {e["date"] for e in sim["model"]["excluded_days"]}
    assert len(dates) == 2
    print("data gaps ok")


def test_incomplete_days_not_counted():
    sim = build_simulator(_records(_linear_points(n=12), complete=False), now=NOW)
    assert sim["data_days"] == 0
    assert sim["source"] == SOURCE_UNAVAILABLE
    assert sim["scenarios"] == []
    print("incomplete days ok")


def test_unavailable_without_records():
    sim = build_simulator({}, now=NOW)
    assert sim["source"] == SOURCE_UNAVAILABLE
    assert sim["available"] is False
    assert sim["scenarios"] == []
    assert sim["model"]["available"] is False
    helper = unavailable_simulator("simulator_error")
    assert helper["source"] == SOURCE_UNAVAILABLE
    assert "simulator_error" in helper["message"]
    print("unavailable ok")


def test_non_quantifiable_marked():
    sim = build_simulator(_records(_linear_points(n=12)), now=NOW)
    joined = " ".join(sim["non_quantifiable"]).lower()
    assert "vorheizen" in joined
    assert "ventil" in joined
    assert "pumpe" in joined
    assert "nicht quantifizierbar" in joined
    assert any("read-only" in d.lower() for d in sim["disclaimers"])
    print("non quantifiable ok")


if __name__ == "__main__":
    test_linear_regression_basic()
    test_model_from_enough_days()
    test_too_few_days_uses_fallback()
    test_fallback_document_values_and_band()
    test_scenarios_structure_and_band()
    test_price_zero_vs_configured()
    test_backtest_metrics_present()
    test_no_negative_savings()
    test_data_gaps_excluded()
    test_incomplete_days_not_counted()
    test_unavailable_without_records()
    test_non_quantifiable_marked()
    print("all simulator tests ok")
