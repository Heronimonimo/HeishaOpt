"""The water-target steering's own state (architecture #1): the frequency estimate and the identified frequency
controller, the heat pump's check clock, the moves and pulses, the decision in progress, the outlet window and the
target sent. One object owns it (the coordinator holds it as ``steer``); its persistence is to_dict / load. Pure Python,
no Home Assistant: the timers that re-run the decision stay with the live part (heatpump/live.py)."""
from __future__ import annotations

from .check_control import CheckClock
from ..config import CFG
from .frequency_control import ONSET_VAR, FreqEstimator, HzAvg, Model as FreqModel, MoveLog, Pulse
from .water_target import DEEP_KINDS, HOLD_KINDS, MIN_AIM_HZ, Decision, Live, TargetSettings, ramp_ended
from ..models.rounding import rnd

_LIVE = CFG["live"]
RUNNING_HZ = _LIVE["running_hz"]            # the compressor runs above this frequency (ha/states.py uses this one)
FREQ_AVG_S = _LIVE["freq_avg_s"]            # mean frequency for diagnostics
OUTLET_WINDOW_S = _LIVE["outlet_window_s"]  # the outlet readings of this long count for choosing an aimed target
OUTLET_KNOWN_S = _LIVE["outlet_known_s"]    # ... once they cover at least this long
OUTLET_KNOWN_N = _LIVE["outlet_known_n"]    # ... with at least this many readings
REFINE_S = _LIVE["refine_s"]                # a refinement of the target while holding is sent at most this often
MOVE_MIN_S = _LIVE["move_min_s"]            # a move this long or longer gets its observed rate


class Steering:
    def __init__(self) -> None:
        self.hz_avg = HzAvg(FREQ_AVG_S)          # 30-s mean frequency (the reading alternates between two values)
        self.fmodel = FreqModel()                # identified model of the heat pump's frequency controller (+ learned scales)
        self.fest = FreqEstimator()              # Kalman estimate of the real frequency
        self.clock = CheckClock()                # when the heat pump checks its gap (once a minute), from its steps
        self.moves = MoveLog()                   # frequency-control moves, for evaluation
        self.pulse = Pulse()                     # step-down pulses: at most 2 min, then 1 min at the hold
        self.ramp_done = False                   # the start ramp of the current run has ended
        self.kind, self.level = "none", 0.0      # previous decision: a move or pulse in progress survives a postponed change
        self.kind_t = 0.0                        # since when that kind
        self.target_changed_at = 0.0
        self.target_now: int | None = None       # the water target decided (sent in mode on)
        self.target_reason = "not computed yet"
        self.outlets: list[tuple[float, float]] = []   # outlet readings of the last minute (frequency control)

    # ---------------------------------------------------------------------------------------------- one decision
    def estimate(self, now: float, freq: float | None, running: bool, trusted: bool, changed_ts: float,
                 rep_t: float | None, out_t: float | None, by_freq: bool, lo: float | None, hi: float | None
                 ) -> tuple[float | None, float | None, float | None]:
        """The real frequency now: the model's prediction from the heat pump's current target and the outlet,
        corrected by each reading (the reading alternates between two values around it). trusted: steady running
        (the check clock learns from its steps); changed_ts: when the frequency reading last changed. (estimate,
        30-s mean for diagnostics, rate Hz/min)."""
        self.hz_avg.add(now, freq if running else 0.0)
        hz30 = self.hz_avg.mean(now) if running else freq
        if running and freq is not None and freq > RUNNING_HZ:
            onset = self.clock.reading(changed_ts, freq, None if rep_t is None or out_t is None else rep_t - out_t,
                                       trusted)
            if self.fest.x is None:
                self.fest.reset(freq, now)
            else:
                # frequency control: the frequency only steps at the heat pump's checks, so no drift is
                # predicted between readings; a step that starts makes the estimate follow the readings at once
                self.fest.predict(now, self.fmodel, None if by_freq else rep_t, out_t, lo=lo, hi=hi)
                if onset:
                    self.fest.p += ONSET_VAR
                self.fest.measure(now, freq)
        else:
            self.fest.reset(None)
            if freq is not None:          # stopped; no reading yet (just after a restart) keeps a restored clock
                self.clock.forget()
            self.clock.aim = None
        hz1 = self.fest.x if running and self.fest.x is not None else freq
        return hz1, hz30, (self.fest.rate if running else None)

    def outlet_window(self, now: float, outlet: float | None) -> tuple[float | None, float | None, float | None]:
        """The outlet readings of the last OUTLET_WINDOW_S: (lowest, highest, rate K/min). The range is only known
        once the readings cover OUTLET_KNOWN_S (after a restart: a margin is assumed)."""
        if outlet is not None:
            self.outlets = [(t, v) for t, v in self.outlets if now - t <= OUTLET_WINDOW_S] + [(now, outlet)]
        vals = [v for _, v in self.outlets] or [outlet]
        known = (outlet is not None and len(self.outlets) >= OUTLET_KNOWN_N
                 and now - self.outlets[0][0] >= OUTLET_KNOWN_S)
        return (min(vals) if known else None), (max(vals) if known else None), _rate(self.outlets)

    def ramp(self, live: Live, running: bool) -> None:
        """The start ramp's end, latched until the next start."""
        if not running:
            self.ramp_done = False
        elif not self.ramp_done and ramp_ended(live):
            self.ramp_done = live.ramp_done = True

    def settle(self, now: float, d: Decision, value: int | None, reason: str, ts: TargetSettings, live: Live,
               hz1: float | None) -> float | None:
        """Book the decision: while holding steady, a refinement is sent at most every REFINE_S seconds (starting or
        stopping a move, a pulse and its end, a new push level and a new plan step always go through; a move aims one
        target around each check and then returns to the hold, by design); the kind in progress, the pulse, the move
        log; the target and its reason. When the pulse's next change is due."""
        if (value is not None and self.target_now is not None and value != self.target_now
                and d.kind == self.kind and d.kind in HOLD_KINDS and now - self.target_changed_at < REFINE_S):
            value, reason = self.target_now, f"{reason} (next change within {REFINE_S} s)"
        if value is not None and value != self.target_now:
            self.target_changed_at = now
        if d.kind != self.kind:
            self.kind_t = now
        self.kind, self.level = d.kind, d.level
        pulse_at = self.pulse.update(now, d.kind in DEEP_KINDS, ts)
        if ts.control == "frequency":
            minimum = "minimum" in d.reason
            self.moves.update(now, d.kind, d.level, hz1,
                              (live.min_freq + MIN_AIM_HZ) if minimum and live.min_freq is not None else live.hz_want)
            f, self.moves.finished = self.moves.finished, None
            if f and (f.get("secs") or 0) >= MOVE_MIN_S and f.get("hz_end") is not None:
                f["observed_rate"] = rnd((f["hz_end"] - f["hz_start"]) / f["secs"] * 60.0, "frequency_hz")
        if value is not None:
            self.target_now = value
        self.target_reason = reason
        return pulse_at

    def to_dict(self) -> dict:
        """What survives a restart (the coordinator's store)."""
        return {"moves": self.moves.done, "fmodel": self.fmodel.to_dict(), "check_clock": self.clock.to_dict()}

    def load(self, data: dict, now: float) -> bool:
        """Restore from the store; True when the check clock was restored."""
        if isinstance(data.get("moves"), list):
            self.moves = MoveLog(done=data["moves"])
        self.fmodel.load(data.get("fmodel"))
        return bool(self.clock.load(data.get("check_clock"), now))


def _rate(pts: list) -> float | None:
    """K/min between the oldest and newest outlet reading of the window (None below rate_min_span_s of readings)."""
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < _LIVE["rate_min_span_s"]:
        return None
    return (pts[-1][1] - pts[0][1]) / ((pts[-1][0] - pts[0][0]) / 60.0)
