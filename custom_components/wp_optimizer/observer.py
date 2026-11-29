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

from .model import Params, room_step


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
               gain: float, max_kw: float, window_h: float, irr_slow: float | None = None) -> bool:
        """Call regularly; closes a window once it is long enough. Returns True when updated."""
        if room is None:
            return False
        if self._t0 is None:
            self._start(ts, room)
            return False
        dt = (ts - self._t0) / 3600
        if dt < window_h:
            return False
        self.sample(ts, self._last_sample[1] if self._last_sample else None, None)
        if self._gap:
            self.last_error = None
        elif dt <= 3 * window_h and self._out_n:
            q = self._heat_kwh / dt
            pb = Params(**{**p.as_dict(), "internal_gain": p.internal_gain + self.bias_kw})
            pred = room_step(pb, self._room0, q, self._out_sum / self._out_n, wind, irr, dt, irr_slow)
            err = room - pred
            self.last_error = round(err, 3)
            self.bias_kw = max(-max_kw, min(max_kw, self.bias_kw + gain * p.thermal_mass * err / dt))
            self.history = (self.history + [(ts, round(err, 3), round(self.bias_kw, 3))])[-48:]
        self._start(ts, room)
        return True

    def reset(self) -> None:
        self.bias_kw, self.last_error, self.history = 0.0, None, []
        self._t0 = None

    def _start(self, ts: float, room: float) -> None:
        self._t0, self._room0 = ts, room
        self._heat_kwh, self._out_sum, self._out_n = 0.0, 0.0, 0
        self._gap = False
