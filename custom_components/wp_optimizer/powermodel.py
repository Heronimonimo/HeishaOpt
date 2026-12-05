"""The heat pump's electricity per compressor frequency and condensing pressure, for *Power limit now*:
P = a + Hz · (b + c · p_high), P in kW, p_high the high pressure (HeishaMon TOP64) in MPa. Physics: the compressor's
power is its mass flow (∝ frequency) times the compression work, which rises with the condensing pressure; a is the
fixed part (fan, electronics). Fitted on the 5-minute statistics of steady running (no hot water, frequency within
STEADY_HZ over the five minutes). On the developer's unit (1592 periods, 19-48 Hz, 1.6-3.4 MPa) it predicted the S0
power within 2.0 % (16 W); the plan's route (the heat at that frequency ÷ the table COP) within 7.6 % (50 W)."""
from __future__ import annotations

import math

from .config import CFG

_M = CFG["power_model"]
STEADY_HZ = _M["steady_hz"]          # Hz: a 5-minute period counts as steady with the frequency within this
MIN_HZ = _M["min_hz"]                # Hz: ... and above this all five minutes
MIN_ROWS = _M["min_rows"]            # periods needed for a fit ...
MIN_SPREAD_HZ = _M["min_spread_hz"]  # ... spanning at least this many Hz (10th to 90th percentile)
DHW_MAX_KW = CFG["fit"]["dhw_max_kw"]


def fit_power_model(rows5: list[dict]) -> dict | None:
    """{"a", "b", "c", "n", "rmse_w", "hz": [lo, hi], "p_mpa": [lo, hi]} or None (too few steady periods, too narrow a
    range, or no pressure readings). rows5: 5-minute rows with f, fmin, fmax, pel (kW), hp_p (kPa), dhw."""
    pts = []
    for r in rows5:
        f, lo, hi, pel, pr = r.get("f"), r.get("fmin"), r.get("fmax"), r.get("pel"), r.get("hp_p")
        if None in (f, lo, hi, pel, pr) or lo < MIN_HZ or hi - lo > STEADY_HZ or pr <= 0 or pel <= 0.05:
            continue
        if (r.get("dhw") or 0.0) > DHW_MAX_KW:
            continue
        pts.append((f, pr / 1000.0, pel))
    if len(pts) < MIN_ROWS:
        return None
    hz = sorted(p[0] for p in pts)
    if hz[int(0.9 * (len(hz) - 1))] - hz[int(0.1 * (len(hz) - 1))] < MIN_SPREAD_HZ:
        return None
    X = [[1.0, f, f * p] for f, p, _ in pts]
    y = [e for *_, e in pts]
    n = 3
    M = [[sum(x[i] * x[j] for x in X) for j in range(n)] for i in range(n)]
    v = [sum(x[i] * yy for x, yy in zip(X, y)) for i in range(n)]
    for i in range(n):
        piv = max(range(i, n), key=lambda r_: abs(M[r_][i]))
        if abs(M[piv][i]) < 1e-12:
            return None
        M[i], M[piv], v[i], v[piv] = M[piv], M[i], v[piv], v[i]
        for r_ in range(i + 1, n):
            k = M[r_][i] / M[i][i]
            for c_ in range(i, n):
                M[r_][c_] -= k * M[i][c_]
            v[r_] -= k * v[i]
    c = [0.0] * n
    for i in reversed(range(n)):
        c[i] = (v[i] - sum(M[i][j] * c[j] for j in range(i + 1, n))) / M[i][i]
    a, b, cc = c
    rmse = math.sqrt(sum((a + f * (b + cc * p) - e) ** 2 for f, p, e in pts) / len(pts))
    ps = sorted(p[1] for p in pts)
    return {"a": round(a, 5), "b": round(b, 6), "c": round(cc, 6), "n": len(pts), "rmse_w": round(rmse * 1000),
            "hz": [round(hz[0], 1), round(hz[-1], 1)], "p_mpa": [round(ps[0], 3), round(ps[-1], 3)]}


def power_at(model: dict, hz: float, p_kpa: float) -> float:
    """Expected electricity (kW) at frequency hz and high pressure p_kpa."""
    return model["a"] + hz * (model["b"] + model["c"] * p_kpa / 1000.0)
