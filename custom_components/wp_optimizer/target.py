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
Against jitter (the outlet reads in 0.25 K steps, the frequency in 1 Hz): the heat pump's current
target is kept as the hold while it is still safely below the outlet, and stepping down, once
started, continues down to 1 Hz less above the minimum frequency.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass
class TargetSettings:
    start_boost: float = 5.0       # K above outlet to start
    soft_below: float = 1.5        # K below outlet while holding minimum frequency (< 2 K!)
    step_down: float = 3.0         # K below outlet at most while stepping down above the minimum frequency
    freq_tol: float = 2.0          # Hz above the minimum frequency that counts as "reached"
    step_down_hz: float = 5.0      # step down more than the hold only this far above the minimum frequency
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


def _clamp(v: float, s: TargetSettings) -> int:
    return int(math.floor(min(s.t_high, max(s.t_low, v)) + 0.5))      # whole °C, half up


HOLD_KEEP = 1.75                   # K: the current target is kept as the hold up to this far below the outlet


def _hold(outlet: float, s: TargetSettings, current: float | None = None) -> int:
    """Whole-degree target just below the outlet: rounded up so the gap never exceeds
    soft_below (< 2 K, else the compressor stops), and always strictly below the outlet.
    The current target is kept while it is below the outlet and at most HOLD_KEEP (or soft_below)
    below it: outlet jitter of 0.25 K no longer flips the target (30 Nov 11:26: 31↔32)."""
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
    above = live.freq is not None and live.min_freq is not None and live.freq > live.min_freq + s.freq_tol
    low = step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin)
    want = flow if flow is not None else live.outlet
    # a deeper target than the hold only well above the minimum: near it the heat pump cannot follow
    # and stops after 3 min more than 2 K below the outlet (30 Nov 06:50: 33 at outlet 35.25, 22 Hz)
    # once stepping down (the current target below the hold) it goes on to 1 Hz lower: a frequency
    # reading flipping 24↔25 no longer flips the target (30 Nov 11:01: 33↔34)
    stepping = live.current is not None and live.current < hold
    above = above and live.freq > live.min_freq + s.step_down_hz - (1 if stepping else 0)
    if low:
        if above and want < live.outlet - s.soft_below:
            # still above the minimum frequency: a deeper target brings it down faster
            t = max(_clamp(want, s), int(math.ceil(live.outlet - s.step_down - 1e-9)))
            return min(t, hold), f"stepping down to minimum load (planned flow {round(want, 1)})"
        return hold, "minimum load: just below outlet"
    t = _clamp(want, s)
    if t >= hold:
        return t, f"planned flow {round(want, 1)}"
    if above:                                          # the heat pump turns down and follows the target
        return max(t, int(math.ceil(live.outlet - s.step_down - 1e-9))), f"stepping down to planned flow {round(want, 1)}"
    return hold, f"at minimum frequency: just below outlet (planned flow {round(want, 1)})"


def planned_target(step: dict, qmin_now: float, s: TargetSettings) -> int:
    """Expected target for a future plan step, assuming the outlet sits at the planned flow."""
    q, flow = step.get("q_set") or 0.0, step.get("flow")
    if q <= 0 or flow is None:
        return _clamp(s.t_low, s)
    if step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin):
        return _hold(flow, s)
    return _clamp(flow, s)
