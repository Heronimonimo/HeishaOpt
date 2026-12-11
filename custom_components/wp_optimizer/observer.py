"""Online model-bias correction (disturbance observer).

Every `window` the measured room temperature is compared with a one-step model prediction
that uses the *actually delivered* heat and the actual weather over that window (not the
plan: in read-only mode the heat pump does not follow it). A persistent error means heat
the model does not know about (people, cooking, sun on a window, a wrong heat loss): it is
integrated into a bias in kW that the next plans add to the internal gain.

    bias += gain · C · error / window        (clamped to ±max)
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import CFG
from .model import Params, local_hour, room_step

_O = CFG["observer"]
HISTORY_KEEP = _O["history_keep"]            # bias windows kept (and restored)
WINDOW_MAX_FACTOR = _O["window_max_factor"]  # a window longer than this × the set window is skipped
BIAS_KEEP_H = _O["bias_keep_h"]              # h: a restart within this keeps the learned bias


@dataclass
class BiasObserver:
    bias_kw: float = 0.0
    last_error: float | None = None          # K over the last window
    history: list = field(default_factory=list)   # [(ts, error K, bias kW)], last 48
    _t0: float | None = None
    _room0: float | None = None
    _heat_kwh: float = 0.0
    _out_sum: float = 0.0
    _out_n: int = 0
    _last_sample: tuple | None = None        # (ts, heat kW)
    _gap: bool = False                       # a missing value spoils the current window
    _delta0: float = 0.0                     # the drop after the heat stops at the window start

    def sample(self, ts: float, heat_kw: float | None, t_out: float | None) -> None:
        """Feed live heat output (integrated over time) and outdoor temperature. A missing heat
        value marks the window as a gap: it is skipped instead of counting the heat as zero."""
        if heat_kw is None:
            self._gap = True
        if self._last_sample and self._last_sample[1] is not None:
            self._heat_kwh += self._last_sample[1] * max(0.0, ts - self._last_sample[0]) / 3600
        self._last_sample = (ts, heat_kw)
        if t_out is not None:
            self._out_sum += t_out
            self._out_n += 1

    def update(self, p: Params, ts: float, room: float | None, wind: float, irr: float,
               gain: float, max_kw: float, window_h: float, irr_slow: float | None = None,
               t_mass: float | None = None, delta: float = 0.0) -> bool:
        """Call regularly; closes a window once it is long enough. Returns True when updated."""
        if room is None:
            return False
        if self._t0 is None:
            self._start(ts, room, delta)
            return False
        dt = (ts - self._t0) / 3600
        if dt < window_h:
            return False
        self.sample(ts, self._last_sample[1] if self._last_sample else None, None)
        if self._gap:
            self.last_error = None
        elif dt <= WINDOW_MAX_FACTOR * window_h and self._out_n:
            q = self._heat_kwh / dt
            pb = Params(**{**p.as_dict(), "internal_heat_gain": p.internal_heat_gain + self.bias_kw})
            pred = room_step(pb, self._room0, q, self._out_sum / self._out_n, wind, irr, dt, irr_slow, t_mass,
                             local_hour(ts - dt * 1800))
            pred += delta - self._delta0               # the drop after the heat stops is not a bias
            err = room - pred
            self.last_error = round(err, 3)
            self.bias_kw = max(-max_kw, min(max_kw, self.bias_kw + gain * p.thermal_mass * err / dt))
            self.history = (self.history + [(ts, round(err, 3), round(self.bias_kw, 3))])[-HISTORY_KEEP:]
        self._start(ts, room, delta)
        return True

    def reset(self) -> None:
        self.bias_kw, self.last_error, self.history = 0.0, None, []
        self._t0 = None

    def _start(self, ts: float, room: float, delta: float = 0.0) -> None:
        self._t0, self._room0, self._delta0 = ts, room, delta
        self._heat_kwh, self._out_sum, self._out_n = 0.0, 0.0, 0
        self._gap = False


FILTER_STEP_H = _O["filter_step_h"]          # the filter gain is given per 15 minutes
FILTER_MAX_GAP_H = _O["filter_max_gap_h"]    # a longer gap (or none yet): start again from the reading


@dataclass
class RoomFilter:
    """The room temperature the plan starts from: the heat stored in the house, not the air at this
    moment. The reading moves faster than the stored heat (a fast living-room sensor near a fancoil:
    ±0.05 K within the hour, a burst warms the air in 20-30 min), and some rooms report a change only
    after 40 minutes, so a plan started from the raw reading chases noise. Between two plans the
    estimate follows the house model with the heat actually delivered; then it moves `gain` of the
    way to the reading per 15 minutes. Real changes are in the prediction, so they come through
    without the lag of a moving average; gain 1 is the raw reading."""
    value: float | None = None
    raw: float | None = None
    _ts: float | None = None
    _heat_kwh: float = 0.0
    _out_sum: float = 0.0
    _out_n: int = 0
    _last_sample: tuple | None = None
    _gap: bool = False
    _delta_prev: float = 0.0

    def sample(self, ts: float, heat_kw: float | None, t_out: float | None) -> None:
        if heat_kw is None:
            self._gap = True
        if self._last_sample and self._last_sample[1] is not None:
            self._heat_kwh += self._last_sample[1] * max(0.0, ts - self._last_sample[0]) / 3600
        self._last_sample = (ts, heat_kw)
        if t_out is not None:
            self._out_sum += t_out
            self._out_n += 1

    def update(self, p: Params, ts: float, room: float, wind: float, irr: float, gain: float,
               irr_slow: float | None = None, t_mass: float | None = None, delta: float = 0.0) -> float:
        """The estimate at ts, given the reading `room` (p with the bias already in its internal gain)."""
        self.raw = room
        dt = None if self._ts is None else (ts - self._ts) / 3600
        if gain >= 1.0 or self.value is None or dt is None or dt > FILTER_MAX_GAP_H or self._gap or not self._out_n:
            self.value = room
        elif dt > 0:
            self.sample(ts, self._last_sample[1] if self._last_sample else None, None)
            pred = room_step(p, self.value, self._heat_kwh / dt, self._out_sum / self._out_n, wind, irr, dt, irr_slow,
                             t_mass, local_hour(ts - dt * 1800)) + delta - self._delta_prev   # the drop moved too
            k = 1.0 - (1.0 - max(0.0, gain)) ** (dt / FILTER_STEP_H)
            self.value = pred + k * (room - pred)
        self._ts, self._heat_kwh, self._out_sum, self._out_n, self._gap = ts, 0.0, 0.0, 0, False
        self._delta_prev = delta
        return self.value

    def reset(self) -> None:
        self.value, self._ts = None, None
