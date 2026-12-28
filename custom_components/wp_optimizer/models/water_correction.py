"""The Water correction: how much warmer the heating water is while heating than the Water loop model says, over about the
last day of heating.

A room more or less open, a pump at another speed or a valve that closes changes what the water needs for the same
heat, for days, while the fit looks at months. The hours of the last days are kept and run through the model of now
(house_model.water_step), so a new fit starts with a correction of its own. Tested on the diagnostics files of ten
houses with the exponent fitted along, on weeks left out of the fit: the water while heating 4-43 % nearer in nine, 4 %
farther (0.02 K) in one. Pure (no Home Assistant)."""
from __future__ import annotations

import math

from ..config import CFG
from .house_model import Params, into_store, water_step, water_steady
from .rounding import rnd

_C = CFG["water_correction"]
KEEP_H = _C["keep_h"]
TAU_H = _C["tau_h"]
ZERO_H = _C["zero_h"]
MAX_K = _C["max_k"]
LARGE_ERROR_K = _C["large_error_k"]
MIN_SHARE = _C["min_share"]
MAX_SAMPLE_H = _C["max_sample_h"]
MIN_KW = CFG["fit"]["loop_min_kw"]


def correction(hours: list, p: Params) -> float:
    """K to add to the model's water while heating. hours: (hour number, mean heat kW, the water's mean over the room K
    or None: not compared), rising. Each hour with heat, after one with heat, counts; an hour of heating later it counts
    e^(-1/TAU_H) as much, against ZERO_H hours without an error."""
    if p.emitter_u <= 0:
        return 0.0
    still = Params(**{**p.as_dict(), "unit": None, "water_shift": 0.0})
    x = before = None
    total = weight = 0.0
    fade = math.exp(-1.0 / TAU_H)
    for hour, heat, water in hours:
        if before is None or hour != before[0] + 1:
            x = water_steady(p, heat) if water is None else max(0.0, water - into_store(still, heat))
            before = None
        end = water_step(still, x, heat, 1.0)[0]
        if water is not None and before is not None and min(heat, before[1]) >= MIN_KW:
            error = water - 0.5 * (x + end) - into_store(still, heat)
            total = total * fade + max(-LARGE_ERROR_K, min(LARGE_ERROR_K, error))
            weight = weight * fade + 1.0
        x, before = end, (hour, heat)
    return max(-MAX_K, min(MAX_K, total / (weight + ZERO_H)))


class WaterCorrection:
    """The hours of the last days, from the live readings, and the correction from them (value, K)."""

    def __init__(self) -> None:
        self.value = 0.0
        self.hours: list[tuple] = []
        self._hour: int | None = None
        self._last: tuple | None = None                # (ts, heat, the water over the room)
        self._clear()

    def _clear(self) -> None:
        self._heat = self._known = self._water = self._read = 0.0      # kWh, h, K·h, h of the hour so far

    def sample(self, now: float, heat: float | None, water: float | None, p: Params) -> None:
        """heat: kW into the heating water (None: unknown); water: its mean over the room (K), None when it cannot be
        read (the pump stands still, a defrost, the tank heats). p: the model of now."""
        if self._last is not None and now > self._last[0]:
            since, heat0, water0 = self._last
            for hour in range(int(since // 3600), int(now // 3600) + 1):
                if self._hour != hour:
                    self._close(p)
                    self._hour = hour
                    self._clear()
                h = (min(now, 3600.0 * (hour + 1)) - max(since, 3600.0 * hour)) / 3600
                if now - since > MAX_SAMPLE_H * 3600:
                    continue                           # a gap: the hour stays incomplete
                if heat0 is not None:
                    self._heat += heat0 * h
                    self._known += h
                    if water0 is not None:
                        self._water += water0 * h
                        self._read += h
        self._last = (now, heat, water)

    def _close(self, p: Params) -> None:
        if self._hour is None or self._known < MIN_SHARE:
            return
        water = self._water / self._read if self._read >= MIN_SHARE else None
        self.hours = [h for h in self.hours if self._hour - KEEP_H < h[0] < self._hour]
        self.hours.append((self._hour, rnd(max(0.0, self._heat / self._known), "power_kw"),
                           None if water is None else rnd(water, "temperature")))
        self.update(p)

    def update(self, p: Params) -> None:
        """The correction with this model (after every hour, and after a new fit)."""
        self.value = rnd(correction(self.hours, p), "temperature")

    def to_dict(self) -> dict:
        return {"value": self.value, "hours": [list(h) for h in self.hours]}

    def load(self, data, now: float) -> None:
        """The stored hours, without those too old by now."""
        try:
            hours = [(int(h), float(q), None if w is None else float(w)) for h, q, w in data["hours"]]
            value = float(data["value"])
        except (TypeError, ValueError, KeyError):
            return
        self.hours = [h for h in hours if now / 3600 - KEEP_H < h[0] <= now / 3600]
        self.value = max(-MAX_K, min(MAX_K, value)) if self.hours else 0.0
