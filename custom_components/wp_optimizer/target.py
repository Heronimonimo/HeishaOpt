"""Direct water target temperature (for SetZ1HeatRequestTemperature in direct mode).

Panasonic thermostat (service manual 14.1.2.1): the compressor stops when
outlet − target > 2 K for 3 minutes. So a target a little below the outlet keeps it
running at minimum frequency without stopping, and a target well above the outlet makes
it start.

  planned off                     → lowest target (it stops)
  planned on, compressor off      → outlet + start_boost (it starts)
  minimum-load step               → outlet − soft_below (it comes down to the minimum frequency and
                                    stays there: the soft start, only needed for minimum load)
  other steps                     → the planned flow; going down, at most step_down below the outlet
                                    while above the minimum frequency (it follows), and never more than
                                    soft_below below it at the minimum frequency (it would stop)
Values are whole °C, clamped to the allowed range. During defrost nothing changes.
Against jitter (the outlet reads in 0.25 K steps): the heat pump's current target is kept as the
hold while it is still safely below the outlet.

Stepping down (a target below the hold) is done from step_down_hz above the learned minimum
frequency (the reading alternates between two values at any level, so minimum 19 reads 19/20 and
21 Hz or more means above it). The hold alone, at most ~1.5 K below the outlet in whole degrees,
turns the heat pump down only slowly and leaves it above the minimum. A deeper target can be more
than 2 K below the outlet, so it is sent in pulses (Pulse): at most pulse_s, then rest_s at the
hold, then again: the 3-minute stop rule never completes.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass
class TargetSettings:
    start_boost: float = 5.0       # K above outlet to start
    soft_below: float = 1.5        # K below outlet while holding minimum frequency (< 2 K!)
    step_down: float = 3.0         # K below outlet at most while stepping down above the minimum frequency
    step_down_hz: float = 2.0      # step down below the hold from this far above the minimum frequency
    pulse_s: float = 120.0         # a step-down target at most this long ...
    rest_s: float = 60.0           # ... then this long at the hold
    minload_margin: float = 0.2    # kW: planned heat within this of Q_min is a minimum-load step
    t_low: float = 20.0            # lowest direct target (manual: 20 °C)
    t_high: float = 55.0           # highest direct target


@dataclass
class Live:
    outlet: float | None
    running: bool                  # compressor running
    freq: float | None
    min_freq: float | None         # learned lowest steady frequency
    defrost: bool
    current: float | None = None   # the heat pump's current target (to keep against jitter)
    deep_ok: bool = True           # a step-down target is allowed now (Pulse: not resting)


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


def _clamp(v: float, s: TargetSettings) -> int:
    return int(math.floor(min(s.t_high, max(s.t_low, v)) + 0.5))      # whole °C, half up


HOLD_KEEP = 1.75                   # K: the current target is kept as the hold up to this far below the outlet


def _hold(outlet: float, s: TargetSettings, current: float | None = None) -> int:
    """Whole-degree target just below the outlet: rounded up so the gap never exceeds
    soft_below (< 2 K, else the compressor stops), and always strictly below the outlet.
    The current target is kept while it is below the outlet and at most HOLD_KEEP (or soft_below)
    below it: outlet jitter of 0.25 K no longer flips the target."""
    if current is not None and current == int(current) and s.t_low <= current <= s.t_high \
            and 0 < outlet - current <= max(s.soft_below, HOLD_KEEP):
        return int(current)
    v = math.ceil(outlet - s.soft_below - 1e-9)
    if v >= outlet:
        v = math.ceil(outlet) - 1
    return int(min(s.t_high, max(s.t_low, v)))


def water_target(step: dict | None, qmin_now: float, live: Live, s: TargetSettings) -> tuple[int | None, str]:
    """(target °C or None to leave unchanged, reason)."""
    if step is None:
        return None, "no plan"
    if live.defrost:
        return None, "defrost (or defrost state unknown): leave the target unchanged"
    if live.outlet is None:
        return None, "outlet temperature unavailable"
    q, flow = step.get("q_set") or 0.0, step.get("flow")
    if q <= 0:
        return _clamp(s.t_low, s), "planned off"
    if not live.running:
        return _clamp(live.outlet + s.start_boost, s), "start: outlet + boost"
    hold = _hold(live.outlet, s, live.current)
    above = live.freq is not None and live.min_freq is not None and live.freq >= live.min_freq + s.step_down_hz
    low = step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin)
    want = flow if flow is not None else live.outlet
    deepest = int(math.ceil(live.outlet - s.step_down - 1e-9))
    if low:
        if above:
            # above the minimum frequency: a target below the hold (in pulses) brings it down to the minimum
            if not live.deep_ok:
                return hold, "minimum load: step-down pause at the hold"
            return max(int(s.t_low), deepest), "stepping down to minimum load"
        return hold, "minimum load: just below outlet"
    t = _clamp(want, s)
    if t >= hold:
        return t, f"planned flow {round(want, 1)}"
    if above:                                          # the heat pump turns down and follows the target
        if not live.deep_ok:
            return hold, f"step-down pause at the hold (planned flow {round(want, 1)})"
        return max(t, deepest), f"stepping down to planned flow {round(want, 1)}"
    return hold, f"at minimum frequency: just below outlet (planned flow {round(want, 1)})"


def planned_target(step: dict, qmin_now: float, s: TargetSettings) -> int:
    """Expected target for a future plan step, assuming the outlet sits at the planned flow."""
    q, flow = step.get("q_set") or 0.0, step.get("flow")
    if q <= 0 or flow is None:
        return _clamp(s.t_low, s)
    if step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin):
        return _hold(flow, s)
    return _clamp(flow, s)
