"""The alternative outdoor sensor's reading, learned. The sensor counts as a normal outdoor sensor (it reads the real
temperature: no boost, no defrost guard) until an offset is seen (owner, 25 Dec 2026; #118: a normal sensor was taken
for a boost): the reading drops when it is switched on (DROP_K, within minutes), or, for a sensor that was on already,
its last hours read SEEN_K or more below the real temperature; or the user filled in an offset. A seen offset is only
dropped after a day of hours without one (CLEAR_K). Then, with the sensor on, the heat pump reads T + offset + slope × T
(T the real outdoor temperature). Each hour with the sensor judged on (capacity.AltState) for nearly all of it gives one
point (the hour's mean real temperature, the hour's mean reading − real); a straight line through them is the learned
offset and slope. It is used once there are ALT_MIN_HOURS such hours over at least ALT_MIN_SPAN_K of outdoor
temperature, and only replaces the value in use when it moved by more than ALT_ADOPT_K (at 0 °C or at −10 °C): the same
values are written into HeishaMon's defrost-guard rules, so every change asks for the rules to be sent again. Until then
the median offset with an NTC's usual slope, or the settings' values (the panel's Settings → Advanced). Pure logic; the
coordinator samples and stores it."""
from __future__ import annotations

from statistics import median

from ..config import CFG
from .rounding import rnd

_C = CFG["alt_learn"]
KEEP_DAYS = _C["keep_days"]          # hours kept
MIN_HOURS = _C["min_hours"]          # hours with the sensor on before a line is fitted
MIN_SPAN_K = _C["min_span_k"]        # K of outdoor temperature those hours must span
ON_SHARE = _C["on_share"]            # an hour counts when the sensor was on for this share of its samples
ADOPT_K = _C["adopt_k"]              # K: a new line replaces the one in use only when it differs this much
OFFSET_RANGE = tuple(_C["offset_range_k"])
SLOPE_RANGE = tuple(_C["slope_range"])
SEEN_K = _C["seen_k"]                # K below the real temperature: an offset, so a boost
SEEN_HOURS, SEEN_OF = _C["seen_hours"], _C["seen_of"]   # ... the median of the last SEEN_OF hours, SEEN_HOURS at least
# K: the drop at switching on, and how far below the real temperature
DROP_K, DROP_BELOW_K = _C["drop_k"], _C["drop_below_k"]
DROP_WINDOW_S, DROP_SAMPLES = _C["drop_window_s"], _C["drop_samples"]
CLEAR_K = _C["clear_k"]              # K: less than this over the last MIN_HOURS hours: a normal sensor (again)
NTC_SLOPE = _C["ntc_slope"]          # K/K: the slope until enough hours give it


class AltOffset:
    def __init__(self) -> None:
        self.hours: list[list[float]] = []       # [hour start ts, mean real °C, mean reading − real K]
        self.in_use: tuple[float, float] | None = None   # (offset at 0 °C, slope) adopted
        self.seen = False                        # an offset was measured: the sensor is a boost
        self.fitted: dict | None = None          # the last fit (for the attributes)
        self._off: list[tuple[float, float]] = []   # (ts, reading) without the sensor, the last DROP_WINDOW_S
        self._drops = 0                          # readings in a row that show the drop
        self._h: float | None = None
        self._acc = [0, 0, 0.0, 0.0]              # samples, samples on, Σ real (on), Σ diff (on)

    def sample(self, now: float, state: str | None, reading: float | None, real: float | None) -> None:
        h = now // 3600 * 3600
        if self._h is not None and h != self._h:
            self._close()
        self._h = h
        if state not in ("on", "off") or reading is None or real is None:
            return
        self._switched(now, state, reading, real)
        self._acc[0] += 1
        if state == "on":
            self._acc[1] += 1
            self._acc[2] += real
            self._acc[3] += reading - real

    def _switched(self, now: float, state: str, reading: float, real: float) -> None:
        """The drop when the sensor is switched on: a boost, seen at once. Against the highest reading of the last
        minutes without it: the lower reading may come in just before the switch's state does."""
        self._off = [(t, r) for t, r in self._off if 0 <= now - t <= DROP_WINDOW_S]
        if state == "off":
            self._off.append((now, reading))
            self._drops = 0
            return
        if self.seen or not self._off:
            return
        before = max(r for _, r in self._off)
        drop = reading - before <= -DROP_K and reading - real <= -DROP_BELOW_K
        self._drops = self._drops + 1 if drop else 0
        if self._drops >= DROP_SAMPLES:
            self.seen, self.hours = True, []              # the hours before it were a normal sensor's
            self.in_use = (rnd(reading - real - NTC_SLOPE * real, "temperature"), NTC_SLOPE)
            self.fitted = {"hours": 0, "why": f"the reading dropped {before - reading:g} K when the sensor was "
                                              f"switched on"}

    def _close(self) -> None:
        n, n_on, s_real, s_diff = self._acc
        if n and n_on / n >= ON_SHARE:
            self.hours.append([self._h, rnd(s_real / n_on, "temperature"), rnd(s_diff / n_on, "temperature")])
            cut = self._h - KEEP_DAYS * 86400
            self.hours = [x for x in self.hours if x[0] >= cut]
            self._judge()
            self.refit()
        self._acc = [0, 0, 0.0, 0.0]

    def _judge(self) -> None:
        """Whether the sensor reads with an offset (seen), from the last hours with it on."""
        d = [x[2] for x in self.hours]
        if not self.seen and len(d) >= SEEN_HOURS and median(d[-SEEN_OF:]) <= -SEEN_K:
            self.seen, self.in_use = True, None
            k = next((i for i in range(len(d), 0, -1) if d[i - 1] > -CLEAR_K), 0)
            self.hours = self.hours[k:] or self.hours[-1:]      # not the hours of a normal sensor before it
        elif self.seen and self._normal():
            self.seen, self.in_use = False, None
            self.hours = self.hours[-MIN_HOURS:]

    def _normal(self) -> bool:
        """The last MIN_HOURS hours with the sensor on show no offset."""
        return len(self.hours) >= MIN_HOURS and median(x[2] for x in self.hours[-MIN_HOURS:]) > -CLEAR_K

    def refit(self, adopt: bool = True) -> None:
        """A straight line diff = a + b·T through the hours; adopted (adopt) with the hysteresis ADOPT_K."""
        pts = [(t, d) for _, t, d in self.hours]
        if not self.seen:
            self.fitted = {"hours": len(pts), "why": "no offset seen: a normal outdoor sensor"}
            return
        if adopt and self.in_use is None:                   # until the line: the median offset, an NTC's usual slope
            self.in_use = (rnd(median(d - NTC_SLOPE * t for t, d in pts), "temperature"), NTC_SLOPE)
        if len(pts) < MIN_HOURS:
            self.fitted = {"hours": len(pts), "why": f"{len(pts)} of {MIN_HOURS} hours with the sensor on"}
            return
        ts = [t for t, _ in pts]
        if max(ts) - min(ts) < MIN_SPAN_K:
            self.fitted = {"hours": len(pts), "why": f"the hours span {max(ts) - min(ts):.1f} of {MIN_SPAN_K} K"}
            return
        n = len(pts)
        mt, md = sum(ts) / n, sum(d for _, d in pts) / n
        b = sum((t - mt) * (d - md) for t, d in pts) / sum((t - mt) ** 2 for t in ts)
        b = min(SLOPE_RANGE[1], max(SLOPE_RANGE[0], b))
        a = min(OFFSET_RANGE[1], max(OFFSET_RANGE[0], md - b * mt))
        self.fitted = {"hours": n, "offset_k": rnd(a, "temperature"), "slope": rnd(b, "ratio"),
                       "span_k": rnd(max(ts) - min(ts), "temperature")}
        cur = self.in_use
        if adopt and (cur is None or any(abs((a + b * t) - (cur[0] + cur[1] * t)) > ADOPT_K for t in (0.0, -10.0))):
            self.in_use = (rnd(a, "temperature"), rnd(b, "ratio"))

    def params(self, offset_k: float, slope: float) -> tuple[float, float, str]:
        """(offset at 0 °C, slope, where from): the learned line in use, else the settings' values when they are a
        boost's and the hours do not show otherwise, else "normal": no offset."""
        if self.seen and self.in_use is not None:
            return self.in_use[0], self.in_use[1], "learned"
        if offset_k <= -CLEAR_K and not self._normal():
            return offset_k, slope, "settings"
        return 0.0, 0.0, "normal"

    def to_dict(self) -> dict:
        return {"hours": self.hours, "in_use": list(self.in_use) if self.in_use else None,
                "seen": self.seen}

    def load(self, d: dict | None) -> None:
        if not isinstance(d, dict):
            return
        self.hours = [list(x) for x in d.get("hours") or [] if isinstance(x, (list, tuple)) and len(x) == 3]
        iu = d.get("in_use")
        self.in_use = (float(iu[0]), float(iu[1])) if isinstance(iu, (list, tuple)) and len(iu) == 2 else None
        # a store from before "seen": the line in use tells it
        self.seen = bool(d.get("seen", self.in_use is not None and self.in_use[0] <= -CLEAR_K))
        if not self.seen:
            self.in_use = None
        if self.hours:
            self._judge()
            # the line in use stays what the rules were made with
            self.refit(adopt=self.in_use is None)
