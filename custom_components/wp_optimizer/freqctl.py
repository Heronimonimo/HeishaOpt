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

On top of the model:
  FreqEstimator  a scalar Kalman filter: between readings it predicts the frequency from the
                 target and outlet with the model, each reading corrects it. The reading
                 alternates between two neighbouring values (the real frequency is in between)
                 and comes every ~5 s, so it is a noisy measurement, not the truth. This
                 replaces averaging (which lagged 10-15 s behind a fast change).
  plan_up/down   the whole-degree target that reaches the wanted frequency in about one
                 minute, from the model (rate needed → gap → target), within limits.
  should_stop    the moment to go back inside the dead band: when the estimate, moved on by
                 the command delay, reaches the wanted frequency.
  Gains          two scale factors (up and down) learned from completed moves: observed rate /
                 modelled rate, bounded 0.5-2.

Pure Python, no Home Assistant imports: tested with a simulated heat pump (tests/test_freqctl.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math


@dataclass
class Model:
    dead_up: float = 1.0           # K: above this gap the frequency rises
    dead_down: float = 1.25        # K: below minus this gap the frequency falls
    k_up_lo: float = 3.6           # Hz/min per K beyond the band, below split_hz
    k_up_hi: float = 5.8           # ... at or above split_hz
    k_down_lo: float = 5.3
    k_down_hi: float = 8.4
    split_hz: float = 34.0
    outlet_per_hz: float = 0.028   # K outlet rise per Hz frequency rise (during a move)
    scale_up: float = 1.0          # learned: observed / modelled rate of moves up
    scale_down: float = 1.0        # ... and down

    def rate(self, hz: float, gap: float) -> float:
        """Frequency change, Hz/min, at this frequency and gap (target − outlet)."""
        if gap > self.dead_up:
            k = self.k_up_lo if hz < self.split_hz else self.k_up_hi
            return self.scale_up * k * (gap - self.dead_up)
        if gap < -self.dead_down:
            k = self.k_down_lo if hz < self.split_hz else self.k_down_hi
            return -self.scale_down * k * (-gap - self.dead_down)
        return 0.0

    def gap_for(self, hz: float, rate: float) -> float:
        """The gap that gives this rate (Hz/min, sign = direction)."""
        if rate > 0:
            k = self.scale_up * (self.k_up_lo if hz < self.split_hz else self.k_up_hi)
            return self.dead_up + rate / max(0.1, k)
        if rate < 0:
            k = self.scale_down * (self.k_down_lo if hz < self.split_hz else self.k_down_hi)
            return -(self.dead_down + (-rate) / max(0.1, k))
        return 0.0

    def learn(self, direction: str, observed: float, predicted: float, weight: float = 0.3) -> None:
        """After a move: nudge the scale towards observed / predicted rate (both Hz/min, same sign)."""
        if not predicted or abs(predicted) < 1.0 or observed * predicted <= 0:
            return
        r = min(2.0, max(0.5, observed / predicted))
        if direction == "up":
            self.scale_up = min(2.0, max(0.5, self.scale_up * (1 + weight * (r - 1))))
        else:
            self.scale_down = min(2.0, max(0.5, self.scale_down * (1 + weight * (r - 1))))

    def to_dict(self) -> dict:
        return {"scale_up": round(self.scale_up, 3), "scale_down": round(self.scale_down, 3)}

    def load(self, d: dict | None) -> None:
        for k in ("scale_up", "scale_down"):
            try:
                setattr(self, k, min(2.0, max(0.5, float((d or {}).get(k, 1.0)))))
            except (TypeError, ValueError):
                pass


@dataclass
class FreqEstimator:
    """Scalar Kalman filter for the real compressor frequency."""
    q_per_s: float = 0.02          # Hz²/s process noise: model error (≈ 1.1 Hz sd after a minute)
    r_meas: float = 0.35           # Hz²: a reading alternates ±0.5 Hz around the real value, plus noise
    min_interval_s: float = 4.0    # readings come every ~5 s: count one at most this often
    x: float | None = None
    p: float = 25.0
    t: float | None = None
    t_meas: float | None = None
    rate: float = 0.0              # Hz/min from the model at the last prediction

    def reset(self, hz: float | None = None, now: float | None = None) -> None:
        self.x, self.p, self.t, self.t_meas, self.rate = hz, (25.0 if hz is None else 1.0), now, None, 0.0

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
            self.x = max(lo - 0.5, self.x)
        if hi is not None:
            self.x = min(hi + 0.5, self.x)
        self.p += self.q_per_s * dt + (abs(self.rate) * dt / 60.0) ** 2 * 0.1   # moving: less sure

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


@dataclass
class Plan:
    target: int
    secs: float                    # expected time to reach the wanted frequency
    gap: float


def _whole_up(outlet: float, gap: float) -> int:
    return int(math.ceil(outlet + gap - 1e-9))


def _whole_down(outlet: float, gap: float) -> int:
    return int(math.floor(outlet + gap + 1e-9))


def plan_up(model: Model, hz: float, want: float, outlet: float, t_high: float,
            aim_s: float = 60.0, max_gap: float = 5.0) -> Plan:
    """The lowest whole-degree target that reaches want in about aim_s (or the strongest allowed)."""
    best = None
    lo = _whole_up(outlet, model.dead_up + 0.25)
    for t in range(lo, int(math.floor(min(t_high, outlet + max_gap) + 1e-9)) + 1):
        secs = time_to(model, hz, want, t, outlet)
        best = Plan(t, secs, t - outlet)
        if secs <= aim_s:
            break
    if best is None:                                   # not even the weakest push fits under t_high
        t = int(min(t_high, max(lo, math.floor(outlet))))
        best = Plan(t, time_to(model, hz, want, t, outlet), t - outlet)
    return best


def plan_down(model: Model, hz: float, want: float, outlet: float, t_low: float,
              aim_s: float = 60.0, max_gap: float = 3.75) -> Plan:
    """The highest whole-degree target below the outlet that reaches want in about aim_s."""
    best = None
    hi = _whole_down(outlet, -(model.dead_down + 0.25))
    for t in range(hi, int(math.ceil(max(t_low, outlet - max_gap) - 1e-9)) - 1, -1):
        secs = time_to(model, hz, want, t, outlet)
        best = Plan(t, secs, t - outlet)
        if secs <= aim_s:
            break
    if best is None:
        t = int(max(t_low, hi))
        best = Plan(t, time_to(model, hz, want, t, outlet), t - outlet)
    return best


def time_to(model: Model, hz: float, want: float, target: float, outlet: float, step_s: float = 2.0,
            limit_s: float = 900.0) -> float:
    """Simulated seconds until the frequency reaches want with this fixed target (outlet follows)."""
    x, o, t = hz, outlet, 0.0
    up = want > hz
    while t < limit_s:
        r = model.rate(x, target - o)
        if r == 0 or (r > 0) != up:
            return math.inf
        dx = r * step_s / 60.0
        x += dx
        o += model.outlet_per_hz * dx if up else model.outlet_per_hz * dx * 0.5
        t += step_s
        if (up and x >= want) or (not up and x <= want):
            return t
    return math.inf


def should_stop(model: Model, est: FreqEstimator, want: float, target: float, outlet: float, direction: str,
                lead_s: float = 10.0, tol: float = 0.0) -> bool:
    """Stop the move now: the estimate, moved on by the command delay (lead_s), reaches want."""
    if est.x is None:
        return True
    ahead = est.x + model.rate(est.x, target - outlet) * lead_s / 60.0
    return ahead >= want - tol if direction == "up" else ahead <= want + tol


def hold_target(outlet: float, current: float | None, model: Model, t_low: float, t_high: float) -> int:
    """A whole-degree target inside the dead band, away from its edges: the current target while it
    is between 1.0 K below and 0.5 K above the outlet, else the outlet rounded (gap within ±0.5)."""
    if current is not None and current == int(current) and t_low <= current <= t_high \
            and -min(1.0, model.dead_down - 0.25) <= current - outlet <= min(0.5, model.dead_up - 0.5):
        return int(current)
    return int(min(t_high, max(t_low, math.floor(outlet + 0.5))))
