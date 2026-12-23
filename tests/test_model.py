"""Offline tests for the pure-Python thermal model. Run: python3 tests/test_model.py"""
import math
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from model import RoomModel, outdoor_bin  # noqa: E402


def _heating_run():
    m = RoomModel(safety_margin_min=10.0)
    t0 = 1_800_000_000.0
    target = 20.0
    rate = 3.0  # K/h
    mid = None
    for step in range(0, 31):  # 0..150 min
        t = step * 300.0
        temp = min(target, 17.0 + rate * t / 3600.0)
        a = m.update(t0 + t, temp, target, 17.0, True, 100.0, 2.0)
        if step == 6:  # 30 min: 17.5 C -> should still be heating
            mid = a
    return m, mid


def test_heating():
    m, mid = _heating_run()
    assert m.stats.heat_rate is not None
    assert abs(m.stats.heat_rate - 3.0) < 0.05, m.stats.heat_rate
    assert mid is not None
    assert mid["phase"] == "heating"
    assert mid["heat_rate"] is not None and abs(mid["heat_rate"] - 3.0) < 0.1
    # at 30 min temp=18.5 -> 1.5 K to go at 3 K/h = 30 min + 10 margin
    assert mid["remaining_to_target_min"] is not None
    assert abs(mid["remaining_to_target_min"] - 30.0) < 2.0, mid
    assert abs(mid["lead_time_min"] - 40.0) < 2.0, mid
    assert m.last_warmup_min is not None
    assert 45.0 <= m.last_warmup_min <= 65.0, m.last_warmup_min
    assert m.warmup_min_ema is not None
    print("heating ok:", m.stats.heat_rate, m.last_warmup_min)


def test_cooling():
    m = RoomModel(safety_margin_min=10.0)
    t0 = 1_800_000_000.0
    outdoor = 2.0
    tau = 50.0
    sample_a = None
    for step in range(0, 145):  # 12 h, 5-min steps
        t = step * 300.0
        temp = outdoor + (21.0 - outdoor) * math.exp(-(t / 3600.0) / tau)
        a = m.update(t0 + t, temp, 20.0, 18.0, False, 0.0, outdoor)
        if step == 90:  # 7.5 h: ~18.4 C, still above eco 18
            sample_a = a
    assert m.stats.cool_n > 0
    assert m.stats.tau_n > 0
    assert abs(m.stats.tau_h - tau) / tau < 0.15, m.stats.tau_h
    assert a["phase"] == "cooling"
    assert sample_a is not None and sample_a["cool_time_to_eco_min"] is not None
    assert 0 < sample_a["cool_time_to_eco_min"] < 1440
    assert m.last_cooldown_min is not None
    assert 100 <= m.last_cooldown_min <= 220, m.last_cooldown_min
    print("cooling ok:", m.stats.cool_rate, m.stats.tau_h, m.last_cooldown_min, sample_a["cool_time_to_eco_min"])


def test_persistence():
    m, _ = _heating_run()
    data = m.to_dict()
    m2 = RoomModel.from_dict(data)
    assert m2.stats.heat_n == m.stats.heat_n
    assert abs((m2.stats.heat_rate or 0) - (m.stats.heat_rate or 0)) < 1e-6
    assert len(m2.samples) == len(m.samples)
    m2.reset_learning()
    assert m2.stats.heat_n == 0 and m2.last_warmup_min is None
    print("persistence ok")


def test_jump_rejected():
    m = RoomModel()
    t0 = 1_800_000_000.0
    # heating phase at 1.5 K/h for 30 min
    for step in range(0, 8):
        m.update(t0 + step * 300.0, 18.0 + 1.5 * step * 300.0 / 3600.0, 21.0, 17.0, True, 50.0, 2.0)
    before = m.stats.heat_rate
    # window opened: jump +3 K in 5 min
    m.update(t0 + 8 * 300.0, m.samples[-1][1] + 3.0, 21.0, 17.0, True, 50.0, 2.0)
    # the jump sample resets the window to previous + jump, so the next
    # small normal increments must not turn into a 36 K/h heat rate
    for step in range(9, 16):
        m.update(t0 + step * 300.0, m.samples[-1][1] + 0.125, 21.0, 17.0, True, 50.0, 2.0)
    assert (m.stats.heat_rate or 0) < 5.0, m.stats.heat_rate
    print("jump ok:", before, m.stats.heat_rate)


def test_bias():
    m = RoomModel()
    t0 = 1_800_000_000.0
    # hourly reference is 1.0 K higher than TRV; EWMA should converge
    for i in range(1, 8):
        m.update_bias(t0 + i * 3600, 20.0, 19.0)
    assert 0.7 <= m.bias_offset <= 1.0, m.bias_offset
    assert m.bias_n == 7
    # same timestamp must not be counted twice
    assert not m.update_bias(t0 + 7 * 3600, 20.0, 19.0)
    assert m.bias_n == 7
    data = m.to_dict()
    m2 = RoomModel.from_dict(data)
    assert abs(m2.bias_offset - m.bias_offset) < 1e-9 and m2.bias_n == 7
    print("bias ok:", m.bias_offset)


def test_replay_after_live_timestamp():
    """Backfill replay must still learn after a live timestamp set the rate limiter."""
    # Heating: live samples at a newer timestamp, then rewind into history.
    m = RoomModel(safety_margin_min=10.0)
    t0 = 1_800_000_000.0
    t_live = t0 + 400_000.0
    target = 20.0
    rate = 3.0
    for step in range(0, 31):
        t = t_live + step * 300.0
        temp = min(target, 17.0 + rate * (step * 300.0) / 3600.0)
        m.update(t, temp, target, 17.0, True, 100.0, 2.0)
    assert m.stats.heat_n > 0
    live_last_heat = m.last_heat_update
    assert live_last_heat >= t_live

    m.break_continuity()
    assert m.last_heat_update == 0.0 and m.last_cool_update == 0.0
    heat_before = m.stats.heat_n
    for step in range(0, 31):
        t = t0 + step * 300.0
        temp = min(target, 17.0 + rate * (step * 300.0) / 3600.0)
        m.update(t, temp, target, 17.0, True, 100.0, 2.0)
    assert m.stats.heat_n > heat_before, (heat_before, m.stats.heat_n)
    assert m.last_heat_update < live_last_heat

    # Repeated backfill after another live sample must learn again.
    for step in range(0, 31):
        t = t_live + step * 300.0
        temp = min(target, 17.0 + rate * (step * 300.0) / 3600.0)
        m.update(t, temp, target, 17.0, True, 100.0, 2.0)
    m.break_continuity()
    heat_before = m.stats.heat_n
    for step in range(0, 31):
        t = t0 + step * 300.0
        temp = min(target, 17.0 + rate * (step * 300.0) / 3600.0)
        m.update(t, temp, target, 17.0, True, 100.0, 2.0)
    assert m.stats.heat_n > heat_before, (heat_before, m.stats.heat_n)

    # Cooling: same regression for the cool-down rate limiter.
    mc = RoomModel(safety_margin_min=10.0)
    outdoor = 2.0
    tau = 50.0
    for step in range(0, 145):
        t = t_live + step * 300.0
        temp = outdoor + (21.0 - outdoor) * math.exp(-(step * 300.0 / 3600.0) / tau)
        mc.update(t, temp, 20.0, 18.0, False, 0.0, outdoor)
    assert mc.stats.cool_n > 0
    live_last_cool = mc.last_cool_update
    assert live_last_cool >= t_live

    mc.break_continuity()
    cool_before = mc.stats.cool_n
    for step in range(0, 145):
        t = t0 + step * 300.0
        temp = outdoor + (21.0 - outdoor) * math.exp(-(step * 300.0 / 3600.0) / tau)
        mc.update(t, temp, 20.0, 18.0, False, 0.0, outdoor)
    assert mc.stats.cool_n > cool_before, (cool_before, mc.stats.cool_n)
    assert mc.last_cool_update < live_last_cool
    print("replay after live timestamp ok:", m.stats.heat_n, mc.stats.cool_n)


def test_unknown():
    m = RoomModel()
    a = m.update(1_800_000_000.0, None, 21.0, 18.0, False, None, None)
    assert a["phase"] == "unknown"
    assert a["lead_time_min"] is None
    assert outdoor_bin(-3) == "cold" and outdoor_bin(12) == "warm"
    print("unknown ok")


def test_passive_warming_not_learned():
    """Warming with heating=False must not create heat samples or a warm-up."""
    m = RoomModel(safety_margin_min=10.0)
    t0 = 1_800_000_000.0
    target = 20.0
    rate = 3.0  # K/h passive warming
    for step in range(0, 25):  # 2 h
        t = step * 300.0
        temp = 17.0 + rate * t / 3600.0
        a = m.update(t0 + t, temp, target, 17.0, False, 0.0, 15.0)
        assert a["phase"] != "heat"
    assert m.stats.heat_n == 0, m.stats.heat_n
    assert m.stats.heat_rate is None, m.stats.heat_rate
    assert all(b.heat_n == 0 for b in m.bins.values())
    assert m.warmup_active is None
    assert m.last_warmup_min is None
    print("passive warming ok:", m.stats.heat_n, m.warmup_active)


def test_active_heating_learned_and_warmup():
    m = RoomModel(safety_margin_min=10.0)
    t0 = 1_800_000_000.0
    target = 20.0
    rate = 2.0
    for step in range(0, 31):  # 0..150 min
        t = step * 300.0
        temp = min(target, 17.0 + rate * t / 3600.0)
        a = m.update(t0 + t, temp, target, 17.0, True, 80.0, 2.0)
    assert m.stats.heat_n > 0
    assert m.stats.heat_rate is not None and abs(m.stats.heat_rate - rate) < 0.05
    assert m.warmup_active is None
    assert m.last_warmup_min is not None
    assert 80.0 <= m.last_warmup_min <= 120.0, m.last_warmup_min
    print("active heating ok:", m.stats.heat_n, m.stats.heat_rate, m.last_warmup_min)


def test_max_lead_cap():
    m = RoomModel(safety_margin_min=10.0, max_lead_min=120.0)
    t0 = 1_800_000_000.0
    target = 20.0
    rate = 1.0  # slow heat-up so uncapped lead would be far above 120 min
    last = None
    for step in range(0, 13):  # 0..60 min, start at 10 C
        t = step * 300.0
        temp = 10.0 + rate * t / 3600.0
        last = m.update(t0 + t, temp, target, 15.0, True, 100.0, 2.0)
    assert m.stats.heat_rate is not None and abs(m.stats.heat_rate - rate) < 0.05
    assert last is not None
    assert last["remaining_to_target_min"] == 120.0, last
    assert last["lead_time_min"] == 130.0, last

    m_default = RoomModel(safety_margin_min=10.0)
    assert m_default.max_lead_min == 720.0
    legacy = m_default.to_dict()
    del legacy["max_lead_min"]
    assert RoomModel.from_dict(legacy).max_lead_min == 720.0
    restored = RoomModel.from_dict(m.to_dict())
    assert restored.max_lead_min == 120.0
    print("max lead cap ok:", last["remaining_to_target_min"], last["lead_time_min"])


def _run_day(m, day_index, cycle_key, outdoor, samples=288):
    """Feed one local-day cycle of 5-min samples with a steady heating ramp."""
    day_start = 1_800_000_000.0 + day_index * 86400.0
    analysis = None
    for step in range(samples):
        now = day_start + step * 300.0
        temp = 17.0 + 0.02 * step
        analysis = m.update(
            now, temp, 50.0, 40.0, True, 100.0, outdoor, cycle_key=cycle_key
        )
    return analysis


def test_confidence_three_cycles_two_bins():
    m = RoomModel(safety_margin_min=10.0)
    _run_day(m, 0, "2026-12-20", 2.0)
    _run_day(m, 1, "2026-12-21", 2.0)
    a = _run_day(m, 2, "2026-12-22", 12.0)
    assert m.stats.heat_n + m.stats.cool_n + m.stats.tau_n >= 24
    assert a["cycles_qualified"] == 3, a
    assert a["cycles_total"] == 3, a
    assert a["cycle_outdoor_bins"] == ["mild", "warm"], a
    assert abs(a["cycles_avg_coverage"] - 1.0) < 1e-9, a
    assert a["confidence"] == 1.0, a
    print("confidence 3 cycles 2 bins ok:", a["confidence"], a["cycles_avg_coverage"])


def test_confidence_three_cycles_one_bin():
    m = RoomModel(safety_margin_min=10.0)
    for i, key in enumerate(("2026-12-20", "2026-12-21", "2026-12-22")):
        a = _run_day(m, i, key, 2.0)
    assert a["cycles_qualified"] == 3, a
    assert a["cycle_outdoor_bins"] == ["mild"], a
    assert 0 < a["confidence"] < 1.0, a
    assert a["confidence"] == 0.5, a
    print("confidence 3 cycles 1 bin ok:", a["confidence"])


def test_confidence_two_cycles_two_bins():
    m = RoomModel(safety_margin_min=10.0)
    _run_day(m, 0, "2026-12-20", 2.0)
    a = _run_day(m, 1, "2026-12-21", 12.0)
    assert a["cycles_qualified"] == 2, a
    assert a["cycle_outdoor_bins"] == ["mild", "warm"], a
    assert 0 < a["confidence"] < 1.0, a
    assert a["confidence"] == round(2 / 3, 2), a
    print("confidence 2 cycles 2 bins ok:", a["confidence"])


def test_low_coverage_cycle_not_qualified():
    m = RoomModel(safety_margin_min=10.0)
    _run_day(m, 0, "2026-12-20", 2.0)
    _run_day(m, 1, "2026-12-21", 2.0, samples=230)  # 230 < 231 = 80 %
    a = _run_day(m, 2, "2026-12-22", 12.0)
    assert m.cycles["2026-12-21"].accepted == 230
    assert not m.cycles["2026-12-21"].qualified
    assert a["cycles_total"] == 3, a
    assert a["cycles_qualified"] == 2, a
    assert a["confidence"] < 1.0, a

    m_no_outdoor = RoomModel(safety_margin_min=10.0)
    a2 = _run_day(m_no_outdoor, 0, "2026-12-20", None)
    assert m_no_outdoor.cycles["2026-12-20"].accepted == 288
    assert m_no_outdoor.cycles["2026-12-20"].outdoor_n == 0
    assert not m_no_outdoor.cycles["2026-12-20"].qualified
    assert a2["cycles_qualified"] == 0, a2
    assert a2["confidence"] == 0.0, a2
    print("low coverage ok:", m.cycles["2026-12-21"].accepted, a["confidence"])


def test_cycle_persistence():
    m = RoomModel(safety_margin_min=10.0)
    _run_day(m, 0, "2026-12-20", 2.0)
    _run_day(m, 1, "2026-12-21", 12.0)
    data = m.to_dict()
    m2 = RoomModel.from_dict(data)
    assert set(m2.cycles) == {"2026-12-20", "2026-12-21"}
    assert m2.cycles["2026-12-21"].accepted == 288
    assert m2.cycles["2026-12-21"].outdoor_n == 288
    assert abs(m2.cycles["2026-12-21"].mean_outdoor - 12.0) < 1e-6
    a = m2.update(1_800_000_000.0, 20.0, 50.0, 40.0, True, 100.0, 12.0, cycle_key="2026-12-22")
    assert a["cycles_total"] == 3, a
    assert a["cycles_qualified"] == 2, a

    legacy = {k: v for k, v in data.items() if k != "cycles"}
    m3 = RoomModel.from_dict(legacy)
    assert m3.cycles == {}
    a3 = m3.update(1_800_000_000.0, 20.0, 50.0, 40.0, True, 100.0, 2.0)
    assert a3["cycles_total"] == 1, a3
    assert a3["cycles_qualified"] == 0, a3
    assert a3["confidence"] == 0.0, a3
    print("cycle persistence ok:", len(m2.cycles), a3["confidence"])


def test_reset_clears_cycles():
    m = RoomModel(safety_margin_min=10.0)
    _run_day(m, 0, "2026-12-20", 2.0)
    _run_day(m, 1, "2026-12-21", 2.0)
    _run_day(m, 2, "2026-12-22", 12.0)
    assert len(m.cycles) == 3
    m.break_continuity()
    assert len(m.cycles) == 3
    assert m.cycles["2026-12-22"].accepted == 288
    m.reset_learning()
    assert m.cycles == {}
    a = m.update(1_800_000_000.0, 20.0, 50.0, 40.0, True, 100.0, 2.0, cycle_key="2026-12-23")
    assert a["cycles_total"] == 1, a
    assert a["cycles_qualified"] == 0, a
    assert a["confidence"] == 0.0, a
    print("reset cycles ok:", a["cycles_total"], a["confidence"])


def test_cycle_pruning():
    m = RoomModel()
    base = 1_800_000_000.0
    start = date(2025, 1, 1)
    for i in range(400):
        key = (start + timedelta(days=i)).isoformat()
        m.update(base + i * 86400.0, 20.0, 50.0, 40.0, False, 0.0, 5.0, cycle_key=key)
    assert len(m.cycles) == 365, len(m.cycles)
    assert (start + timedelta(days=399)).isoformat() in m.cycles
    assert (start + timedelta(days=35)).isoformat() in m.cycles
    assert (start + timedelta(days=34)).isoformat() not in m.cycles
    print("cycle pruning ok:", len(m.cycles))


if __name__ == "__main__":
    test_heating()
    test_cooling()
    test_persistence()
    test_jump_rejected()
    test_bias()
    test_replay_after_live_timestamp()
    test_unknown()
    test_passive_warming_not_learned()
    test_active_heating_learned_and_warmup()
    test_max_lead_cap()
    test_confidence_three_cycles_two_bins()
    test_confidence_three_cycles_one_bin()
    test_confidence_two_cycles_two_bins()
    test_low_coverage_cycle_not_qualified()
    test_cycle_persistence()
    test_reset_clears_cycles()
    test_cycle_pruning()
    print("ALL TESTS PASSED")
