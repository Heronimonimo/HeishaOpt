"""Fitting the refrigerant model (refrigerant.py) on the heat pump's own steady periods: weighted least squares by a
projected Levenberg–Marquardt (bounds by projection: a parameter at a bound whose gradient pushes it outwards is held
for that step; pinned parameters never move), with soft priors. The machine hardly changes, so the fit may use all
valid history; the rows are sampled evenly over outdoor-temperature bands so the many mild hours do not dominate.
A warm start from the last fit converges in a few steps. Pure Python."""
from __future__ import annotations

import math
import random
from typing import Callable

from . import refrigerant as RF
from .hydraulics import pump_kw

BANDS = ((-30, 0), (0, 3), (3, 6), (6, 9), (9, 12), (12, 40))   # °C: outdoor-temperature bands for the sample


def sample_rows(rows: list[dict], n: int = 480, seed: int = 3) -> list[dict]:
    """At most n rows, spread evenly over the outdoor-temperature bands."""
    rnd = random.Random(seed)
    per = max(1, n // len(BANDS))
    out = []
    for lo, hi in BANDS:
        b = [r for r in rows if lo <= r["out"] < hi]
        out += rnd.sample(b, min(per, len(b)))
    return out


def _free() -> list[str]:
    return [k for k, (_, lo, hi, _) in RF.PARAMS.items() if lo < hi]


def to_z(p: dict) -> dict:
    z = {}
    for k in _free():
        x0, lo, hi, sc = RF.PARAMS[k]
        z[k] = math.log(max(1e-12, p[k]) / x0) if sc == "log" else (p[k] - x0) / sc
    return z


def from_z(z: dict, base: dict) -> dict:
    p = dict(base)
    for k, v in z.items():
        x0, lo, hi, sc = RF.PARAMS[k]
        x = x0 * math.exp(max(-30.0, min(30.0, v))) if sc == "log" else x0 + v * sc
        p[k] = min(hi, max(lo, x))
    return p


def clip(p: dict) -> dict:
    q = dict(p)
    for k, (x0, lo, hi, _) in RF.PARAMS.items():
        q[k] = min(hi, max(lo, q.get(k, x0)))
    return q


def residual_vector(p: dict, rows: list[dict]) -> list[float]:
    n = max(1, len(rows))
    r = []
    for row in rows:
        r += [v / math.sqrt(n) for v in RF.residuals(p, row, pump_kw(row["lpm"]))]
    for k, (mu, sd) in RF.PRIORS.items():
        r.append((p[k] - mu) / sd)
    return r


def _solve(A: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    M = [row[:] + [bb] for row, bb in zip(A, b)]
    for i in range(n):
        piv = max(range(i, n), key=lambda k: abs(M[k][i]))
        M[i], M[piv] = M[piv], M[i]
        if abs(M[i][i]) < 1e-15:
            raise ZeroDivisionError
        for k in range(i + 1, n):
            f = M[k][i] / M[i][i]
            for j in range(i, n + 1):
                M[k][j] -= f * M[i][j]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (M[i][n] - sum(M[i][j] * x[j] for j in range(i + 1, n))) / M[i][i]
    return x


def fit(rows: list[dict], start: dict | None = None, iters: int = 30, h: float = 1e-3,
        log: Callable[[str], None] | None = None) -> tuple[dict, float]:
    """Fit the free parameters on the rows (steady periods); returns (parameters, cost = Σ residual²)."""
    p = clip(start or RF.defaults())
    z = to_z(p)
    keys = list(z)
    r = residual_vector(p, rows)
    f = sum(v * v for v in r)
    lam, fails = 1e-2, 0
    for it in range(iters):
        J = {}
        for k in keys:
            zz = dict(z)
            zz[k] += h
            rk = residual_vector(from_z(zz, p), rows)
            J[k] = [(a - b) / h for a, b in zip(rk, r)]
        g = {k: sum(a * b for a, b in zip(J[k], r)) for k in keys}
        free = []
        for k in keys:
            _, lo, hi, _ = RF.PARAMS[k]
            at_lo, at_hi = p[k] <= lo + 1e-12, p[k] >= hi - 1e-12
            if (at_lo and g[k] > 0) or (at_hi and g[k] < 0):
                continue                               # at a bound and pushed outwards: hold for this step
            if sum(v * v for v in J[k]) > 1e-12:
                free.append(k)
        JTJ = [[sum(a * b for a, b in zip(J[i], J[j])) for j in free] for i in free]
        JTr = [g[k] for k in free]
        improved = False
        for _ in range(14):
            A = [[JTJ[a][b] + (lam * (JTJ[a][a] + 1e-9) if a == b else 0.0) for b in range(len(free))]
                 for a in range(len(free))]
            try:
                dz = _solve(A, [-v for v in JTr])
            except ZeroDivisionError:
                lam *= 10
                continue
            zn = dict(z)
            for k, d in zip(free, dz):
                zn[k] += max(-1.0, min(1.0, d))
            pn = from_z(zn, p)
            zn = to_z(pn)
            rn = residual_vector(pn, rows)
            fn = sum(v * v for v in rn)
            if fn < f - 1e-9:
                p, z, r, f = pn, zn, rn, fn
                lam = max(1e-6, lam / 3)
                improved = True
                break
            lam *= 4
        if log:
            log(f"refrigerant fit step {it + 1}: cost {f:.3f}, {len(free)}/{len(keys)} free")
        if not improved:
            fails += 1
            lam = 1e-2
            if fails >= 3:
                break
        else:
            fails = 0
    return p, f


def score(p: dict, rows: list[dict]) -> dict:
    """Mean error (bias) and RMS of the electricity (S0) and heat on rows, kW."""
    ep, eq = [], []
    for row in rows:
        pt = RF.heating(p, row["f"], row["inlet"], row["lpm"], row["out"], row.get("rh"), row.get("fan"))
        ep.append(pt.power_kw + pump_kw(row["lpm"]) - row["pel"])
        eq.append(pt.heat_kw - row["q"])
    n = max(1, len(rows))
    rms = lambda v: math.sqrt(sum(e * e for e in v) / n)
    return {"n": len(rows), "power_bias": sum(ep) / n, "power_rms": rms(ep), "heat_bias": sum(eq) / n, "heat_rms": rms(eq)}
