"""Model-based compressor frequency control for a Panasonic Aquarea in direct mode.

Model of the heat pump's own controller, identified from 5-second HeishaMon data (7.7 days,
41,605 samples, 2026-11-24 .. 12-01, tested out of sample on the steered days):

  gap = water target − outlet
  inside the dead band (−dead_down ≤ gap ≤ dead_up)  → the frequency does not change
  gap > dead_up                                      → +k_up(Hz)·(gap − dead_up)   Hz/min
  gap < −dead_down                                   → −k_down(Hz)·(−gap − dead_down) Hz/min
  dead_up 1.0 K, dead_down 1.25 K; k_up 3.6 (< 34 Hz) / 5.8 (≥ 34 Hz), k_down 5.3 / 8.4

There is no delay (the change follows the current gap; correlation highest at lag 0) and no
anticipation of the outlet trend (best weight 0), so once the target is back inside the dead
band the frequency stops changing at once. The outlet follows the frequency only slowly
(about +0.028 K per Hz while climbing), so a fixed target stays effective during a move.

Frequency control itself now aims at the heat pump's once-a-minute check (checkctl.py): this
continuous model is only the average of that staircase. It stays for the estimator in water
temperature mode and for the dead band (hold_target).

On top of the model:
  FreqEstimator  a scalar Kalman filter: between readings it predicts the frequency from the
                 target and outlet with the model, each reading corrects it. The reading
                 alternates between two neighbouring values (the real frequency is in between)
                 and comes every ~5 s, so it is a noisy measurement, not the truth. This
                 replaces averaging (which lagged 10-15 s behind a fast change).
  hold_target    a whole-degree target inside the dead band.

The frequency state the coordinator keeps between readings is here too: HzAvg (30-s mean for diagnostics),
HzCorrection (measured / modelled heat), MoveLog (the moves, for evaluation), Pulse (timing of the step-down
targets), hz_for (the frequency for a heat output) and early_lead_s (the early start before a plan step).

Pure Python, no Home Assistant imports (tests/test_freqctl.py).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

from .config import CFG
from .model import Params, hz_at

if TYPE_CHECKING:
    from .target import TargetSettings

_F = CFG["frequency"]
SCALE_START = _F["scale_start"]             # learned scale of the modelled rate, start value ...
SCALE_RANGE = tuple(_F["scale_range"])      # ... clamped to this
LEARN_MIN_RATE = _F["learn_min_rate"]       # Hz/min: only moves predicted at least this fast teach the scale
VAR_UNKNOWN = _F["var_unknown"]             # Hz²: variance of the estimate without a reading ...
VAR_RESET = _F["var_reset"]                 # ... and right after a reset to a reading
READING_SPREAD = _F["reading_spread"]       # Hz: the estimate stays within this of the limits
MOVE_VAR = _F["move_var"]                   # moving: extra variance per (Hz moved)²
ONSET_VAR = _F["onset_var"]                 # Hz²: added when a step starts (the estimate follows the readings at once)
# hold_target: kept between HOLD_BELOW below and HOLD_ABOVE above the outlet, the edge margins inside the dead band
HOLD_BELOW, HOLD_EDGE_DOWN = _F["hold_below"], _F["hold_edge_down"]
HOLD_ABOVE, HOLD_EDGE_UP = _F["hold_above"], _F["hold_edge_up"]


@dataclass
class Model:
    # identified values: settings.yaml, frequency
    dead_up: float = _F["dead_up"]             # K: above this gap the frequency rises
    dead_down: float = _F["dead_down"]         # K: below minus this gap the frequency falls
    k_up_lo: float = _F["k_up_lo"]             # Hz/min per K beyond the band, below split_hz
    k_up_hi: float = _F["k_up_hi"]             # ... at or above split_hz
    k_down_lo: float = _F["k_down_lo"]
    k_down_hi: float = _F["k_down_hi"]
    split_hz: float = _F["split_hz"]
    outlet_per_hz: float = _F["outlet_per_hz"]  # K outlet rise per Hz frequency rise (during a move)
    scale_up: float = SCALE_START              # learned: observed / modelled rate of moves up
    scale_down: float = SCALE_START            # ... and down

    def rate(self, hz: float, gap: float) -> float:
        """Frequency change, Hz/min, at this frequency and gap (target − outlet)."""
        if gap > self.dead_up:
            k = self.k_up_lo if hz < self.split_hz else self.k_up_hi
            return self.scale_up * k * (gap - self.dead_up)
        if gap < -self.dead_down:
            k = self.k_down_lo if hz < self.split_hz else self.k_down_hi
            return -self.scale_down * k * (-gap - self.dead_down)
        return 0.0

    def learn(self, direction: str, observed: float, predicted: float, weight: float = _F["learn_weight"]) -> None:
        """After a move: nudge the scale towards observed / predicted rate (both Hz/min, same sign)."""
        if not predicted or abs(predicted) < LEARN_MIN_RATE or observed * predicted <= 0:
            return
        lo, hi = SCALE_RANGE
        r = min(hi, max(lo, observed / predicted))
        if direction == "up":
            self.scale_up = min(hi, max(lo, self.scale_up * (1 + weight * (r - 1))))
        else:
            self.scale_down = min(hi, max(lo, self.scale_down * (1 + weight * (r - 1))))

    def to_dict(self) -> dict:
        return {"scale_up": round(self.scale_up, 3), "scale_down": round(self.scale_down, 3)}

    def load(self, d: dict | None) -> None:
        for k in ("scale_up", "scale_down"):
            try:
                setattr(self, k, min(SCALE_RANGE[1], max(SCALE_RANGE[0], float((d or {}).get(k, SCALE_START)))))
            except (TypeError, ValueError):
                pass


@dataclass
class FreqEstimator:
    """Scalar Kalman filter for the real compressor frequency."""
    q_per_s: float = _F["q_per_s"]  # Hz²/s process noise: model error (≈ 1.1 Hz sd after a minute)
    r_meas: float = _F["r_meas"]    # Hz²: a reading alternates ±0.5 Hz around the real value, plus noise
    min_interval_s: float = _F["min_interval_s"]  # readings come every ~5 s: count one at most this often
    x: float | None = None
    p: float = VAR_UNKNOWN
    t: float | None = None
    t_meas: float | None = None
    rate: float = 0.0              # Hz/min from the model at the last prediction

    def reset(self, hz: float | None = None, now: float | None = None) -> None:
        self.x, self.p, self.t, self.t_meas, self.rate = hz, (VAR_UNKNOWN if hz is None else VAR_RESET), now, None, 0.0

    def predict(self, now: float, model: Model, target: float | None, outlet: float | None,
                lo: float | None = None, hi: float | None = None) -> None:
        if self.x is None or self.t is None:
            self.t = now
            return
        dt = max(0.0, now - self.t)
        self.t = now
        if dt <= 0:
            return
        self.rate = model.rate(self.x, target - outlet) if target is not None and outlet is not None else 0.0
        self.x += self.rate * dt / 60.0
        if lo is not None:
            self.x = max(lo - READING_SPREAD, self.x)
        if hi is not None:
            self.x = min(hi + READING_SPREAD, self.x)
        self.p += self.q_per_s * dt + (abs(self.rate) * dt / 60.0) ** 2 * MOVE_VAR   # moving: less sure

    def measure(self, now: float, reading: float | None) -> None:
        if reading is None:
            return
        if self.x is None:
            self.reset(reading, now)
            self.t_meas = now
            return
        if self.t_meas is not None and now - self.t_meas < self.min_interval_s:
            return
        self.t_meas = now
        k = self.p / (self.p + self.r_meas)
        self.x += k * (reading - self.x)
        self.p *= (1 - k)


def hold_target(outlet: float, current: float | None, model: Model, t_low: float, t_high: float) -> int:
    """A whole-degree target inside the dead band, away from its edges: the current target while it
    is between 1.0 K below and 0.5 K above the outlet, else the outlet rounded (gap within ±0.5)."""
    if current is not None and current == int(current) and t_low <= current <= t_high \
            and -min(HOLD_BELOW, model.dead_down - HOLD_EDGE_DOWN) <= current - outlet <= min(HOLD_ABOVE, model.dead_up - HOLD_EDGE_UP):
        return int(current)
    return int(min(t_high, max(t_low, math.floor(outlet + 0.5))))


# ---------------------------------------------------------------- frequency state kept by the coordinator
_T = CFG["target"]
HZ_BAND = _T["hz_band"]                # Hz: aim at a check when the frequency is further off than this (up: target.UP_BAND_MAX)
HZ_CORR_RANGE = tuple(_T["hz_corr_range"])  # the heat-per-Hz correction is clamped to this
MOVE_KINDS = {"aimup", "aimdown", "await"}  # decision kinds of a move (target.py has the others)


class HzAvg:
    """Time-weighted mean compressor frequency over the last window_s seconds."""

    def __init__(self, window_s: float = 60.0) -> None:
        self.window_s = window_s
        self.samples: list[tuple[float, float]] = []

    def add(self, ts: float, hz: float | None) -> None:
        if hz is None:
            return
        if self.samples and self.samples[-1][1] == hz:
            return
        self.samples.append((ts, hz))
        # keep one sample from before the window: it holds until the next one
        while len(self.samples) > 1 and self.samples[1][0] <= ts - self.window_s:
            self.samples.pop(0)

    def mean(self, now: float) -> float | None:
        if not self.samples:
            return None
        start, tot, acc = now - self.window_s, 0.0, 0.0
        for i, (ts, v) in enumerate(self.samples):
            te = self.samples[i + 1][0] if i + 1 < len(self.samples) else now
            a, z = max(ts, start), min(te, now)
            if z > a:
                acc, tot = acc + v * (z - a), tot + (z - a)
        return acc / tot if tot > 0 else self.samples[-1][1]


class HzCorrection:
    """Slow correction of the modelled heat: measured heat / modelled heat at the running frequency,
    smoothed with a time constant of tau_s, in steady running only. The fit already holds how the
    heat per Hz changes with the speed (model.heat_at); this only follows drift (season, frost on
    the coil, sensors). Frequency control divides the planned heat by it (it delivers 8 % too
    much → about 8 % less heat asked of the frequency)."""

    def __init__(self, value: float = 1.0, tau_s: float = _T["hz_corr_tau_s"], lo: float = HZ_CORR_RANGE[0],
                 hi: float = HZ_CORR_RANGE[1]) -> None:
        self.value, self.tau_s, self.lo, self.hi = value, tau_s, lo, hi
        self.last: float | None = None

    def sample(self, now: float, measured_kw: float | None, model_kw: float | None) -> None:
        if measured_kw is None or not model_kw or model_kw <= _T["hz_corr_min_kw"]:
            self.last = None
            return
        dt = 0.0 if self.last is None else min(_T["hz_corr_max_dt_s"], max(0.0, now - self.last))
        self.last = now
        if dt <= 0:
            return
        a = dt / self.tau_s
        r = min(self.hi, max(self.lo, measured_kw / model_kw))
        self.value = min(self.hi, max(self.lo, self.value + a * (r - self.value)))

    def pause(self) -> None:
        self.last = None


class MoveLog:
    """Frequency-control moves for evaluation: start and end frequency, wanted frequency, duration,
    push levels used, and the overshoot (beyond the wanted frequency, in the direction of the move)
    in the minute after the move stopped."""

    AFTER_S = _T["move_after_s"]

    def __init__(self, keep: int = _T["move_log_keep"], done: list | None = None) -> None:
        self.keep, self.cur, self.after = keep, None, None
        self.finished: dict | None = None          # the move just completed (with its overshoot): for learning
        self.done: list[dict] = list(done or [])[-keep:]

    def _finish(self) -> None:
        if self.after is not None:
            self.done = (self.done + [self.after])[-self.keep:]
            self.finished, self.after = self.after, None

    def update(self, now: float, kind: str, level: float, hz: float | None, want: float | None) -> None:
        moving = kind in MOVE_KINDS
        dirn = "up" if kind == "aimup" else "down" if kind == "aimdown" else (self.cur or {}).get("dir")
        if moving and dirn is None:
            moving = False                     # waiting for the first aimed check: not a move yet
        if self.after is not None and hz is not None:
            a = self.after
            dev = (hz - a["want"]) if a["dir"] == "up" else (a["want"] - hz)
            a["overshoot"] = round(max(a["overshoot"], dev), 1)
            if now - a["stop_ts"] >= self.AFTER_S or moving:
                self._finish()
        if moving and hz is not None:
            if self.cur is None or self.cur["dir"] != dirn:
                self.cur = {"start_ts": round(now), "dir": dirn, "hz_start": round(hz, 1),
                            "want": round(want, 1) if want is not None else None, "levels": [round(level, 2)],
                            "paused": False}
            else:
                if kind != "await" and level and round(level, 2) != self.cur["levels"][-1]:
                    self.cur["levels"].append(round(level, 2))
                if want is not None:
                    self.cur["want"] = round(want, 1)
        elif not moving and self.cur is not None:
            c = self.cur
            c.update(stop_ts=round(now), secs=round(now - c["start_ts"]), hz_end=round(hz, 1) if hz is not None else None,
                     overshoot=0.0)
            if c["want"] is None:
                c["want"] = round(hz, 1) if hz is not None else 0.0
            self._finish()
            self.after, self.cur = c, None


def hz_for(q: float, t_out: float, p: Params, corr: float = 1.0, flow: float | None = None,
           rh: float | None = None) -> float:
    """Compressor frequency for q kW heat at this outlet and outdoor humidity (the heat pump's numbers in use, unitmap;
    live-corrected)."""
    return hz_at(p, q, t_out, corr, flow, rh)


RISE_HZ_MIN = _T["rise_hz_min"]    # aimed at the checks: up to ~7 Hz per check (one a minute), less at the end
FALL_HZ_MIN = _T["fall_hz_min"]    # ... the same going down
EARLY_MAX_S = _T["early_max_s"]    # start a change at most this long before the quarter hour


def early_lead_s(hz_now: float | None, hz_next: float | None, band: float = HZ_BAND) -> float:
    """How long before the next step to start moving to its frequency: half the ramp time, so the
    ramp is centred on the step boundary and each step gets about its planned energy."""
    if hz_now is None or hz_next is None or abs(hz_next - hz_now) <= band:
        return 0.0
    rate = RISE_HZ_MIN if hz_next > hz_now else FALL_HZ_MIN
    return min(EARLY_MAX_S, abs(hz_next - hz_now) / rate * 60.0 / 2.0)


class Pulse:
    """Times the step-down targets: at most pulse_s in a row, then rest_s at the hold."""

    def __init__(self) -> None:
        self.deep_since: float | None = None
        self.rest_until: float | None = None

    def ok(self, now: float, s: TargetSettings) -> bool:
        if self.deep_since is not None and now - self.deep_since >= s.pulse_s:
            self.deep_since, self.rest_until = None, now + s.rest_s
        return self.rest_until is None or now >= self.rest_until

    def update(self, now: float, deep: bool, s: TargetSettings) -> float | None:
        """Record whether a step-down target is sent now; returns when to check again (or None)."""
        if deep:
            if self.deep_since is None:
                self.deep_since, self.rest_until = now, None
            return self.deep_since + s.pulse_s
        if self.deep_since is not None:        # ended early: rest anyway, its stop timer may still run
            self.deep_since, self.rest_until = None, now + s.rest_s
        return self.rest_until if self.rest_until is not None and now < self.rest_until else None
