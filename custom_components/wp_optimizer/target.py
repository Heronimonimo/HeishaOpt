"""Direct water target temperature (for SetZ1HeatRequestTemperature in direct mode).

Panasonic thermostat (service manual 14.1.2.1): the compressor stops when
outlet − target > 2 K for 3 minutes. So a target a little below the outlet keeps it
running at minimum frequency without stopping, and a target well above the outlet makes
it start. This is the soft start from the Node-RED flow:

  planned off                     → lowest target (it stops)
  planned on, compressor off      → outlet + start_boost (it starts)
  minimum-load step               → outlet − soft_below (stays at minimum frequency)
  after a start, until the frequency has come down to the minimum (or a timeout)
                                  → outlet − soft_below (no high-Hz start burst)
  then                            → ramp from there to the planned flow at ramp K/min
Values are whole °C, clamped to the allowed range. During defrost nothing changes.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass
class TargetSettings:
    start_boost: float = 5.0       # K above outlet to start
    soft_below: float = 1.5        # K below outlet while holding minimum frequency (< 2 K!)
    step_down: float = 3.0         # K below outlet at most while stepping down above the minimum frequency
    soft_max_min: float = 30.0     # end the soft start after this many minutes anyway
    freq_tol: float = 2.0          # Hz above the minimum frequency that counts as "reached"
    ramp: float = 0.5              # K per minute towards the planned flow after the soft start
    minload_margin: float = 0.2    # kW: planned heat within this of Q_min is a minimum-load step
    t_low: float = 20.0            # lowest direct target (manual: 20 °C)
    t_high: float = 55.0           # highest direct target


@dataclass
class Live:
    outlet: float | None
    running: bool                  # compressor running
    freq: float | None
    min_freq: float | None         # learned lowest steady frequency
    minutes_since_start: float | None
    soft_done_at_min: float | None  # minutes since start at which the soft start ended (None = not yet)
    defrost: bool


def _clamp(v: float, s: TargetSettings) -> int:
    return int(math.floor(min(s.t_high, max(s.t_low, v)) + 0.5))      # whole °C, half up


def _hold(outlet: float, s: TargetSettings) -> int:
    """Whole-degree target just below the outlet: rounded up so the gap never exceeds
    soft_below (< 2 K, else the compressor stops), and always strictly below the outlet."""
    v = math.ceil(outlet - s.soft_below - 1e-9)
    if v >= outlet:
        v = math.ceil(outlet) - 1
    return int(min(s.t_high, max(s.t_low, v)))


def soft_start_finished(live: Live, s: TargetSettings) -> bool:
    if live.minutes_since_start is None:
        return True
    if live.minutes_since_start >= s.soft_max_min:
        return True
    return (live.min_freq is not None and live.freq is not None and live.minutes_since_start > 1
            and live.freq <= live.min_freq + s.freq_tol)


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
    hold = _hold(live.outlet, s)
    above = live.freq is not None and live.min_freq is not None and live.freq > live.min_freq + s.freq_tol
    low = step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin)
    if above and flow is not None and flow < live.outlet - s.soft_below:
        # stepping down above the minimum frequency: the heat pump turns down and follows the target;
        # the 2 K stop rule only bites at the minimum frequency
        floor_ = math.ceil(live.outlet - s.step_down - 1e-9)
        t = max(_clamp(flow, s), int(floor_))
        if low:
            return min(t, hold), f"stepping down to minimum load (planned flow {round(flow, 1)})"
        if live.soft_done_at_min is not None:
            return min(t, hold), f"stepping down to planned flow {round(flow, 1)}"
    if low:
        return hold, "minimum load: just below outlet"
    if live.soft_done_at_min is None:
        return hold, "soft start: holding until minimum frequency"
    want = flow if flow is not None else live.outlet
    if above:                                          # modulating above the minimum: straight to the plan
        return max(_clamp(want, s), hold), "planned flow (above minimum frequency)"
    since = max(0.0, (live.minutes_since_start or 0.0) - live.soft_done_at_min)
    ramped = hold + s.ramp * since
    if ramped < want:
        return int(math.floor(ramped)), f"ramping to planned flow {round(want, 1)}"
    return _clamp(want, s), "planned flow"


def planned_target(step: dict, qmin_now: float, s: TargetSettings) -> int:
    """Expected target for a future plan step, assuming the outlet sits at the planned flow."""
    q, flow = step.get("q_set") or 0.0, step.get("flow")
    if q <= 0 or flow is None:
        return _clamp(s.t_low, s)
    if step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin):
        return _hold(flow, s)
    return _clamp(flow, s)
