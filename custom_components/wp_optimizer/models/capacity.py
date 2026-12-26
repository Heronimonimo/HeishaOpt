"""The compressor's frequency limit by the heat pump's own outdoor reading and the alternative outdoor sensor.

The heat pump limits its compressor frequency by its *own* outdoor reading (which an alternative outdoor sensor can
lower, to unlock more power). Frequency steps (reading in whole °C, reading <= threshold -> limit) come from the
Model's frequency limits (the manifest, fitting.freq_steps); the maximum output at a limit is the unit map's heat
there (fitting._set_capacity). During a defrost the compressor runs above the limit; right after it, the limit
applies again.
"""
from __future__ import annotations


from ..config import CFG
from .linalg import _ok

_C = CFG["capacity"]


def freq_limit(steps: list | None, reading: float | None) -> float | None:
    if not steps or not _ok(reading):
        return None
    r = round(reading)
    for th, hz in steps:
        if th is None or r <= th:
            return hz
    return None


def alt_reading(t_real: float | None, a: float, b: float) -> float | None:
    """The heat pump's outdoor reading with the alternative sensor on at a real outdoor temperature T: T + a + b·T
    (settings *Alternative sensor: offset at 0 °C* a and *slope* b; the developer's unit: −6.0 K, −0.16 K/K)."""
    return None if t_real is None else t_real + a + b * t_real





class AltState:
    """The alternative outdoor sensor's actual state. In this order:
      1. HeishaMon's TOP108 (Alt_External_Sensor), when it is published (HeishaMon's "Installer settings" topics on;
         trusted): without it the switch only shows the last command (it stuck 'on' for a week, Dec 2026);
      2. a jump of the heat pump's outdoor reading: switching the sensor moves it by 6-7 K within a minute or two
         (JUMP_K within JUMP_WINDOW_S: down = on, up = off); the real temperature never moves that fast;
      3. at the start only: reading − real against the two offsets expected (off: the unit's own offset; on: the
         alternative sensor's offset + slope), with hysteresis around their midpoint; else the switch's state."""

    HYST = _C["alt_hyst"]
    JUMP_K = _C["alt_jump_k"]
    JUMP_WINDOW_S = _C["alt_jump_window_s"]

    def __init__(self) -> None:
        self.state: str | None = None
        self.source = "none"
        self.diff: float | None = None
        self._hist: list[tuple[float, float]] = []
        self.last_jump: tuple[float, str] | None = None

    def update(self, reading: float | None, real: float | None, offsets: dict, reported: str | None,
               now: float | None = None, trusted: bool = False) -> str | None:
        self.diff = None if not _ok(reading, real) else reading - real
        jump = self._jump(now, reading)
        if trusted and reported in ("on", "off"):
            self.state, self.source = reported, "TOP108 (HeishaMon)"
            return self.state
        if jump is not None:
            self.state, self.source = jump, "outdoor reading jump"
            return self.state
        if offsets.get("on") is None:                               # no offset known: a normal sensor reads the same
            self.state, self.source = reported, "reported (a normal sensor)"
            return self.state
        if self.state is not None and not self.source.startswith("reported"):
            return self.state                                   # kept until TOP108 or a jump says otherwise
        if self.diff is None:
            self.state, self.source = reported, "reported (no reading)"
            return self.state
        off, on = offsets["off"], offsets["on"]
        mid = (off + on) / 2
        if self.diff < mid - self.HYST:
            self.state = "on"
        elif self.diff > mid + self.HYST:
            self.state = "off"
        else:
            self.state = reported or ("on" if self.diff < mid else "off")
        self.source = "outdoor reading vs offsets (start)"
        return self.state

    def _jump(self, now: float | None, reading: float | None) -> str | None:
        if now is None or reading is None:
            return None
        self._hist = [(t, v) for t, v in self._hist if now - t <= self.JUMP_WINDOW_S]
        hi = max((v for _, v in self._hist), default=None)
        lo = min((v for _, v in self._hist), default=None)
        self._hist.append((now, reading))
        if hi is not None and reading <= hi - self.JUMP_K:
            out = "on"
        elif lo is not None and reading >= lo + self.JUMP_K:
            out = "off"
        else:
            return None
        self._hist = [(now, reading)]
        self.last_jump = (now, out)
        return out


PLAN_MARGIN_K = _C["plan_margin_k"]
ALT_MARGIN_K = _C["alt_margin_k"]


def plan_reading(reading: float | None) -> int | None:
    """The reading the plan looks a frequency limit up at, from an expected reading: judged PLAN_MARGIN_K warmer and
    rounded to whole degrees (as freq_limit), so a step is only counted on half a degree inside it (the reading is
    whole degrees; near a step a forecast 0.1 K off would swing the limit). The one rule for every plan limit:
    plan_limit (the Model's steps) and unit_view.min_hz / max_hz (the steps or the Model's rows)."""
    return round(reading + PLAN_MARGIN_K) if _ok(reading) else None


def plan_limit(steps: list | None, reading: float | None) -> float | None:
    """The frequency limit the plan counts on at an expected reading (plan_reading's rule)."""
    return freq_limit(steps, plan_reading(reading))
ALT_HZ_MARGIN = _C["alt_hz_margin"]
ALT_LEAD_S = _C["alt_lead_s"]
ALT_HOLD_S = _C["alt_hold_s"]
ALT_MIN_ON_S = _C["alt_min_on_s"]


def alt_need(steps: list | None, hz: float | None, r_off: float | None, r_on: float | None) -> bool | None:
    """Whether the alternative sensor is needed for the wanted frequency hz: the heat pump limits its frequency by its
    outdoor reading (steps: [(reading up to, Hz), ...]); without the sensor that reading is r_off, with it r_on (lower:
    T + offset + slope × T, learned or set). Judged ALT_MARGIN_K warmer (a reading just below a step can tip over it)
    and with ALT_HZ_MARGIN; only when the sensor gives a higher limit. None: not known."""
    if hz is None:
        return None
    if hz <= 0:
        return False
    lim_off = freq_limit(steps, None if r_off is None else r_off + ALT_MARGIN_K)
    lim_on = freq_limit(steps, None if r_on is None else r_on + ALT_MARGIN_K)
    if lim_off is None or lim_on is None:
        return None
    return hz > lim_off - ALT_HZ_MARGIN and lim_on > lim_off


class AltDecider:
    """On when needed now or within ALT_LEAD_S; once on, kept while needed within ALT_HOLD_S and at least
    ALT_MIN_ON_S. needs: [(time, need True/False/None)] for now and the plan steps ahead."""

    def __init__(self) -> None:
        self.on_since: float | None = None
        self.reason = ""

    def decide(self, now: float, cur_on: bool | None, needs: list[tuple[float, bool | None]]) -> bool | None:
        if cur_on is None or not needs or needs[0][1] is None:
            self.reason = "no advice: reading, frequency steps or plan unknown"
            return None
        if not cur_on:
            self.on_since = None
            soon = [t for t, n in needs if n and t <= now + ALT_LEAD_S]
            self.reason = (f"needed {'now' if soon[0] <= now else 'within ' + str(round((soon[0] - now) / 60)) + ' '
                                                                  'min'}"
                           if soon else "not needed: the wanted frequency is within the limit without it")
            return bool(soon)
        if self.on_since is None:
            self.on_since = now
        hold = any(n for t, n in needs if t <= now + ALT_HOLD_S)
        young = now - self.on_since < ALT_MIN_ON_S
        self.reason = ("needed within the next hour" if hold else
                       f"kept on: on for {round((now - self.on_since) / 60)} of at least {round(ALT_MIN_ON_S / 60)} min"
                       if young else "not needed in the next hour")
        return hold or young
