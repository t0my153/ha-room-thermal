"""Pure-Python thermal learning model for Raum-Thermik.

No Home Assistant imports live here so the model can be unit-tested offline.
All rates are in K/h, time constants in hours, times in minutes unless noted.
Timestamps are epoch seconds (UTC).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

BINS = ("cold", "mild", "cool", "warm")
ALPHA = 0.2
RATE_UPDATE_INTERVAL = 900  # s, avoid re-feeding overlapping windows too often
CYCLE_SAMPLES_PER_DAY = 288  # 5-minute samples in one local calendar day
CYCLE_MIN_SAMPLES = 231  # >= 80 % of 288
CYCLE_MIN_QUALIFIED = 3
CYCLE_MIN_OUTDOOR_BINS = 2
MAX_CYCLES = 365


def outdoor_bin(outdoor: float | None) -> str | None:
    """Return the outdoor-temperature bin used for separate learning."""
    if outdoor is None:
        return None
    if outdoor < 0:
        return "cold"
    if outdoor < 5:
        return "mild"
    if outdoor < 10:
        return "cool"
    return "warm"


def _default_cycle_key(now: float) -> str:
    """Fallback cycle key (UTC date) for callers that do not pass a local date."""
    return datetime.fromtimestamp(float(now), tz=timezone.utc).date().isoformat()


@dataclass
class Stats:
    heat_rate: float | None = None
    heat_n: int = 0
    heat_r2: float | None = None
    cool_rate: float | None = None
    cool_n: int = 0
    cool_r2: float | None = None
    tau_h: float | None = None
    tau_n: int = 0
    tau_r2: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "heat_rate": self.heat_rate,
            "heat_n": self.heat_n,
            "heat_r2": self.heat_r2,
            "cool_rate": self.cool_rate,
            "cool_n": self.cool_n,
            "cool_r2": self.cool_r2,
            "tau_h": self.tau_h,
            "tau_n": self.tau_n,
            "tau_r2": self.tau_r2,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Stats":
        data = data or {}
        return cls(
            heat_rate=_opt_float(data.get("heat_rate")),
            heat_n=int(data.get("heat_n") or 0),
            heat_r2=_opt_float(data.get("heat_r2")),
            cool_rate=_opt_float(data.get("cool_rate")),
            cool_n=int(data.get("cool_n") or 0),
            cool_r2=_opt_float(data.get("cool_r2")),
            tau_h=_opt_float(data.get("tau_h")),
            tau_n=int(data.get("tau_n") or 0),
            tau_r2=_opt_float(data.get("tau_r2")),
        )


@dataclass
class CycleStats:
    """Accepted learning coverage for one local calendar day ("cycle")."""

    accepted: int = 0
    outdoor_sum: float = 0.0
    outdoor_n: int = 0

    @property
    def mean_outdoor(self) -> float | None:
        if self.outdoor_n <= 0:
            return None
        return self.outdoor_sum / self.outdoor_n

    @property
    def qualified(self) -> bool:
        """A cycle counts only with >= 80 % coverage and at least one outdoor sample."""
        return self.accepted >= CYCLE_MIN_SAMPLES and self.outdoor_n >= 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "outdoor_sum": round(self.outdoor_sum, 4),
            "outdoor_n": self.outdoor_n,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "CycleStats":
        data = data or {}
        return cls(
            accepted=int(data.get("accepted") or 0),
            outdoor_sum=_opt_float(data.get("outdoor_sum")) or 0.0,
            outdoor_n=int(data.get("outdoor_n") or 0),
        )


def _opt_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        if math.isnan(out) or math.isinf(out):
            return None
        return out
    except (TypeError, ValueError):
        return None


def _ema(current: float | None, new: float, n_before: int, alpha: float = ALPHA) -> float:
    """Exponential smoothing; first observation is used as-is."""
    if current is None or n_before <= 0:
        return float(new)
    return current * (1.0 - alpha) + float(new) * alpha


def _linreg(xs: list[float], ys: list[float]) -> tuple[float | None, float | None]:
    """Least-squares slope and R-squared."""
    n = len(xs)
    if n < 2:
        return None, None
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 1e-12:
        return None, None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    intercept = my - slope * mx
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    ss_tot = sum((y - my) ** 2 for y in ys)
    r2 = 1.0 if ss_tot <= 1e-12 else max(0.0, 1.0 - ss_res / ss_tot)
    return slope, r2


def _update_stat(stats: Stats, kind: str, value: float, r2: float) -> None:
    key = {"heat": "heat_rate", "cool": "cool_rate", "tau": "tau_h"}[kind]
    n_key = {"heat": "heat_n", "cool": "cool_n", "tau": "tau_n"}[kind]
    r_key = {"heat": "heat_r2", "cool": "cool_r2", "tau": "tau_r2"}[kind]
    n_before = int(getattr(stats, n_key))
    setattr(stats, key, round(_ema(getattr(stats, key), value, n_before), 4))
    setattr(stats, r_key, round(_ema(getattr(stats, r_key), r2, n_before), 4))
    setattr(stats, n_key, n_before + 1)


class RoomModel:
    """Learns warm-up rate and cool-down behaviour of one room.

    The model is deliberately conservative: it only learns from clean phases
    with a plausible linear fit, rejects sensor jumps, and keeps separate
    statistics for outdoor-temperature bins with an overall fallback.
    """

    def __init__(
        self,
        safety_margin_min: float = 10.0,
        window_min: float = 60.0,
        min_samples: int = 4,
        max_lead_min: float = 720.0,
    ) -> None:
        self.safety_margin_min = float(safety_margin_min)
        self.window_min = float(window_min)
        self.min_samples = int(min_samples)
        self.max_lead_min = float(max_lead_min)
        self.stats = Stats()
        self.bins: dict[str, Stats] = {b: Stats() for b in BINS}
        self.cycles: dict[str, CycleStats] = {}
        self.samples: list[list[float]] = []  # [timestamp, temperature]
        self.last_heat_update: float = 0.0
        self.last_cool_update: float = 0.0
        self.warmup_active: dict[str, float] | None = None
        self._warmup_off_since: float | None = None
        self.last_warmup_min: float | None = None
        self.last_warmup_ts: float | None = None
        self.warmup_min_ema: float | None = None
        self.cooldown_active: dict[str, float] | None = None
        self.last_cooldown_min: float | None = None
        self.last_cooldown_ts: float | None = None
        self.cooldown_min_ema: float | None = None
        self.bias_offset: float = 0.0
        self.bias_n: int = 0
        self.last_ref_ts: float | None = None
        self.last_ref_value: float | None = None

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "safety_margin_min": self.safety_margin_min,
            "window_min": self.window_min,
            "min_samples": self.min_samples,
            "max_lead_min": self.max_lead_min,
            "stats": self.stats.to_dict(),
            "bins": {k: v.to_dict() for k, v in self.bins.items()},
            "cycles": {k: v.to_dict() for k, v in self.cycles.items()},
            "samples": self.samples[-60:],
            "last_heat_update": self.last_heat_update,
            "last_cool_update": self.last_cool_update,
            "warmup_active": self.warmup_active,
            "warmup_off_since": self._warmup_off_since,
            "last_warmup_min": self.last_warmup_min,
            "last_warmup_ts": self.last_warmup_ts,
            "warmup_min_ema": self.warmup_min_ema,
            "cooldown_active": self.cooldown_active,
            "last_cooldown_min": self.last_cooldown_min,
            "last_cooldown_ts": self.last_cooldown_ts,
            "cooldown_min_ema": self.cooldown_min_ema,
            "bias_offset": self.bias_offset,
            "bias_n": self.bias_n,
            "last_ref_ts": self.last_ref_ts,
            "last_ref_value": self.last_ref_value,
        }

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any] | None,
        safety_margin_min: float | None = None,
        max_lead_min: float | None = None,
    ) -> "RoomModel":
        data = data or {}
        model = cls(
            safety_margin_min=(
                safety_margin_min
                if safety_margin_min is not None
                else (
                    10.0
                    if data.get("safety_margin_min") is None
                    else float(data.get("safety_margin_min"))
                )
            ),
            window_min=float(data.get("window_min") or 60.0),
            min_samples=int(data.get("min_samples") or 4),
            max_lead_min=(
                max_lead_min
                if max_lead_min is not None
                else (
                    720.0
                    if data.get("max_lead_min") is None
                    else float(data.get("max_lead_min"))
                )
            ),
        )
        model.stats = Stats.from_dict(data.get("stats"))
        raw_bins = data.get("bins") or {}
        model.bins = {b: Stats.from_dict(raw_bins.get(b)) for b in BINS}
        raw_cycles = data.get("cycles") or {}
        if isinstance(raw_cycles, dict):
            for key, raw in raw_cycles.items():
                if isinstance(key, str) and isinstance(raw, dict):
                    model.cycles[key] = CycleStats.from_dict(raw)
        model.samples = []
        for row in data.get("samples") or []:
            try:
                model.samples.append([float(row[0]), float(row[1])])
            except (TypeError, ValueError, IndexError):
                continue
        model.last_heat_update = float(data.get("last_heat_update") or 0.0)
        model.last_cool_update = float(data.get("last_cool_update") or 0.0)
        model.warmup_active = data.get("warmup_active")
        model._warmup_off_since = data.get("warmup_off_since")
        model.last_warmup_min = _opt_float(data.get("last_warmup_min"))
        model.last_warmup_ts = _opt_float(data.get("last_warmup_ts"))
        model.warmup_min_ema = _opt_float(data.get("warmup_min_ema"))
        model.cooldown_active = data.get("cooldown_active")
        model.last_cooldown_min = _opt_float(data.get("last_cooldown_min"))
        model.last_cooldown_ts = _opt_float(data.get("last_cooldown_ts"))
        model.cooldown_min_ema = _opt_float(data.get("cooldown_min_ema"))
        model.bias_offset = float(data.get("bias_offset") or 0.0)
        model.bias_n = int(data.get("bias_n") or 0)
        model.last_ref_ts = _opt_float(data.get("last_ref_ts"))
        model.last_ref_value = _opt_float(data.get("last_ref_value"))
        return model

    def reset_learning(self) -> None:
        """Forget all learned parameters but keep the configured margin."""
        safety = self.safety_margin_min
        self.__init__(
            safety_margin_min=safety,
            window_min=self.window_min,
            min_samples=self.min_samples,
            max_lead_min=self.max_lead_min,
        )

    # ------------------------------------------------------------------ reference bias
    def update_bias(self, ref_ts: float, ref_value: float, base_temp: float) -> bool:
        """Update a long-term bias correction from a slow reference sensor.

        Only called when the reference sensor has a new sample. The EWMA
        correction is added to the fast TRV signal in the coordinator, so
        hourly smoke-detector updates never distort the slope estimation.
        """
        if self.last_ref_ts is not None and ref_ts <= self.last_ref_ts + 1:
            return False
        diff = ref_value - base_temp
        if abs(diff) > 10.0:
            return False
        self.bias_offset = round(_ema(self.bias_offset, diff, self.bias_n, 0.25), 3)
        self.bias_n += 1
        self.last_ref_ts = ref_ts
        self.last_ref_value = ref_value
        return True

    def _prune_cycles(self) -> None:
        """Keep only the most recent MAX_CYCLES calendar days."""
        if len(self.cycles) <= MAX_CYCLES:
            return
        for key in sorted(self.cycles)[: len(self.cycles) - MAX_CYCLES]:
            self.cycles.pop(key, None)

    def break_continuity(self) -> None:
        """Break slope/event continuity, keeping learned statistics and cycles."""
        self.samples = []
        self.warmup_active = None
        self._warmup_off_since = None
        self.cooldown_active = None
        # Allow historical replay (and repeated backfills) after live samples
        # set a newer update timestamp for these rate limiters.
        self.last_heat_update = 0.0
        self.last_cool_update = 0.0

    # ------------------------------------------------------------------ sampling
    def add_sample(self, ts: float, temp: float) -> None:
        if self.samples:
            last_ts, last_temp = self.samples[-1]
            if ts - last_ts < 30:
                return
            gap = ts - last_ts
            if gap > 45 * 60:
                # Long outage (restart, HA down): do not bridge the gap.
                self.samples = []
            elif abs(temp - last_temp) > 1.5 and gap < 15 * 60:
                # Window opened / sensor jump: start a clean slope window.
                self.samples = [[last_ts, last_temp]]
        self.samples.append([ts, temp])
        cutoff = ts - 4 * 3600
        self.samples = [row for row in self.samples if row[0] >= cutoff]

    # ------------------------------------------------------------------ analysis
    def update(
        self,
        now: float,
        temp: float | None,
        target: float | None,
        eco_target: float | None,
        heating: bool,
        valve_position: float | None,
        outdoor: float | None,
        cycle_key: str | None = None,
    ) -> dict[str, Any]:
        if temp is not None:
            self.add_sample(now, temp)
            key = cycle_key or _default_cycle_key(now)
            cycle = self.cycles.get(key)
            if cycle is None:
                cycle = CycleStats()
                self.cycles[key] = cycle
                self._prune_cycles()
            cycle.accepted += 1
            if outdoor is not None:
                cycle.outdoor_sum += float(outdoor)
                cycle.outdoor_n += 1

        window = [row for row in self.samples if now - row[0] <= self.window_min * 60]
        slope_kph: float | None = None
        r2: float | None = None
        xs: list[float] = []
        ys: list[float] = []
        if len(window) >= self.min_samples:
            t0 = window[0][0]
            xs = [(row[0] - t0) / 3600.0 for row in window]
            ys = [row[1] for row in window]
            if xs[-1] - xs[0] >= 0.4:
                slope_kph, r2 = _linreg(xs, ys)

        # Phase detection -------------------------------------------------
        phase = "unknown"
        if temp is not None:
            if heating:
                phase = "heating"
            elif slope_kph is not None and slope_kph < -0.05:
                phase = "cooling"
            elif target is not None and temp < target - 0.3 and slope_kph is not None and slope_kph > 0.05:
                phase = "heating"
            else:
                phase = "holding"

        # Online learning -------------------------------------------------
        if (
            heating
            and slope_kph is not None
            and slope_kph > 0.15
            and (r2 or 0.0) >= 0.45
            and (target is None or temp is None or temp < target - 0.2)
            and now - self.last_heat_update >= RATE_UPDATE_INTERVAL
        ):
            self._record("heat", slope_kph, r2 or 0.0, outdoor)
            self.last_heat_update = now

        if (
            phase == "cooling"
            and slope_kph is not None
            and slope_kph < -0.08
            and (r2 or 0.0) >= 0.45
            and now - self.last_cool_update >= RATE_UPDATE_INTERVAL
        ):
            self._record("cool", -slope_kph, r2 or 0.0, outdoor)
            if outdoor is not None and temp is not None and temp - outdoor > 1.0:
                deltas = [row[1] - outdoor for row in window]
                if min(deltas) > 0.5:
                    log_slope, log_r2 = _linreg(xs, [math.log(d) for d in deltas])
                    if log_slope is not None and log_slope < -1e-4 and (log_r2 or 0.0) >= 0.5:
                        tau = -1.0 / log_slope
                        if 0.3 <= tau <= 500.0:
                            self._record("tau", tau, log_r2 or 0.0, outdoor)
            self.last_cool_update = now

        # Warm-up event: start below target, stop when target reached -----
        if heating and temp is not None and target is not None and target - temp >= 0.5:
            if self.warmup_active is None:
                self.warmup_active = {"start": now, "temp0": temp, "target": target}
            else:
                self.warmup_active["target"] = max(self.warmup_active.get("target", target), target)
            self._warmup_off_since = None
        if self.warmup_active is not None:
            wa = self.warmup_active
            if temp is not None and temp >= wa["target"] - 0.2:
                dur = (now - wa["start"]) / 60.0
                if 5.0 <= dur <= 360.0:
                    self.last_warmup_min = round(dur, 1)
                    self.last_warmup_ts = now
                    self.warmup_min_ema = round(
                        _ema(self.warmup_min_ema, dur, 0 if self.warmup_min_ema is None else 1, 0.3), 1
                    )
                self.warmup_active = None
                self._warmup_off_since = None
            elif not heating:
                if self._warmup_off_since is None:
                    self._warmup_off_since = now
                elif now - self._warmup_off_since > 1800:
                    self.warmup_active = None
                    self._warmup_off_since = None
            else:
                self._warmup_off_since = None

        # Cool-down event: duration for the first 1 K drop ----------------
        if phase == "cooling" and temp is not None and (target is None or temp >= target - 0.5):
            if self.cooldown_active is None:
                self.cooldown_active = {"start": now, "temp0": temp}
            elif temp <= self.cooldown_active["temp0"] - 1.0:
                dur = (now - self.cooldown_active["start"]) / 60.0
                if 10.0 <= dur <= 720.0:
                    self.last_cooldown_min = round(dur, 1)
                    self.last_cooldown_ts = now
                    self.cooldown_min_ema = round(
                        _ema(self.cooldown_min_ema, dur, 0 if self.cooldown_min_ema is None else 1, 0.3), 1
                    )
                self.cooldown_active = None
        elif phase == "heating":
            self.cooldown_active = None

        # Select the applicable learned values ----------------------------
        bin_stats = self.bins.get(outdoor_bin(outdoor)) if outdoor is not None else None

        def pick(attr: str, count_attr: str) -> float | None:
            if bin_stats is not None and getattr(bin_stats, attr) is not None and getattr(bin_stats, count_attr) >= 2:
                return getattr(bin_stats, attr)
            return getattr(self.stats, attr)

        heat_rate = pick("heat_rate", "heat_n")
        cool_rate = pick("cool_rate", "cool_n")
        tau_h = pick("tau_h", "tau_n")

        # Predictions -----------------------------------------------------
        remaining_min: float | None = None
        lead_min: float | None = None
        if temp is not None and target is not None:
            diff = target - temp
            if diff <= 0.2:
                remaining_min = 0.0
                lead_min = 0.0
            elif heat_rate is not None and heat_rate > 0.1:
                remaining_min = round(min(self.max_lead_min, diff / heat_rate * 60.0), 1)
                lead_min = round(remaining_min + self.safety_margin_min, 1)

        cool_time_min: float | None = None
        if temp is not None and eco_target is not None and temp > eco_target + 0.2:
            candidates: list[float] = []
            if (
                tau_h is not None
                and outdoor is not None
                and temp - outdoor > 0.5
                and eco_target - outdoor > 0.5
            ):
                t = tau_h * 60.0 * math.log((temp - outdoor) / (eco_target - outdoor))
                if 0.0 < t <= 1440.0:
                    candidates.append(t)
            if cool_rate is not None and cool_rate > 0.05:
                t = (temp - eco_target) / cool_rate * 60.0
                if 0.0 < t <= 1440.0:
                    candidates.append(t)
            if candidates:
                cool_time_min = round(candidates[0], 1)

        n_total = self.stats.heat_n + self.stats.cool_n + self.stats.tau_n
        cycles_total = len(self.cycles)
        cycles_qualified = 0
        coverage_sum = 0.0
        qualified_bins: set[str] = set()
        for cycle in self.cycles.values():
            coverage_sum += min(1.0, cycle.accepted / CYCLE_SAMPLES_PER_DAY)
            if cycle.qualified:
                cycles_qualified += 1
                b = outdoor_bin(cycle.mean_outdoor)
                if b is not None:
                    qualified_bins.add(b)
        cycles_avg_coverage = (
            round(coverage_sum / cycles_total, 3) if cycles_total else 0.0
        )
        sample_factor = min(1.0, n_total / 24.0)
        cycle_factor = min(1.0, cycles_qualified / CYCLE_MIN_QUALIFIED)
        bin_factor = min(1.0, len(qualified_bins) / CYCLE_MIN_OUTDOOR_BINS)
        confidence = round(min(sample_factor, cycle_factor, bin_factor), 2)

        analysis = {
            "phase": phase,
            "temp": round(temp, 2) if temp is not None else None,
            "target": round(target, 2) if target is not None else None,
            "eco_target": round(eco_target, 2) if eco_target is not None else None,
            "outdoor": round(outdoor, 2) if outdoor is not None else None,
            "outdoor_bin": outdoor_bin(outdoor),
            "slope_kph": round(slope_kph, 3) if slope_kph is not None else None,
            "r2": round(r2, 3) if r2 is not None else None,
            "heat_rate": round(heat_rate, 3) if heat_rate is not None else None,
            "cool_rate": round(cool_rate, 3) if cool_rate is not None else None,
            "tau_h": round(tau_h, 2) if tau_h is not None else None,
            "heat_n": self.stats.heat_n,
            "cool_n": self.stats.cool_n,
            "tau_n": self.stats.tau_n,
            "remaining_to_target_min": remaining_min,
            "lead_time_min": lead_min,
            "cool_time_to_eco_min": cool_time_min,
            "last_warmup_min": self.last_warmup_min,
            "warmup_min_ema": self.warmup_min_ema,
            "last_cooldown_min": self.last_cooldown_min,
            "cooldown_min_ema": self.cooldown_min_ema,
            "confidence": confidence,
            "cycles_qualified": cycles_qualified,
            "cycles_total": cycles_total,
            "cycles_avg_coverage": cycles_avg_coverage,
            "cycle_outdoor_bins": sorted(qualified_bins),
            "samples": len(self.samples),
            "bias_offset": self.bias_offset if self.bias_n else None,
            "bias_n": self.bias_n,
            "reference_value": self.last_ref_value,
        }
        return analysis

    def _record(self, kind: str, value: float, r2: float, outdoor: float | None) -> None:
        _update_stat(self.stats, kind, value, r2)
        b = outdoor_bin(outdoor)
        if b is not None:
            _update_stat(self.bins[b], kind, value, r2)
