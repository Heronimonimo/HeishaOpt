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

Pure Python, no Home Assistant imports (tests/test_freqctl.py).
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .config import CFG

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
