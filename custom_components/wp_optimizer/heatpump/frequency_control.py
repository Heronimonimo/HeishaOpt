"""The compressor frequency of a Panasonic Aquarea in direct mode: its estimate, the hold target and the moves.

The heat pump changes its frequency only at its once-a-minute check, by the gap (water target − outlet) then; inside
the dead band (check_control: dead_down .. dead_up) it stays. heatpump/check_control.py aims at those checks.

  FreqEstimator  a scalar Kalman filter: each reading corrects the estimate. The reading alternates between two
                 neighbouring values (the real frequency is in between) and comes every ~5 s, so it is a noisy
                 measurement, not the truth. This replaces averaging (which lagged 10-15 s behind a fast change).
  hold_target    a whole-degree target inside the dead band.

The frequency state the coordinator keeps between readings is here too: HzAvg (30-s mean for diagnostics),
MoveLog (the moves, for evaluation), Pulse (timing of the step-down
targets), hz_for (the frequency for a heat output) and early_lead_s (the early start before a plan step).

Pure Python, no Home Assistant imports (tests/test_freqctl.py).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

from ..config import CFG
from ..models.house_model import Params, hz_at
from ..models.rounding import rnd

if TYPE_CHECKING:
    from .water_target import TargetSettings

_F = CFG["frequency"]
VAR_UNKNOWN = _F["var_unknown"]             # Hz²: variance of the estimate without a reading ...
VAR_RESET = _F["var_reset"]                 # ... and right after a reset to a reading
READING_SPREAD = _F["reading_spread"]       # Hz: the estimate stays within this of the limits
ONSET_VAR = _F["onset_var"]                 # Hz²: added when a step starts (the estimate follows the readings at once)
_CC = CFG["check_control"]                  # the one dead band: between these gaps the frequency does not change
# hold_target: the current target is kept inside the dead band, this far from its edges
HOLD_DOWN = _CC["dead_down"] - _F["hold_edge_down"]
HOLD_UP = _CC["dead_up"] - _F["hold_edge_up"]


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

    def reset(self, hz: float | None = None, now: float | None = None) -> None:
        self.x, self.p, self.t, self.t_meas = hz, (VAR_UNKNOWN if hz is None else VAR_RESET), now, None

    def predict(self, now: float, lo: float | None = None, hi: float | None = None) -> None:
        """Time passes without a reading: the same frequency (it only steps at the heat pump's checks), less sure."""
        if self.x is None or self.t is None:
            self.t = now
            return
        dt = max(0.0, now - self.t)
        self.t = now
        if dt <= 0:
            return
        if lo is not None:
            self.x = max(lo - READING_SPREAD, self.x)
        if hi is not None:
            self.x = min(hi + READING_SPREAD, self.x)
        self.p += self.q_per_s * dt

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


def hold_target(outlet: float, current: float | None, t_low: float, t_high: float) -> int:
    """A whole-degree target inside the dead band, away from its edges: the current target while it
    is between HOLD_DOWN below and HOLD_UP above the outlet, else the outlet rounded (gap within ±0.5)."""
    if current is not None and current == int(current) and t_low <= current <= t_high \
            and -HOLD_DOWN <= current - outlet <= HOLD_UP:
        return int(current)
    return int(min(t_high, max(t_low, math.floor(outlet + 0.5))))


# ---------------------------------------------------------------- frequency state kept by the coordinator
_T = CFG["target"]
# Hz: aim at a check when the frequency is further off than this (up: target.UP_BAND_MAX)
HZ_BAND = _T["hz_band"]
MOVE_KINDS = {"aimup", "aimdown", "await"}  # decision kinds of a move (heatpump/water_target.py has the others)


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
            a["overshoot"] = rnd(max(a["overshoot"], dev), "frequency_hz")
            if now - a["stop_ts"] >= self.AFTER_S or moving:
                self._finish()
        if moving and hz is not None:
            if self.cur is None or self.cur["dir"] != dirn:
                self.cur = {"start_ts": round(now), "dir": dirn, "hz_start": rnd(hz, "frequency_hz"),
                            "want": rnd(want, "frequency_hz") if want is not None else None,
                            "levels": [rnd(level, "ratio")],
                            "paused": False}
            else:
                if kind != "await" and level and rnd(level, "ratio") != self.cur["levels"][-1]:
                    self.cur["levels"].append(rnd(level, "ratio"))
                if want is not None:
                    self.cur["want"] = rnd(want, "frequency_hz")
        elif not moving and self.cur is not None:
            c = self.cur
            c.update(stop_ts=round(now), secs=round(now - c["start_ts"]),
                     hz_end=rnd(hz, "frequency_hz") if hz is not None else None,
                     overshoot=0.0)
            if c["want"] is None:
                c["want"] = rnd(hz, "frequency_hz") if hz is not None else 0.0
            self._finish()
            self.after, self.cur = c, None


def hz_for(q: float, t_out: float, p: Params, flow: float | None = None, rh: float | None = None) -> float:
    """Compressor frequency for q kW heat at this outlet and outdoor humidity (the heat pump's numbers in use,
    unitmap)."""
    return hz_at(p, q, t_out, flow, rh)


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
