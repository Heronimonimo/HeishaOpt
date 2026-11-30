"""Maximum heat output from the compressor's frequency limit.

The heat pump limits its compressor frequency by its *own* outdoor reading (which an alternative
outdoor sensor can lower, to unlock more power). The output at each limit is learned from hours
the compressor sat at it:

    Q_max = A[f_limit] + b · T_out        (T_out: the real outdoor temperature)

Frequency steps per model (reading in whole °C, reading <= threshold -> limit). During a defrost
the compressor runs above the limit; right after it, the limit applies again.
"""
from __future__ import annotations

import math

# WH-MDC05J3E5 (5 kW J-series monobloc): from the user and confirmed on its history
FREQ_STEPS: dict[str, list[tuple[float | None, float]]] = {
    "MDC05J3E5": [(-11, 69.0), (-4, 59.0), (4, 47.0), (None, 35.0)],
}


def _ok(*v) -> bool:
    return all(x is not None and isinstance(x, (int, float)) and math.isfinite(x) for x in v)


def freq_limit(key: str | None, reading: float | None) -> float | None:
    steps = FREQ_STEPS.get(key or "")
    if not steps or not _ok(reading):
        return None
    r = round(reading)
    for th, hz in steps:
        if th is None or r <= th:
            return hz
    return None


def fit_capacity(rows: list[dict], key: str | None, min_hours: int = 8, tol_hz: float = 3.0) -> dict | None:
    """rows: hourly, with q (heat kW), out (real outdoor), hp_out (the heat pump's own reading),
    fmin/fmax (compressor Hz), optional dhw/heater. Uses heating hours where the compressor sat at
    the limit for the reading the whole hour. Returns {"levels": {Hz: A}, "slope": b, "hours": ...},
    without "levels" when no level has min_hours."""
    if key not in FREQ_STEPS:
        return None
    sel = []
    for r in rows:
        if not _ok(r.get("q"), r.get("out"), r.get("hp_out"), r.get("fmin"), r.get("fmax")):
            continue
        if r["q"] <= 0.5 or (_ok(r.get("dhw")) and r["dhw"] > 0.05) or r.get("heater"):
            continue
        hz = freq_limit(key, r["hp_out"])
        if hz and r["fmin"] >= hz - tol_hz and r["fmax"] <= hz + 1:
            sel.append((hz, r))
    hours: dict[float, int] = {}
    for hz, _ in sel:
        hours[hz] = hours.get(hz, 0) + 1
    out: dict = {"hours": {str(int(k)): v for k, v in sorted(hours.items())},
                 "points": [[int(hz), round(r["out"], 1), round(r["q"], 2)] for hz, r in sel][-300:]}
    levels = sorted(hz for hz, n in hours.items() if n >= min_hours)
    if not levels:
        return out
    use = [(hz, r) for hz, r in sel if hz in levels]
    # per-level value + one shared slope (least squares, solved by hand: few unknowns)
    n_l = len(levels)
    xs = [[1.0 if hz == l else 0.0 for l in levels] + [r["out"]] for hz, r in use]
    ys = [r["q"] for _, r in use]
    k = n_l + 1
    A = [[sum(x[i] * x[j] for x in xs) for j in range(k)] for i in range(k)]
    g = [sum(x[i] * y for x, y in zip(xs, ys)) for i in range(k)]
    coef = _solve(A, g)
    slope = coef[-1] if coef and len({round(r["out"]) for _, r in use}) >= 3 else 0.0
    slope = min(0.4, max(0.0, slope))
    vals = {}
    for l in levels:                                  # level values for the (possibly clamped) slope
        d = [r["q"] - slope * r["out"] for hz, r in use if hz == l]
        vals[str(int(l))] = sum(d) / len(d)
    out.update(levels=vals, slope=slope)
    return out


def _solve(A: list[list[float]], b: list[float]) -> list[float] | None:
    n = len(A)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[piv][c]) < 1e-9:
            return None
        M[c], M[piv] = M[piv], M[c]
        f = M[c][c]
        M[c] = [v / f for v in M[c]]
        for r in range(n):
            if r != c:
                g = M[r][c]
                M[r] = [a - g * bb for a, bb in zip(M[r], M[c])]
    return [M[i][n] for i in range(n)]


def capacity_kw(cap: dict, hz: float | None, t_out: float) -> float | None:
    """Maximum heat output at this frequency limit and real outdoor temperature. Levels without data
    are interpolated linearly in Hz (extrapolated with the nearest two; one level: proportional)."""
    if not cap or not cap.get("levels") or hz is None:
        return None
    lv = sorted((float(k), v) for k, v in cap["levels"].items())
    if len(lv) == 1:
        f0, a0 = lv[0]
        a = a0 * hz / f0
    else:
        exact = [a for f, a in lv if abs(f - hz) < 1e-6]
        if exact:
            a = exact[0]
        else:
            lo = [x for x in lv if x[0] < hz]
            hi = [x for x in lv if x[0] > hz]
            if lo and hi:
                (f0, a0), (f1, a1) = lo[-1], hi[0]
            elif hi:
                (f0, a0), (f1, a1) = hi[0], hi[1]
            else:
                (f0, a0), (f1, a1) = lo[-2], lo[-1]
            a = a0 + (a1 - a0) * (hz - f0) / (f1 - f0)
    return max(0.0, a + cap.get("slope", 0.0) * t_out)


class ReadingOffset:
    """Heat pump's outdoor reading minus the real outdoor temperature, learned live per state of the
    alternative-sensor switch ('on' / 'off'), as an exponential average with a ~6 h memory."""

    DEFAULTS = {"off": 1.0, "on": -5.0}

    LIMITS = {"off": (-1.5, 3.0), "on": (-8.0, -3.0)}   # keeps the two states apart (see AltState)

    def __init__(self, data: dict | None = None) -> None:
        d = data or {}
        self.value = {s: self._clamp(s, float(d.get(s, self.DEFAULTS[s]))) for s in ("off", "on")}
        self.hours = {s: float(d.get(f"{s}_hours", 0.0)) for s in ("off", "on")}
        self._last: float | None = None

    def sample(self, ts: float, reading: float | None, real: float | None, state: str) -> None:
        if state not in ("on", "off") or not _ok(reading, real):
            self._last = ts
            return
        dt_h = 0.0 if self._last is None else min(0.25, max(0.0, (ts - self._last) / 3600))
        self._last = ts
        if dt_h <= 0:
            return
        w = 1 - math.exp(-dt_h / 6.0)
        if self.hours[state] < 0.5:                   # first samples: start from the measurement
            w = max(w, 0.5)
        self.value[state] = self._clamp(state, self.value[state] + w * ((reading - real) - self.value[state]))
        self.hours[state] += dt_h

    def _clamp(self, state: str, v: float) -> float:
        lo, hi = self.LIMITS[state]
        return min(hi, max(lo, v))

    def to_dict(self) -> dict:
        return {**{s: round(v, 3) for s, v in self.value.items()}, **{f"{s}_hours": round(h, 2) for s, h in self.hours.items()}}


class AltState:
    """The alternative outdoor sensor's actual state, judged from the heat pump's outdoor reading
    against the real outdoor temperature: with it on the reading is ~4.5 K lower, off ~1 K higher.
    HeishaMon's reported state can stick (30 Nov 2026: 'on' for two days after a HeishaMon reboot,
    while the reading showed every switch, and our own 'off' command, taking effect). With the
    reading or the real temperature missing the reported state is used. Hysteresis around the
    midpoint of the learned offsets keeps rounding (the reading is whole degrees) from flapping."""

    HYST = 1.0

    def __init__(self) -> None:
        self.state: str | None = None
        self.source = "none"
        self.diff: float | None = None

    def update(self, reading: float | None, real: float | None, offsets: dict, reported: str | None) -> str | None:
        if not _ok(reading, real):
            self.state, self.source, self.diff = reported, "reported (no reading)", None
            return self.state
        off, on = offsets["off"], offsets["on"]
        mid = (off + on) / 2
        d = self.diff = reading - real
        if d < mid - self.HYST:
            self.state = "on"
        elif d > mid + self.HYST:
            self.state = "off"
        elif self.state is None:
            self.state = reported or ("on" if d < mid else "off")
        self.source = "outdoor reading"
        return self.state
