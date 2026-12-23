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

Stepping down (a target below the hold) is done from step_down_hz above the Model's minimum
frequency (the reading alternates between two values at any level, so minimum 19 reads 19/20 and
21 Hz or more means above it). The hold alone, at most ~1.5 K below the outlet in whole degrees,
turns the heat pump down only slowly and leaves it above the minimum. A deeper target can be more
than 2 K below the outlet, so it is sent in pulses (Pulse): at most pulse_s, then rest_s at the
hold, then again: the 3-minute stop rule never completes.

Control by frequency (control = "frequency"), for steps above minimum load: the planned heat is
turned into a compressor frequency (hz_want, from the heat per Hz of the unit map, model.hz_at) and
the target steers to it. The Panasonic looks at the gap
(target − outlet) once a minute, at a fixed moment (the check), and changes its frequency in a step
that depends on the gap (docs/panasonic-direct-mode.md). heatpump/check_control.py does the steering:
  within the band of hz_want      → hold: the target stays inside the dead band (about −1.25 … +1 K
                                    of the outlet), so nothing changes at the next check
  too low or too high             → one aimed target from 14 s before a check until 12 s after it,
                                    the whole degree whose expected step comes closest to the
                                    frequency still to go (never +4 K, which takes the fast route and
                                    restarts the check clock), then back inside the dead band
The check moment is learned from the heat pump's own steps; until it is known, an aim is kept until
a step shows. A target below the outlet lasts under 30 s, so the 3-minute stop rule never completes.

The frequency used is a Kalman estimate (frequency_control.FreqEstimator): the reading alternates between two
neighbouring values, so a single reading is up to 0.5 Hz off.

Each decision has a kind (Decision.kind); the caller keeps the previous kind and push level
(Live.prev_kind, Live.move_level), so a move or a pulse is never lost when a change is postponed.
The frequency state the caller keeps (HzAvg, MoveLog, Pulse, hz_for, early_lead_s) is in
heatpump/frequency_control.py.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .check_control import CheckClock, control as check_control
from ..config import CFG, setting_default
from .frequency_control import HZ_BAND, FreqEstimator, Model, hold_target
from ..models.rounding import rnd


DIRECT_MIN_C = 20.0                    # °C: the lowest direct water target the heat pump takes (SET5: 20 °C to its maximum)
_T = CFG["target"]
UP_BAND_MAX = _T["up_band_max"]        # Hz: the band to aim at a check (HZ_BAND, heatpump/frequency_control.py) going up at most this
MIN_AIM_HZ = _T["min_aim_hz"]          # minimum load aims this far above the Model's minimum frequency
STEPDOWN_END_HZ = _T["stepdown_end_hz"]  # a step-down in progress goes on until within this of the minimum
CMD_DELAY_S = _T["cmd_delay_s"]        # the command delay: the frequency is projected this far ahead


@dataclass
class TargetSettings:
    # the coordinator fills the first five, t_low and control from the setting entities (their defaults here);
    # the rest: settings.yaml, target
    start_boost: float = float(setting_default("start_boost"))        # K above outlet to start
    soft_below: float = float(setting_default("soft_below"))          # K below outlet while holding minimum frequency (< 2 K!)
    step_down: float = float(setting_default("step_down"))            # K below outlet at most while stepping down above the minimum frequency
    step_down_hz: float = _T["step_down_hz"]   # step down below the hold from this far above the minimum frequency
    pulse_s: float = _T["pulse_s"]             # a step-down target at most this long ...
    rest_s: float = _T["rest_s"]               # ... then this long at the hold
    minload_margin: float = float(setting_default("minload_margin"))  # kW: planned heat within this of Q_min is a minimum-load step
    t_low: float = float(setting_default("target_low"))               # lowest direct target (manual: 20 °C)
    t_high: float = _T["t_high"]               # highest direct target
    control: str = "water_temperature"   # or "frequency"
    hz_band: float = HZ_BAND                   # Hz: aim at a check when the frequency is further off than this (up: at most 1.5)


@dataclass
class Live:
    outlet: float | None
    running: bool                  # compressor running
    freq: float | None
    min_freq: float | None         # the Model's minimum stable frequency (the shipped table)
    defrost: bool
    current: float | None = None   # the heat pump's current target (to keep against jitter)
    deep_ok: bool = True           # a step-down target is allowed now (Pulse: not resting)
    hz_want: float | None = None   # frequency control: wanted compressor frequency
    hz_cap: float | None = None    # frequency limit from the heat pump's outdoor reading
    freq_rate: float | None = None # Hz/min, change of the 30-s mean (to stop a move in time)
    prev_kind: str | None = None   # kind of the previous decision (a move or pulse in progress)
    move_level: float = 0.0        # push of the move in progress (K)
    model: Model | None = None     # frequency control: the identified model of the heat pump's controller
    sent: float | None = None      # the last target sent (the heat pump reports it back only after a delay)
    kind_age: float = 0.0          # seconds since the previous decision's kind began
    est: FreqEstimator | None = None   # ... and the frequency estimate (freq is its value)
    clock: CheckClock | None = None    # frequency control: when the heat pump checks its gap next (and the aim in progress)
    now: float = 0.0                   # time of this decision (epoch s)
    outlet_lo: float | None = None     # lowest / highest outlet reading of the last minute (it jumps by
    outlet_hi: float | None = None     # 0.25-0.5 K at low load; the heat pump may see any of them at its check)
    since: float | None = None         # minutes since the compressor started (None: not known)
    outlet_rate: float | None = None   # K/min, the outlet's rise over the last minute (None: not known yet)
    ramp_done: bool = False            # the start ramp has ended (stays so until the next start)
    fresh: bool = False                # just after the integration started (live.START_WAIT_S): a reading may still be missing


@dataclass
class Decision:
    value: int | None              # target °C, or None: leave unchanged
    reason: str
    kind: str                      # see KINDS
    level: float = 0.0             # push in K (moves)


# kinds: none (no change), off, start, minhold, stepdown, minpause (minimum load), flow, flowstep,
# flowpause, atmin (water temperature control), aimup, aimdown (an aimed target at a check), await
# (between two checks of a move), fhold (frequency control), testgap, testdeep, testpause (test mode)
# MOVE_KINDS (aimup, aimdown, await) is in heatpump/frequency_control.py, with the move log that needs it
DEEP_KINDS = {"stepdown", "flowstep", "testdeep"}          # targets below the hold: timed as pulses
HOLD_KINDS = {"minhold", "flow", "atmin", "fhold"}     # steady: small refinements may wait a minute


def _clamp(v: float, s: TargetSettings) -> int:
    return int(math.floor(min(s.t_high, max(s.t_low, v)) + 0.5))      # whole °C, half up


HOLD_KEEP = _T["hold_keep"]        # K: the current target is kept as the hold up to this far below the outlet
MIN_HOLD_UP_K = _T["min_hold_up_k"]   # K: at minimum load the hold is kept until the outlet is this far below it
WARMUP_MIN_TARGET = _T["warmup_min_target"]  # °C: after a start the target is at least this ...
WARMUP_RESET_K = _T["warmup_reset_k"]    # K: a start / warm-up target is re-set only when the outlet is this far above it
START_KEEP_K = _T["start_keep_k"]        # K: a start target stays while outlet + boost moves at most this
WARMUP_MAX_MIN = _T["warmup_max_min"]        # ... for this long (minutes): a cold loop warms up first
START_RAMP_MIN = _T["start_ramp_min"]        # minutes after a start: the target follows the rising outlet ...
START_RAMP_MIN_MIN = _T["start_ramp_min_min"]  # ... at least this long ...
START_RAMP_RISE = _T["start_ramp_rise"]      # ... and after that while the outlet rises at least this fast (K/min)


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


def _min_hold(outlet: float, s: TargetSettings, current: float | None, lo: float | None, hi: float | None) -> int:
    """The hold at minimum load (frequency control): any gap from −HOLD_KEEP to +MIN_HOLD_UP_K leaves the minimum
    frequency as it is (the dead band is −1.25 .. +1.0 K; below it the heat pump only tries to go lower), so the current
    target is kept over that whole range, judged by the highest and lowest outlet of the last minute. A new hold goes
    HOLD_KEEP below the highest outlet: the most room for a falling outlet (one write per ~2 K, not per 1 K). Not to
    STOP_GAP: a hold stays for hours, and an outlet a little above its 0.25 K reading for 3 minutes stopped the
    compressor in the simulation."""
    lo_ = outlet if lo is None else min(lo, outlet)
    hi_ = outlet if hi is None else max(hi, outlet)
    if current is not None and current == int(current) and s.t_low <= current <= s.t_high \
            and current - lo_ <= MIN_HOLD_UP_K and hi_ - current <= HOLD_KEEP:
        return int(current)
    v = math.ceil(hi_ - HOLD_KEEP - 1e-9)
    if v >= outlet:
        v = math.ceil(outlet) - 1
    return int(min(s.t_high, max(s.t_low, v)))


def water_target(step: dict | None, qmin_now: float, live: Live, s: TargetSettings) -> tuple[int | None, str]:
    """(target °C or None to leave unchanged, reason)."""
    d = decide(step, qmin_now, live, s)
    return d.value, d.reason


def _proj(live: Live) -> float:
    """The frequency 10 s ahead (the command delay) at its current rate of change."""
    return live.freq + (live.freq_rate or 0.0) * CMD_DELAY_S / 60.0


def ramp_ended(live: Live) -> bool:
    """The start ramp is over: past its minimum length and the outlet no longer rising fast. The caller latches it
    (Live.ramp_done): the outlet reads in 0.25-0.5 K steps, and a single step brought the ramp back (4 Dec 09:04-09:06),
    each time interrupting the push down to minimum load."""
    return live.since is not None and live.since >= START_RAMP_MIN_MIN and live.outlet_rate is not None \
        and live.outlet_rate < START_RAMP_RISE


def decide(step: dict | None, qmin_now: float, live: Live, s: TargetSettings) -> Decision:
    d = _warmup(step, qmin_now, live, s)
    if (d.kind == "warmup" and live.prev_kind in ("warmup", "start") and live.current is not None
            and live.outlet is not None and d.value is not None and live.current >= _clamp(WARMUP_MIN_TARGET, s)
            and live.outlet - live.current <= WARMUP_RESET_K and live.current <= _clamp(live.outlet + s.start_boost, s)):
        # write reduction (step 7): the start / warm-up target stays until the outlet is more than WARMUP_RESET_K
        # above it (it used to follow the outlet's hold during the ramp: a write every 15-30 s)
        return Decision(live.current, f"{d.reason}; kept: the outlet within {WARMUP_RESET_K:g} K of it", "warmup")
    return d


def _warmup(step: dict | None, qmin_now: float, live: Live, s: TargetSettings) -> Decision:
    d = _decide(step, qmin_now, live, s)
    ramp = live.since is not None and live.since < START_RAMP_MIN and not live.ramp_done and not ramp_ended(live)
    if (live.running and ramp and d.value is not None and d.kind not in ("off", "none") and live.outlet is not None):
        # the heat pump's own start ramp: it ignores a lower target until the ramp ends, but the outlet rises
        # ~4 K a minute, and 5 K above the target it stops (4 Dec 08:00, 08:04: after 55 s). Keep the target at
        # the hold of the current outlet (at most soft_below under it); the frequency control resumes after.
        floor = max(_hold(live.outlet, s), _clamp(WARMUP_MIN_TARGET, s))
        if d.value < floor:
            return Decision(floor, f"start ramp: at the outlet's hold ({d.reason}: {d.value})", "warmup")
    if (live.running and live.since is not None and live.since < WARMUP_MAX_MIN and d.value is not None
            and d.kind not in ("off", "none") and d.value < WARMUP_MIN_TARGET):
        # a cold loop (the heat pump and its pump were stopped): a target below the outlet during the start
        # ramp stopped the compressor (3 Dec: outlet 23-25 °C, aimed 21 °C, stopped after a minute, three times)
        return Decision(_clamp(WARMUP_MIN_TARGET, s), f"warm-up after a start: at least {WARMUP_MIN_TARGET:g} °C "
                                                      f"({d.reason}: {d.value})", "warmup")
    return d


def _decide(step: dict | None, qmin_now: float, live: Live, s: TargetSettings) -> Decision:
    if step is None:
        return Decision(None, "no plan", "none")
    if live.defrost:
        return Decision(None, "defrost (or defrost state unknown): leave the target unchanged", "none")
    if live.outlet is None:
        return Decision(None, "outlet temperature unavailable", "none")
    q, flow = step.get("q_set") or 0.0, step.get("flow")
    if q <= 0:
        return Decision(_clamp(s.t_low, s), "planned off", "off")
    if not live.running:
        v = _clamp(live.outlet + s.start_boost, s)
        if live.prev_kind == "start" and live.current is not None and abs(live.current - v) <= START_KEEP_K:
            # write reduction (step 7): the start target stays while the outlet moves at most START_KEEP_K
            return Decision(live.current, f"start: outlet + boost (kept within {START_KEEP_K:g} K)", "start")
        return Decision(v, "start: outlet + boost", "start")
    hold = _hold(live.outlet, s, live.current)
    above = False
    if live.freq is not None and live.min_freq is not None:
        if live.prev_kind in ("stepdown", "minpause", "flowstep", "flowpause"):
            above = _proj(live) > live.min_freq + STEPDOWN_END_HZ  # going on until about the minimum
        else:
            above = live.freq >= live.min_freq + s.step_down_hz   # 21+ Hz at minimum 19 (reads 19/20)
    low = step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin)
    want = flow if flow is not None else live.outlet
    deepest = int(math.ceil(live.outlet - s.step_down - 1e-9))
    if s.control == "frequency" and live.fresh and (live.freq is None or (not low and live.hz_want is None)):
        # just after a start the frequency reading (or the plan's frequency) can be missing for a moment; the flow
        # steering below then wrote its own target between two frequency holds (a 5H on b23: 30, 33, 30 in 3 s)
        return Decision(None, "just started: waiting for the frequency, the target stays", "none")
    if s.control == "frequency" and live.freq is not None:
        if live.model is None:
            live.model = Model()                       # the identified defaults
        if low and live.min_freq is not None:
            return _by_checks(live, s, live.min_freq + MIN_AIM_HZ, hold, minimum=True)
        if not low and live.hz_want is not None:
            return _by_checks(live, s, live.hz_want, hold)
    if low:
        if above:
            # above the minimum frequency: a target below the hold (in pulses) brings it down to the minimum
            if not live.deep_ok:
                return Decision(hold, "minimum load: step-down pause at the hold", "minpause")
            return Decision(max(int(s.t_low), deepest), "stepping down to minimum load", "stepdown")
        return Decision(hold, "minimum load: just below outlet", "minhold")
    t = _clamp(want, s)
    if t >= hold:
        return Decision(t, f"planned flow {rnd(want, "temperature")}", "flow")
    if above:                                          # the heat pump turns down and follows the target
        if not live.deep_ok:
            return Decision(hold, f"step-down pause at the hold (planned flow {rnd(want, "temperature")})", "flowpause")
        return Decision(max(t, deepest), f"stepping down to planned flow {rnd(want, "temperature")}", "flowstep")
    return Decision(hold, f"at minimum frequency: just below outlet (planned flow {rnd(want, "temperature")})", "atmin")


def _by_checks(live: Live, s: TargetSettings, want: float, hold: int, minimum: bool = False) -> Decision:
    """Frequency control aimed at the heat pump's once-a-minute check (check_control): inside the dead
    band between checks, one aimed target around each check while the frequency is off."""
    m, cap, x, o = live.model, live.hz_cap, live.freq, live.outlet
    if cap is not None:
        want = min(want, cap)
    if live.min_freq is not None:
        want = max(want, live.min_freq + (MIN_AIM_HZ if minimum else 0.0))
    cur = live.sent if live.sent is not None else live.current
    cur = cur if cur is not None and cur == int(cur) else None
    steady = _min_hold(o, s, cur, live.outlet_lo, live.outlet_hi) if minimum else hold_target(o, cur, m, s.t_low, s.t_high)
    clock = live.clock if live.clock is not None else CheckClock()
    st = check_control(clock, live.now, x, want, o, steady, s.t_low, s.t_high, cap=cap, floor=live.min_freq,
                       up_band=min(UP_BAND_MAX, s.hz_band), down_band=s.hz_band, label="minimum" if minimum else "",
                       lo=live.outlet_lo, hi=live.outlet_hi, sent=cur)
    if st.kind == "hold":
        if minimum:
            return Decision(steady, "minimum load: just below outlet", "minhold")
        return Decision(steady, st.reason, "fhold")
    kind = st.kind if st.kind == "await" else ("aimup" if st.value > o else "aimdown")
    return Decision(st.value, st.reason, kind, st.level)


def as_sent(step: dict | None, water_offset: float) -> dict | None:
    """A plan step as the heat pump reads it: the plan's water is true, the heat pump holds its target by its raw
    reading, so the flow is raised by the water sensors' offset (measured_history.WaterCal). The one place of this
    rule: the live decision and the plan's expected targets both use it."""
    if step is None or not water_offset or step.get("flow") is None:
        return step
    return {**step, "flow": step["flow"] + water_offset}


def planned_target(step: dict, qmin_now: float, s: TargetSettings) -> int:
    """Expected target for a future plan step, assuming the outlet sits at the planned flow."""
    q, flow = step.get("q_set") or 0.0, step.get("flow")
    if q <= 0 or flow is None:
        return _clamp(s.t_low, s)
    if step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin):
        return _hold(flow, s)
    return _clamp(flow, s)
