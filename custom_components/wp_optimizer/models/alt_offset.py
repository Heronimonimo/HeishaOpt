"""The alternative outdoor sensor's reading, learned: with the sensor on, the heat pump reads T + offset + slope × T
(T the real outdoor temperature). Each hour with the sensor judged on (capacity.AltState) for nearly all of it gives
one point (the hour's mean real temperature, the hour's mean reading − real); a straight line through them is the
learned offset and slope. It is used once there are ALT_MIN_HOURS such hours over at least ALT_MIN_SPAN_K of outdoor
temperature, and only replaces the value in use when it moved by more than ALT_ADOPT_K (at 0 °C or at −10 °C): the
same values are written into HeishaMon's defrost-guard rules, so every change asks for the rules to be sent again.
Until then the settings' offset and slope (the panel's Settings → Advanced) are used. Pure logic; the coordinator samples
and stores it."""
from __future__ import annotations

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


class AltOffset:
    def __init__(self) -> None:
        self.hours: list[list[float]] = []       # [hour start ts, mean real °C, mean reading − real K]
        self.in_use: tuple[float, float] | None = None   # (offset at 0 °C, slope) adopted
        self.fitted: dict | None = None          # the last fit (for the attributes)
        self._h: float | None = None
        self._acc = [0, 0, 0.0, 0.0]              # samples, samples on, Σ real (on), Σ diff (on)

    def sample(self, now: float, state: str | None, reading: float | None, real: float | None) -> None:
        h = now // 3600 * 3600
        if self._h is not None and h != self._h:
            self._close()
        self._h = h
        if state not in ("on", "off") or reading is None or real is None:
            return
        self._acc[0] += 1
        if state == "on":
            self._acc[1] += 1
            self._acc[2] += real
            self._acc[3] += reading - real

    def _close(self) -> None:
        n, n_on, s_real, s_diff = self._acc
        if n and n_on / n >= ON_SHARE:
            self.hours.append([self._h, rnd(s_real / n_on, "temperature"), rnd(s_diff / n_on, "temperature")])
            cut = self._h - KEEP_DAYS * 86400
            self.hours = [x for x in self.hours if x[0] >= cut]
            self.refit()
        self._acc = [0, 0, 0.0, 0.0]

    def refit(self, adopt: bool = True) -> None:
        """A straight line diff = a + b·T through the hours; adopted (adopt) with the hysteresis ADOPT_K."""
        pts = [(t, d) for _, t, d in self.hours]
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
        self.fitted = {"hours": n, "offset_k": rnd(a, "temperature"), "slope": rnd(b, "ratio"), "span_k": rnd(max(ts) - min(ts), "temperature")}
        cur = self.in_use
        if adopt and (cur is None or any(abs((a + b * t) - (cur[0] + cur[1] * t)) > ADOPT_K for t in (0.0, -10.0))):
            self.in_use = (rnd(a, "temperature"), rnd(b, "ratio"))

    def params(self, offset_k: float, slope: float) -> tuple[float, float, str]:
        """(offset at 0 °C, slope, where from): the learned line in use, else the settings' values."""
        if self.in_use is not None:
            return self.in_use[0], self.in_use[1], "learned"
        return offset_k, slope, "settings"

    def to_dict(self) -> dict:
        return {"hours": self.hours, "in_use": list(self.in_use) if self.in_use else None}

    def load(self, d: dict | None) -> None:
        if not isinstance(d, dict):
            return
        self.hours = [list(x) for x in d.get("hours") or [] if isinstance(x, (list, tuple)) and len(x) == 3]
        iu = d.get("in_use")
        self.in_use = (float(iu[0]), float(iu[1])) if isinstance(iu, (list, tuple)) and len(iu) == 2 else None
        if self.hours:
            self.refit(adopt=False)                     # the line in use stays what the rules were made with
