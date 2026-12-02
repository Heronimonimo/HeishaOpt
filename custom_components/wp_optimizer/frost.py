"""Frost model from the outdoor pipe temperature and the service-manual defrost rule.

Manual (WH-MDC05/07/09J3E5, 15.2.2 "Deice judging condition", read from the graph):
a defrost starts when the heat pump has been heating for more than 35 minutes and the
outdoor pipe temperature has been below this line for 3 minutes:

    line(T_out) = clamp(−10 + 0.8 · T_out, −26, −6)      (−26 below −20 °C, −6 above +5 °C)

Learned from data, per running interval (after a defrost or a start, until the next):
    pipe − T_out at a clean coil   = c0 + c1 · Q                (evaporator approach grows with load)
    drift of pipe − T_out (frost)  = −d(T_out) · (Q / Q_ref)^δ   (K per hour, faster at higher load)
Predicted time between defrosts:
    T = max(35 min, (pipe_clean − line) / drift) + 3 min,   rate = 1 / T
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

MIN_HEAT_MIN = 35.0
BELOW_MIN = 3.0
DEFROST_NEAR_K = 2.0      # a planned early defrost only with the outdoor pipe this close to the line
BIN = 2.0


def line(t_out: float) -> float:
    """Manual defrost line: pipe temperature below this (for 3 min, after 35 min heating) → defrost."""
    return max(-26.0, min(-6.0, -10.0 + 0.8 * t_out))


@dataclass
class IntervalRecorder:
    """Collects pipe − outdoor against time per running interval (live or replayed)."""
    intervals: list = field(default_factory=list)
    _cur: dict | None = None
    skip_min: float = 5.0                      # ignore the first minutes after a start / defrost

    def sample(self, ts: float, running: bool, defrost: bool, dhw: bool, pipe: float | None,
               t_out: float | None, q: float | None, rh: float | None = None, hz: float | None = None) -> None:
        active = running and not defrost and not dhw
        if self._cur is not None and (not active or ts - self._cur["last"] > 900):
            self._close(defrost and running)
        if not active or pipe is None or t_out is None:
            return
        if self._cur is None:
            self._cur = {"t0": ts, "last": ts, "n": 0, "st": 0.0, "sy": 0.0, "stt": 0.0, "sty": 0.0,
                         "so": 0.0, "sq": 0.0, "srh": 0.0, "nrh": 0, "shz": 0.0, "nhz": 0}
        c = self._cur
        c["last"] = ts
        t = (ts - c["t0"]) / 3600
        if t * 60 < self.skip_min:
            return
        y = pipe - t_out
        c["n"] += 1
        c["st"] += t; c["sy"] += y; c["stt"] += t * t; c["sty"] += t * y
        c["so"] += t_out; c["sq"] += q or 0.0
        if rh is not None:
            c["srh"] += rh; c["nrh"] += 1
        if hz is not None:
            c["shz"] += hz; c["nhz"] += 1

    def _close(self, by_defrost: bool) -> None:
        c, self._cur = self._cur, None
        n = c["n"]
        dur_h = (c["last"] - c["t0"]) / 3600
        if n < 6 or dur_h < 0.25:
            return
        den = n * c["stt"] - c["st"] ** 2
        if den <= 0:
            return
        slope = (n * c["sty"] - c["st"] * c["sy"]) / den
        icpt = (c["sy"] - slope * c["st"]) / n
        self.intervals = (self.intervals + [{
            "ts": c["t0"], "dur_h": round(dur_h, 3), "t_out": round(c["so"] / n, 2), "q": round(c["sq"] / n, 3),
            "y0": round(icpt + slope * self.skip_min / 60, 3), "drift": round(slope, 3), "by_defrost": by_defrost,
            # inputs known before the defrost, for research on the defrost model (absent in older records)
            "rh": round(c["srh"] / c["nrh"], 1) if c.get("nrh") else None,
            "hz": round(c["shz"] / c["nhz"], 1) if c.get("nhz") else None}])[-2000:]

    def to_dict(self) -> dict:
        return {"intervals": self.intervals}

    @classmethod
    def from_dict(cls, d: dict | None) -> "IntervalRecorder":
        return cls(intervals=list((d or {}).get("intervals") or []))


def _lstsq2(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 1e-9:
        return None
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return my - b * mx, b


FROST_T_MAX = 6.0                 # °C: no frost from here on (as defrost.DEFROST_MAX_T)
DELTA_MAX = 1.0                   # output exponent of the drift at most proportional


def _ols(X: list[list[float]], y: list[float]) -> list[float] | None:
    p = len(X[0])
    A = [[sum(x[i] * x[j] for x in X) for j in range(p)] + [sum(x[i] * v for x, v in zip(X, y))] for i in range(p)]
    for c in range(p):
        piv = max(range(c, p), key=lambda r: abs(A[r][c]))
        A[c], A[piv] = A[piv], A[c]
        if abs(A[c][c]) < 1e-12:
            return None
        for r in range(p):
            if r != c:
                k = A[r][c] / A[c][c]
                A[r] = [a - k * z for a, z in zip(A[r], A[c])]
    return [A[i][p] / A[i][i] for i in range(p)]


def fit_frost(intervals: list[dict], min_intervals: int = 10, rh_at=None) -> dict | None:
    """Pipe-based frost model from recorded running intervals, or None. How fast the pipe falls towards
    the defrost line (drift, K/h) is one continuous fit over the frosting intervals:
        log(drift) = a + b·T_out + δ·log(q / q_ref) + β·(RH − RH_ref)/10
    Fitted together, output and humidity do not take over each other's effect: per 2 K band without
    humidity the output exponent came out 1.4-1.8, which was mostly humid days needing more heat; with
    humidity it is about 0.4. On 51 intervals (25-30 Nov 2026), each predicted from the others, the
    continuous fit with humidity beat the bands (log error 0.74 against 0.80); each 10 % RH ≈ ×1.6.
    rh_at(ts) gives the humidity for intervals recorded without it (from the hourly statistics)."""
    iv = [i for i in intervals if i.get("q", 0) > 0.3 and i.get("dur_h", 0) >= 0.25]
    if len(iv) < min_intervals:
        return None
    ap = _lstsq2([i["q"] for i in iv], [i["y0"] for i in iv])
    if ap is None:
        return None
    c0, c1 = ap
    q_ref = sorted(i["q"] for i in iv)[len(iv) // 2]
    fr = [i for i in iv if i["drift"] < -0.05 and i["t_out"] < FROST_T_MAX]
    if len(fr) < 8:
        return None

    def rh_of(i):
        v = i.get("rh")
        if v is None and rh_at is not None:
            v = rh_at(i["ts"] + i["dur_h"] * 1800)
        return v
    rhs = [rh_of(i) for i in fr]
    use_rh = sum(1 for v in rhs if v is not None) >= max(8, int(0.8 * len(fr)))
    rh_ref = sum(v for v in rhs if v is not None) / max(1, sum(1 for v in rhs if v is not None)) if use_rh else 85.0
    X = [[1.0, i["t_out"], math.log(i["q"] / q_ref)] + ([(v - rh_ref) / 10.0 if v is not None else 0.0] if use_rh else [])
         for i, v in zip(fr, rhs)]
    y = [math.log(-i["drift"]) for i in fr]
    c = _ols(X, y)
    if c is None:
        return None
    delta = c[2]
    if not 0.0 <= delta <= DELTA_MAX:                  # implausible: fix it at the limit, refit the rest
        delta = min(DELTA_MAX, max(0.0, delta))
        y2 = [v - delta * x[2] for v, x in zip(y, X)]
        c2 = _ols([[x[0], x[1]] + x[3:] for x in X], y2)
        if c2 is None:
            return None
        c = [c2[0], c2[1], delta] + c2[2:]
    beta = c[3] if use_rh else None
    # share of the intervals in each 2 K band that frosted at all (the rest: no drift there)
    share = {}
    for b_ in {int(math.floor(i["t_out"] / BIN)) for i in iv if i["t_out"] < FROST_T_MAX}:
        alls = [i for i in iv if int(math.floor(i["t_out"] / BIN)) == b_]
        frs = [i for i in alls if i["drift"] < -0.05]
        if len(alls) >= 3:
            share[str(b_)] = round(len(frs) / len(alls), 3)
    ts_ = [i["t_out"] for i in fr]
    return {"type": "pipe", "form": "continuous", "c0": round(c0, 3), "c1": round(c1, 3), "q_ref": round(q_ref, 3),
            "a": round(c[0], 4), "b": round(c[1], 4), "delta": round(delta, 3),
            "beta": None if beta is None else round(beta, 3), "rh_ref": round(rh_ref, 1),
            "t_lo": round(min(ts_), 1), "t_hi": round(max(ts_), 1), "share": share,
            "intervals": len(iv), "frosting": len(fr)}


def _drift_at(m: dict, t_out: float, rh: float | None = None) -> float:
    """Pipe drift (K/h) at q_ref. Continuous form: within the measured temperature range the fitted line,
    outside it the edge (a fitted exponential must not run away in a frost never seen); none from
    FROST_T_MAX on; × the share of intervals that frosted in that band."""
    if m.get("form") == "continuous":
        if t_out >= FROST_T_MAX:
            return 0.0
        t = min(m["t_hi"], max(m["t_lo"], t_out))
        x = (rh - m["rh_ref"]) / 10.0 if rh is not None and m.get("beta") is not None else 0.0
        v = math.exp(m["a"] + m["b"] * t + (m.get("beta") or 0.0) * x)
        b = int(math.floor((t if t_out < m["t_lo"] else t_out) / BIN))      # colder than measured: the coldest band
        share = m.get("share") or {}
        if str(b) in share:
            v *= share[str(b)]
        elif share and b > max(int(k) for k in share):
            v *= share[str(max(int(k) for k in share))]
        return v
    d = {int(b): v for b, v in m["drift"].items()}
    b = int(math.floor(t_out / BIN))
    if b in d:
        return d[b]
    lower = [k for k in d if k < b]
    upper = [k for k in d if k > b]
    if lower and upper:
        lo, hi = max(lower), min(upper)
        return d[lo] + (d[hi] - d[lo]) * (b - lo) / (hi - lo)
    if upper and t_out < 0:                  # colder than seen: keep the coldest known drift (not 0: frost goes on)
        return d[min(upper)]
    return 0.0                               # warmer than seen: no frost


def minutes_between(m: dict, t_out: float, q: float, rh: float | None = None) -> float | None:
    """Predicted running minutes between defrosts at this outdoor temperature and heat output."""
    if q <= 0:
        return None
    margin = t_out + m["c0"] + m["c1"] * q - line(t_out)         # clean pipe above the defrost line (K)
    if margin <= 0:
        return MIN_HEAT_MIN + BELOW_MIN
    drift = _drift_at(m, t_out, rh) * (q / m["q_ref"]) ** m["delta"] if m["q_ref"] > 0 else 0.0
    if drift <= 1e-3:
        return None
    return max(MIN_HEAT_MIN, margin / drift * 60) + BELOW_MIN


def rate_per_h(m: dict, t_out: float, q: float, rh: float | None = None) -> float:
    mins = minutes_between(m, t_out, q, rh)
    return 60.0 / mins if mins else 0.0


def minutes_to_next(m: dict | None, pipe: float | None, t_out: float | None, q: float | None,
                    heating_min: float | None, rh: float | None = None) -> float | None:
    """Live estimate: minutes until the next defrost from the current pipe temperature."""
    if not m or pipe is None or t_out is None or not q or q <= 0:
        return None
    drift = _drift_at(m, t_out, rh) * (q / m["q_ref"]) ** m["delta"]
    margin = pipe - line(t_out)
    wait = max(0.0, MIN_HEAT_MIN - (heating_min or 0.0))
    if margin <= 0:
        return wait + BELOW_MIN
    if drift <= 1e-3:
        return None
    return max(wait, margin / drift * 60) + BELOW_MIN


def replay_intervals(timeline: list[tuple[float, str, object]], until: float | None = None) -> IntervalRecorder:
    """Running intervals from recorded state changes (keys: pipe, outdoor_hp, t_out, freq, heat_kw,
    defrost, valve, pump, outlet, inlet)."""
    from .defrost import is_defrost_state, net_heat_kw
    rec, cur = IntervalRecorder(), {}
    for ts, key, value in timeline:
        if until is not None and ts >= until:
            break
        if key == "defrost":
            cur[key] = is_defrost_state(value)
        elif key == "valve":
            cur[key] = str(value).lower() == "tank"
        else:
            try:
                cur[key] = float(value)
            except (TypeError, ValueError):
                cur[key] = None
        freq, heat = cur.get("freq"), cur.get("heat_kw")
        running = (freq > 1) if freq is not None else (heat is not None and heat > 0.2)
        q = net_heat_kw(cur.get("pump"), cur.get("outlet"), cur.get("inlet")) or heat
        t_out = cur.get("t_out")                    # real outdoor (the defrost rule follows it, not a lowered reading)
        rec.sample(ts, running, bool(cur.get("defrost")), bool(cur.get("valve")), cur.get("pipe"), t_out, q,
                   cur.get("rh"), freq if running else None)
    return rec
