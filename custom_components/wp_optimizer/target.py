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
compressor frequency while the target is within about 1 K of the outlet and changes it outside that
dead band, much faster for a bigger gap (measured, 22-30 Hz: +0.9 Hz/min at +1.5 K, +3.5 at +2 K,
+13 at +4 K; above 30 Hz far weaker: +0.5 at +2 K, +2.5 at +4 K). So the planned heat is turned into
a frequency (hz_want) and the target steers to it:
  more than hz_band too low   → outlet + a push that grows with the distance still to go (2..5 K,
                                one step more above 30 Hz) and steps down as it gets closer
  more than hz_band too high  → the step-down pulses, 2 or 3 K below the outlet
  otherwise                   → the outlet, whole degrees (it stays; the current target is kept
                                while within hold_band of the outlet)
Within a move the target only changes when the push level changes (a few times per move), not
with every outlet reading. A move stops once the frequency, projected 30 s ahead with its current
rate of change (the heat pump coasts on after a fast climb, and the mean lags), is within hz_stop.

All decisions use the mean frequency over the last 30 s (6 readings): the reading alternates
between two neighbouring values every 5-20 s, so a single reading is up to 0.5 Hz off; starting a
move needs more than 2 Hz, stopping within 1 Hz, so the alternation cannot start or stop a move.
Each decision has a kind (Decision.kind); the caller keeps the previous kind and push level
(Live.prev_kind, Live.move_level), so a move or a pulse is never lost when a change is postponed.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .freqctl import FreqEstimator, Model, hold_target, plan_down, plan_up, should_stop, time_to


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
    hz_band: float = 2.0           # Hz: start moving when the 30-s mean is further off than this
    hz_stop: float = 1.0           # Hz: ... and stop when (projected 30 s ahead) within this
    trim_band: float = 1.2         # Hz: after a minute holding, a remaining error beyond this is fine-tuned
    push_max: float = 5.0          # K: the strongest push above the outlet
    down_max: float = 3.75         # K: a lowering pulse at most this far below the outlet (whole degrees)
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
    freq_rate: float | None = None # Hz/min, change of the 30-s mean (to stop a move in time)
    prev_kind: str | None = None   # kind of the previous decision (a move or pulse in progress)
    move_level: float = 0.0        # push of the move in progress (K)
    model: Model | None = None     # frequency control: the identified model of the heat pump's controller
    sent: float | None = None      # the last target sent (the heat pump reports it back only after a delay)
    kind_age: float = 0.0          # seconds since the previous decision's kind began
    est: FreqEstimator | None = None   # ... and the frequency estimate (freq is its value)


@dataclass
class Decision:
    value: int | None              # target °C, or None: leave unchanged
    reason: str
    kind: str                      # see KINDS
    level: float = 0.0             # push in K (moves)


# kinds: none (no change), off, start, minhold, stepdown, minpause (minimum load), flow, flowstep,
# flowpause, atmin (water temperature control), up, down, pause, fhold (frequency control)
DEEP_KINDS = {"stepdown", "flowstep", "down", "testdeep"}          # targets below the hold: timed as pulses
HOLD_KINDS = {"minhold", "flow", "atmin", "fhold"}     # steady: small refinements may wait a minute
STEADY_KINDS = {"minhold", "flow", "fhold"}            # for learning the heat per Hz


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


class MoveLog:
    """Frequency-control moves for evaluation: start and end frequency, wanted frequency, duration,
    push levels used, and the overshoot (beyond the wanted frequency, in the direction of the move)
    in the minute after the move stopped."""

    AFTER_S = 60.0

    def __init__(self, keep: int = 50, done: list | None = None) -> None:
        self.keep, self.cur, self.after = keep, None, None
        self.finished: dict | None = None          # the move just completed (with its overshoot): for learning
        self.done: list[dict] = list(done or [])[-keep:]

    def _finish(self) -> None:
        if self.after is not None:
            self.done = (self.done + [self.after])[-self.keep:]
            self.finished, self.after = self.after, None

    def update(self, now: float, kind: str, level: float, hz: float | None, want: float | None) -> None:
        moving = kind in ("up", "down", "pause")
        dirn = "up" if kind == "up" else "down" if moving else None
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
                            "paused": kind == "pause"}
            else:
                if kind == "pause":
                    self.cur["paused"] = True
                elif level and round(level, 2) != self.cur["levels"][-1]:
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


class HzCorrectionBands:
    """The heat-per-Hz correction per frequency range: the heat pump's heat per Hz is not the same
    at every speed (measured this season: as modelled around 19-21 Hz, 3-5 % less above 30 Hz), so
    a correction learned at 47 Hz must not shift the wanted frequency at 20 Hz. One HzCorrection
    per band centre; between the centres the value is interpolated; a sample updates the nearest
    band (and the neighbour in proportion, so the boundaries do not jump)."""

    CENTRES = (22.0, 31.0, 42.0)

    def __init__(self, values=None) -> None:
        vals = list(values) if isinstance(values, (list, tuple)) and len(values) == len(self.CENTRES) else [1.0] * len(self.CENTRES)
        self.bands = [HzCorrection(float(v)) for v in vals]

    @property
    def values(self) -> list[float]:
        return [round(b.value, 3) for b in self.bands]

    def _weights(self, hz: float) -> list[float]:
        c = self.CENTRES
        if hz <= c[0]:
            return [1.0] + [0.0] * (len(c) - 1)
        if hz >= c[-1]:
            return [0.0] * (len(c) - 1) + [1.0]
        w = [0.0] * len(c)
        for i in range(len(c) - 1):
            if c[i] <= hz <= c[i + 1]:
                f = (hz - c[i]) / (c[i + 1] - c[i])
                w[i], w[i + 1] = 1 - f, f
        return w

    def at(self, hz: float | None) -> float:
        if hz is None:
            return 1.0
        return sum(w * b.value for w, b in zip(self._weights(hz), self.bands))

    def sample(self, now: float, measured_kw: float | None, model_kw: float | None, hz: float | None) -> None:
        if hz is None:
            self.pause()
            return
        for w, b in zip(self._weights(hz), self.bands):
            if w >= 0.5:
                b.sample(now, measured_kw, model_kw)
            else:
                b.pause()

    def pause(self) -> None:
        for b in self.bands:
            b.pause()


def hz_for_banded(q: float, t_out: float, hz_kw0: float, hz_kw1: float, corr: HzCorrectionBands | None) -> float:
    """Frequency for q kW with the correction of the frequency range it lands in (a few iterations)."""
    hz = hz_for(q, t_out, hz_kw0, hz_kw1)
    if corr is None:
        return hz
    for _ in range(4):
        hz = hz_for(q, t_out, hz_kw0, hz_kw1, corr.at(hz))
    return hz


def hz_for(q: float, t_out: float, hz_kw0: float, hz_kw1: float, corr: float = 1.0) -> float:
    """Compressor frequency for q kW heat (the fitted heat per Hz, corrected)."""
    return q / max(0.03, (hz_kw0 + hz_kw1 * t_out) * max(0.5, corr))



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
    d = decide(step, qmin_now, live, s)
    return d.value, d.reason


def _proj(live: Live) -> float:
    """The frequency 10 s ahead (the command delay) at its current rate of change."""
    return live.freq + (live.freq_rate or 0.0) * 10.0 / 60.0


def decide(step: dict | None, qmin_now: float, live: Live, s: TargetSettings) -> Decision:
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
        return Decision(_clamp(live.outlet + s.start_boost, s), "start: outlet + boost", "start")
    hold = _hold(live.outlet, s, live.current)
    above = False
    if live.freq is not None and live.min_freq is not None:
        if live.prev_kind in ("stepdown", "minpause", "flowstep", "flowpause"):
            above = _proj(live) > live.min_freq + 1.0            # going on until about the minimum
        else:
            above = live.freq >= live.min_freq + s.step_down_hz   # 21+ Hz at minimum 19 (reads 19/20)
    low = step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin)
    want = flow if flow is not None else live.outlet
    deepest = int(math.ceil(live.outlet - s.step_down - 1e-9))
    if s.control == "frequency" and live.freq is not None:
        if live.model is None:
            live.model = Model()                       # the identified defaults
        if low and live.min_freq is not None:
            return _by_model(live, s, live.min_freq + 0.5, hold, minimum=True)
        if not low and live.hz_want is not None:
            return _by_model(live, s, live.hz_want, hold)
    if low:
        if above:
            # above the minimum frequency: a target below the hold (in pulses) brings it down to the minimum
            if not live.deep_ok:
                return Decision(hold, "minimum load: step-down pause at the hold", "minpause")
            return Decision(max(int(s.t_low), deepest), "stepping down to minimum load", "stepdown")
        return Decision(hold, "minimum load: just below outlet", "minhold")
    t = _clamp(want, s)
    if t >= hold:
        return Decision(t, f"planned flow {round(want, 1)}", "flow")
    if above:                                          # the heat pump turns down and follows the target
        if not live.deep_ok:
            return Decision(hold, f"step-down pause at the hold (planned flow {round(want, 1)})", "flowpause")
        return Decision(max(t, deepest), f"stepping down to planned flow {round(want, 1)}", "flowstep")
    return Decision(hold, f"at minimum frequency: just below outlet (planned flow {round(want, 1)})", "atmin")


def _by_model(live: Live, s: TargetSettings, want: float, hold: int, minimum: bool = False) -> Decision:
    """Frequency control with the identified model: moves aimed to take about a minute, stopped
    when the estimate (plus the command delay) reaches the wanted frequency; lowering in pulses."""
    m, est, cap, x, o = live.model, live.est, live.hz_cap, live.freq, live.outlet
    if cap is not None:
        want = min(want, cap)
    if live.min_freq is not None:
        want = max(want, live.min_freq + (0.5 if minimum else 0.0))
    w = "minimum" if minimum else f"{want:.0f} Hz"
    cur = live.sent if live.sent is not None else live.current
    cur = cur if cur is not None and cur == int(cur) else None
    prev = live.prev_kind
    e = est if est is not None else FreqEstimator(x=x)

    def steady() -> Decision:
        if minimum:
            return Decision(hold, "minimum load: just below outlet", "minhold")
        return Decision(hold_target(o, cur, m, s.t_low, s.t_high), f"holding {w}", "fhold")

    if prev == "up":
        at_cap = cap is not None and x >= cap - 0.5
        if at_cap or cur is None or should_stop(m, e, want, cur, o, "up"):
            return steady()
        pl = plan_up(m, x, want, o, s.t_high, max_gap=s.push_max)
        now_s = time_to(m, x, want, cur, o)
        if cur - o <= m.dead_up + 0.25 or (pl.target > cur and now_s > max(90.0, 1.5 * pl.secs)):
            # the outlet caught up with the target, or it is clearly too slow: push again
            return Decision(pl.target, f"rising to {w} (+{pl.gap:.1f} K, ~{_secs(pl.secs)})", "up", pl.target - o)
        return Decision(cur, f"rising to {w}", "up", live.move_level)
    if prev in ("down", "pause"):
        if should_stop(m, e, want, cur if cur is not None else hold, o, "down") and prev == "down" \
                or (prev == "pause" and x <= want + 0.5):
            return steady()
        if not live.deep_ok:
            return Decision(hold if minimum else hold_target(o, cur, m, s.t_low, s.t_high),
                            f"pause at the hold (lowering to {w})", "pause", live.move_level)
        if prev == "down" and cur is not None and m.dead_down + 0.25 <= o - cur <= s.down_max:
            return Decision(cur, f"lowering to {w}", "down", live.move_level)
        pl = plan_down(m, x, want, o, s.t_low, max_gap=s.down_max)
        return Decision(pl.target, f"lowering to {w} ({pl.gap:.1f} K, ~{_secs(pl.secs)})", "down", o - pl.target)
    band = s.hz_band
    if prev in ("fhold", "minhold") and live.kind_age >= 60:
        band = s.trim_band                                   # settled: fine-tune a remaining error
    if want - x > band and (cap is None or x < cap - 1):
        pl = plan_up(m, x, want, o, s.t_high, max_gap=s.push_max)
        return Decision(pl.target, f"rising to {w} (+{pl.gap:.1f} K, ~{_secs(pl.secs)})", "up", pl.target - o)
    if x - want > band and live.deep_ok:
        pl = plan_down(m, x, want, o, s.t_low, max_gap=s.down_max)
        return Decision(pl.target, f"lowering to {w} ({pl.gap:.1f} K, ~{_secs(pl.secs)})", "down", o - pl.target)
    return steady()


def _secs(v: float) -> str:
    return "slow" if v == math.inf or v > 600 else f"{v:.0f} s"


def planned_target(step: dict, qmin_now: float, s: TargetSettings) -> int:
    """Expected target for a future plan step, assuming the outlet sits at the planned flow."""
    q, flow = step.get("q_set") or 0.0, step.get("flow")
    if q <= 0 or flow is None:
        return _clamp(s.t_low, s)
    if step.get("mode") == "low" or (step.get("mode") is None and q <= qmin_now + s.minload_margin):
        return _hold(flow, s)
    return _clamp(flow, s)
