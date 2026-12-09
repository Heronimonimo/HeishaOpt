"""Maximum heat output from the compressor's frequency limit.

The heat pump limits its compressor frequency by its *own* outdoor reading (which an alternative
outdoor sensor can lower, to unlock more power). The output at each limit is learned from hours
the compressor sat at it:

    Q_max = A[f_limit] + b · T_out        (T_out: the real outdoor temperature)

Frequency steps (reading in whole °C, reading <= threshold -> limit): known for the WH-MDC05J3E5, learned
from the history for other models (`learn_steps`). During a defrost the compressor runs above the
limit; right after it, the limit applies again.
"""
from __future__ import annotations

import math

from .config import CFG

_C = CFG["capacity"]
DHW_MAX_KW = CFG["fit"]["dhw_max_kw"]       # an hour with more hot-water heat is left out

# Known steps (WH-MDC05J3E5, 5 kW J-series monobloc: confirmed on its history). Larger models have
# other steps: they are learned from the history (learn_steps).
FREQ_STEPS: dict[str, list[tuple[float | None, float]]] = {
    "MDC05J3E5": [(-11, 69.0), (-4, 59.0), (4, 47.0), (None, 35.0)],
}
LEARN_MAX_READING = _C["learn_max_reading"]  # warmer readings: hardly any heating demand, the tops say nothing about the limit
LEARN_TOL_HZ = _C["learn_tol_hz"]            # tops within this count as the same
LEARN_MIN_BANDS = _C["learn_min_bands"]      # a step seen in fewer bands is not trusted
FIT_ABOVE_HZ = _C["fit_above_hz"]            # an hour at a limit: its maximum at most this above it
FIT_MIN_HEAT_KW = _C["fit_min_heat_kw"]      # heating hours only
SLOPE_RANGE = tuple(_C["slope_range"])       # kW/K: the shared slope is clamped to this ...
SLOPE_MIN_TEMPS = _C["slope_min_temps"]      # ... and fitted over at least this many whole-degree temperatures


def _ok(*v) -> bool:
    return all(x is not None and isinstance(x, (int, float)) and math.isfinite(x) for x in v)


def freq_limit(steps: list | None, reading: float | None) -> float | None:
    if not steps or not _ok(reading):
        return None
    r = round(reading)
    for th, hz in steps:
        if th is None or r <= th:
            return hz
    return None


def learn_steps(rows: list[dict], min_hours: int = _C["learn_min_hours"], floor_hz: float = _C["learn_floor_hz"],
                keep_hz: float = _C["learn_keep_hz"]) -> list | None:
    """Frequency steps from hourly history (hp_out: the heat pump's reading; f/fmin/fmax: compressor Hz).
    Per whole-degree reading the top: the highest frequency (±1 Hz) the compressor held through at
    least `min_hours` hours (mean within keep_hz of the max). The limit never rises with a warmer
    reading, so each band gets the highest top at that reading or warmer. A step seen in only one
    band is not trusted (a warm band's top is usually just the demand): its bands take the colder
    step. On the 5 kW this gives 59 Hz up to −5, 49 up to 4, 35 above (known: 69/59/47/35)."""
    bands: dict[int, list[int]] = {}
    for r in rows:
        if not _ok(r.get("hp_out"), r.get("f"), r.get("fmin"), r.get("fmax")):
            continue
        if (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) or r.get("heater") or r["hp_out"] > LEARN_MAX_READING + 0.5:
            continue
        if r["fmax"] < floor_hz or r["f"] < r["fmax"] - keep_hz or r["fmin"] < r["fmax"] - 2 * keep_hz:
            continue
        bands.setdefault(round(r["hp_out"]), []).append(round(r["fmax"]))
    top = {}
    for b, hz in bands.items():
        for h in sorted(set(hz), reverse=True):
            if sum(1 for x in hz if abs(x - h) <= LEARN_TOL_HZ) >= min_hours:
                top[b] = h
                break
    if not top:
        return None
    lim, run = {}, 0
    for b in sorted(top, reverse=True):
        run = max(run, top[b])
        lim[b] = run
    groups: list[list] = []                            # [[hz, [bands]]] cold to warm
    for b in sorted(lim):
        if groups and groups[-1][0] == lim[b]:
            groups[-1][1].append(b)
        else:
            groups.append([lim[b], [b]])
    kept = [g for i, g in enumerate(groups)
            if i == 0 or sum(1 for b in g[1] if abs(top[b] - g[0]) <= LEARN_TOL_HZ) >= LEARN_MIN_BANDS]
    steps = [(g[1][-1] if i < len(kept) - 1 else None, float(g[0])) for i, g in enumerate(kept)]
    # thresholds: the warmest band of each kept step, extended over dropped warmer bands
    for i in range(len(kept) - 1):
        nxt_cold = min(kept[i + 1][1])
        steps[i] = (nxt_cold - 1, steps[i][1])
    return steps


def fit_capacity(rows: list[dict], steps: list | None, min_hours: int = _C["fit_min_hours"],
                 tol_hz: float = _C["fit_tol_hz"]) -> dict | None:
    """rows: hourly, with q (heat kW), out (real outdoor), hp_out (the heat pump's own reading),
    fmin/fmax (compressor Hz), optional dhw/heater. Uses heating hours where the compressor sat at
    the limit for the reading the whole hour. Returns {"levels": {Hz: A}, "slope": b, "hours": ...},
    without "levels" when no level has min_hours."""
    if not steps:
        return None
    sel = []
    for r in rows:
        if not _ok(r.get("q"), r.get("out"), r.get("hp_out"), r.get("fmin"), r.get("fmax")):
            continue
        if r["q"] <= FIT_MIN_HEAT_KW or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) or r.get("heater"):
            continue
        hz = freq_limit(steps, r["hp_out"])
        if hz and r["fmin"] >= hz - tol_hz and r["fmax"] <= hz + FIT_ABOVE_HZ:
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
    slope = coef[-1] if coef and len({round(r["out"]) for _, r in use}) >= SLOPE_MIN_TEMPS else 0.0
    slope = min(SLOPE_RANGE[1], max(SLOPE_RANGE[0], slope))
    vals = {}
    for l in levels:                                  # level values for the (possibly clamped) slope
        d = [r["q"] - slope * r["out"] for hz, r in use if hz == l]
        vals[str(int(l))] = sum(d) / len(d)
    flows = [r["flow"] for _, r in use if _ok(r.get("flow"))]
    out.update(levels=vals, slope=slope, flow_ref=round(sum(flows) / len(flows), 1) if flows else None)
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


def alt_reading(t_real: float | None, a: float, b: float) -> float | None:
    """The heat pump's outdoor reading with the alternative sensor on at a real outdoor temperature T: T + a + b·T
    (settings *Alternative sensor: offset at 0 °C* a and *slope* b; the developer's unit: −6.0 K, −0.16 K/K)."""
    return None if t_real is None else t_real + a + b * t_real


def alt_real(reading: float | None, a: float, b: float) -> float | None:
    """The real outdoor temperature behind a reading taken with the alternative sensor on: (reading − a) / (1 + b)."""
    return None if reading is None or 1.0 + b == 0 else (reading - a) / (1.0 + b)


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
        if self.state is not None and self.source != "reported (no reading)":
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


def plan_limit(steps: list | None, reading: float | None) -> float | None:
    """The frequency limit the plan counts on at an expected reading: judged PLAN_MARGIN_K warmer, so a step is
    only counted on half a degree inside it (the reading is whole degrees; near a step the forecast decides)."""
    return freq_limit(steps, None if reading is None else reading + PLAN_MARGIN_K)
ALT_HZ_MARGIN = _C["alt_hz_margin"]
ALT_LEAD_S = _C["alt_lead_s"]
ALT_HOLD_S = _C["alt_hold_s"]
ALT_MIN_ON_S = _C["alt_min_on_s"]


def alt_need(steps: list | None, hz: float | None, r_off: float | None, r_on: float | None) -> bool | None:
    """Whether the alternative sensor is needed for the wanted frequency hz: the heat pump limits its frequency by
    its outdoor reading (steps: [(reading up to, Hz), ...]); without the sensor that reading is r_off, with it
    r_on (about 5 K lower). Judged ALT_MARGIN_K warmer (a reading just below a step can tip over it) and with
    ALT_HZ_MARGIN; only when the sensor gives a higher limit. None: not known."""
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
            self.reason = (f"needed {'now' if soon[0] <= now else 'within ' + str(round((soon[0] - now) / 60)) + ' min'}"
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
