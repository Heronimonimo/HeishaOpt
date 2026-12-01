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

Control by frequency (control = "frequency"), for steps above minimum load: the Panasonic keeps its
compressor frequency while the target is within about 1 K of the outlet and changes it quickly
outside that dead band (measured: +3.5 Hz/min at +2 K, -4 Hz/min at -2 K). So the planned heat is
turned into a frequency (hz_want) and the target steers to it:
  more than hz_band too low   → outlet + rise_k            (it speeds up)
  more than hz_band too high  → the step-down pulses       (it slows down)
  otherwise                   → the outlet, whole degrees  (it stays; the current target is kept
                                                            while within hold_band of the outlet)
Starting to move is decided on the mean over the last minute (HzAvg): the reading alternates
between two neighbouring values every 5-20 s (half the time each), so a single reading is up to
0.5 Hz off. Once moving, it keeps going until the mean over the last 20 s (freq_short: 4 readings,
lags ~10 s) is within hz_stop of the wanted frequency: it lands within about 1 Hz, not 2.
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
    control: str = "water_temperature"   # or "frequency"
    hz_band: float = 2.0           # Hz: frequency control starts moving when the 1-minute mean is further off than this
    hz_stop: float = 1.0           # Hz: ... and stops when the 20-second mean is within this
    rise_k: float = 2.0            # K above the outlet to speed up
    hold_band: float = 1.0         # K: the current target is kept as the hold while within this of the outlet


@dataclass
class Live:
    outlet: float | None
    running: bool                  # compressor running
    freq: float | None
    min_freq: float | None         # learned lowest steady frequency
    defrost: bool
    current: float | None = None   # the heat pump's current target (to keep against jitter)
    deep_ok: bool = True           # a step-down target is allowed now (Pulse: not resting)
    hz_want: float | None = None   # frequency control: wanted compressor frequency
    hz_cap: float | None = None    # frequency limit from the heat pump's outdoor reading
    freq_short: float | None = None  # mean frequency over the last 20 s (to stop moving)
    moving: str | None = None      # frequency control: "up" or "down" while moving to the wanted frequency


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
    """Slow correction of the planned heat per Hz: measured heat / modelled heat at the running frequency,
    smoothed with a time constant of tau_s, in steady running only. Frequency control divides the
    wanted frequency by it (it delivers 8 % too much → an 8 % lower frequency)."""

    def __init__(self, value: float = 1.0, tau_s: float = 1800.0, lo: float = 0.8, hi: float = 1.25) -> None:
        self.value, self.tau_s, self.lo, self.hi = value, tau_s, lo, hi
        self.last: float | None = None

    def sample(self, now: float, measured_kw: float | None, model_kw: float | None) -> None:
        if measured_kw is None or not model_kw or model_kw <= 0.5:
            self.last = None
            return
        dt = 0.0 if self.last is None else min(300.0, max(0.0, now - self.last))
        self.last = now
        if dt <= 0:
            return
        a = dt / self.tau_s
        r = min(self.hi, max(self.lo, measured_kw / model_kw))
        self.value = min(self.hi, max(self.lo, self.value + a * (r - self.value)))

    def pause(self) -> None:
        self.last = None


def hz_for(q: float, t_out: float, hz_kw0: float, hz_kw1: float, corr: float = 1.0) -> float:
    """Compressor frequency for q kW heat (the fitted heat per Hz, corrected)."""
    return q / max(0.03, (hz_kw0 + hz_kw1 * t_out) * max(0.5, corr))


DEEP_PREFIXES = ("stepping down", "lowering to")

RISE_HZ_MIN = 3.5                  # measured: about +3.5 Hz/min at 2 K above the outlet
FALL_HZ_MIN = 2.7                  # measured: about -4 Hz/min while lowering, 2 of every 3 minutes (pulses)
EARLY_MAX_S = 180.0                # start a change at most this long before the quarter hour


def early_lead_s(hz_now: float | None, hz_next: float | None, band: float = 2.0) -> float:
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
    if s.control == "frequency" and live.hz_want is not None and live.freq is not None:
        return _by_frequency(live, s, hold, deepest)
    t = _clamp(want, s)
    if t >= hold:
        return t, f"planned flow {round(want, 1)}"
    if above:                                          # the heat pump turns down and follows the target
        if not live.deep_ok:
            return hold, f"step-down pause at the hold (planned flow {round(want, 1)})"
        return max(t, deepest), f"stepping down to planned flow {round(want, 1)}"
    return hold, f"at minimum frequency: just below outlet (planned flow {round(want, 1)})"


def _by_frequency(live: Live, s: TargetSettings, hold: int, deepest: int) -> tuple[int, str]:
    want, hz, cap = live.hz_want, live.freq, live.hz_cap
    if cap is not None:
        want = min(want, cap)
    if live.min_freq is not None:
        want = max(want, live.min_freq)
    w = f"{want:.0f} Hz"
    hs = live.freq_short if live.freq_short is not None else hz
    up = (hs < want - s.hz_stop) if live.moving == "up" else (hz < want - s.hz_band)
    down = (hs > want + s.hz_stop) if live.moving == "down" else (hz > want + s.hz_band)
    if up and (cap is None or hs < cap - 1):
        return _clamp(live.outlet + s.rise_k, s), f"rising to {w}"
    if down:
        if not live.deep_ok:
            return hold, f"pause at the hold (lowering to {w})"
        return max(int(s.t_low), deepest), f"lowering to {w}"
    cur = live.current
    if cur is not None and cur == int(cur) and abs(live.outlet - cur) <= s.hold_band and s.t_low <= cur <= s.t_high:
        return int(cur), f"holding {w}"
    return _clamp(live.outlet, s), f"holding {w}"


def planned_target(step: dict, qmin_now: float, s: TargetSettings) -> int:
    """Expected target for a future plan step, assuming the outlet sits at the planned flow."""
    q, flow = step.get("q_set") or 0.0, step.get("flow")
    if q <= 0 or flow is None:
        return _clamp(s.t_low, s)
    if step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin):
        return _hold(flow, s)
    return _clamp(flow, s)
