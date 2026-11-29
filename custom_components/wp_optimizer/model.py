"""Thermal models of the house and the heat pump, fitted on hourly statistics.

Pure Python (no numpy) so it runs anywhere and can be tested outside Home Assistant.

House (1R1C with wind and sun), per hour k:
    C·dT/dt = (H + Hw·wind)·(T_out − T) + Q + g·I + q0
Heat pump COP:
    COP = k·COP_carnot(T_flow, T_out) + d·defrost_zone(T_out) + m
Emitters (underfloor / fancoils):
    Q = U · (T_flow − T_room)^n
Capacity (settings from the spec sheet, not fitted):
    Q_max(T_out) = qmax0 + qmax1·T_out,   Q_min fixed
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math


# ----------------------------------------------------------------- linear algebra
def _solve_normal(X: list[list[float]], y: list[float]):
    """Least squares via normal equations. Returns (coef, stderr, r2, rmse) or None."""
    n, p = len(X), len(X[0]) if X else 0
    if n <= p + 2:
        return None
    A = [[sum(X[r][i] * X[r][j] for r in range(n)) for j in range(p)] for i in range(p)]
    b = [sum(X[r][i] * y[r] for r in range(n)) for i in range(p)]
    inv = _invert(A)
    if inv is None:
        return None
    coef = [sum(inv[i][j] * b[j] for j in range(p)) for i in range(p)]
    pred = [sum(c * x for c, x in zip(coef, row)) for row in X]
    res = [yi - pi for yi, pi in zip(y, pred)]
    sse = sum(r * r for r in res)
    my = sum(y) / n
    sst = sum((yi - my) ** 2 for yi in y)
    sigma2 = sse / (n - p)
    se = [math.sqrt(max(0.0, sigma2 * inv[i][i])) for i in range(p)]
    r2 = 1 - sse / sst if sst > 0 else 0.0
    return coef, se, r2, math.sqrt(sse / n)


def _invert(A: list[list[float]]):
    n = len(A)
    M = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(A)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[piv][c]) < 1e-12:
            return None
        M[c], M[piv] = M[piv], M[c]
        f = M[c][c]
        M[c] = [v / f for v in M[c]]
        for r in range(n):
            if r != c and M[r][c] != 0:
                g = M[r][c]
                M[r] = [a - g * b for a, b in zip(M[r], M[c])]
    return [row[n:] for row in M]


def _ok(*v) -> bool:
    return all(x is not None and isinstance(x, (int, float)) and math.isfinite(x) for x in v)


def _pct(vals: list[float], q: float) -> float:
    s = sorted(vals)
    if not s:
        return math.nan
    i = (len(s) - 1) * q
    lo, hi = math.floor(i), math.ceil(i)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)


# ----------------------------------------------------------------- parameters
@dataclass
class Params:
    """Model parameters used by the optimiser (all editable in HA)."""
    heat_loss: float = 0.15          # H, kW/K
    heat_loss_wind: float = 0.002    # Hw, kW/K per km/h
    thermal_mass: float = 6.0        # C, kWh/K
    sun_gain: float = 0.004          # g, kW per W/m²
    internal_gain: float = 0.3       # q0, kW
    cop_k: float = 0.45              # fraction of Carnot
    cop_defrost: float = -0.4        # COP change in the defrost zone
    cop_m: float = 0.3
    emitter_u: float = 0.35          # kW per K^n
    emitter_n: float = 1.1
    qmin: float = 1.2                # kW heat, lowest modulation
    qmax0: float = 5.0               # kW heat at 0 °C outdoor
    qmax1: float = 0.08              # kW per K outdoor

    def as_dict(self) -> dict:
        return asdict(self)


def cop_carnot(t_flow: float, t_out: float) -> float:
    tc = t_flow + 273.15 + 3.0       # condensing a few K above flow
    te = t_out + 273.15 - 5.0        # evaporating a few K below ambient
    return tc / max(3.0, tc - te)


def defrost_zone(t_out: float) -> float:
    """1 around +1 °C (most defrosts), 0 below −5 and above +7."""
    return max(0.0, 1.0 - abs(t_out - 1.0) / 6.0)


def cop(p: Params, t_flow: float, t_out: float) -> float:
    v = p.cop_k * cop_carnot(t_flow, t_out) + p.cop_defrost * defrost_zone(t_out) + p.cop_m
    return min(8.0, max(1.0, v))


def flow_for(p: Params, q: float, t_room: float) -> float:
    """Flow temperature needed to deliver q kW into the house."""
    if q <= 0:
        return t_room
    return t_room + (q / max(1e-6, p.emitter_u)) ** (1.0 / max(0.5, p.emitter_n))


def qmax(p: Params, t_out: float) -> float:
    return max(p.qmin, p.qmax0 + p.qmax1 * t_out)


def room_step(p: Params, t: float, q: float, t_out: float, wind: float, irr: float, dt_h: float) -> float:
    h = p.heat_loss + p.heat_loss_wind * wind
    return t + dt_h * (h * (t_out - t) + q + p.sun_gain * irr + p.internal_gain) / p.thermal_mass


# ----------------------------------------------------------------- fitting
@dataclass
class FitResult:
    ok: bool = False
    message: str = ""
    params: dict = field(default_factory=dict)       # fitted values (subset of Params)
    stderr: dict = field(default_factory=dict)
    house_r2: float = math.nan
    house_rmse_24h: float = math.nan                 # K, free-running 24 h simulation
    cop_r2: float = math.nan
    hours_house: int = 0
    hours_cop: int = 0
    validation: list = field(default_factory=list)   # [[ts, measured, simulated], ...] last 7 days
    cop_points: list = field(default_factory=list)   # [[t_out, cop_measured, cop_model], ...]
    observed_q: dict = field(default_factory=dict)   # kW heat percentiles (information)


def fit_all(rows: list[dict], defaults: Params) -> FitResult:
    """rows: hourly dicts sorted by ts with keys
    ts, room, out, wind, irr, q (kW heat), pel (kW el), dhw (kW), flow (°C outlet)."""
    res = FitResult()
    msgs = []
    p = Params(**defaults.as_dict())

    # ---- house: ΔT_k = a1·(To−T) + a2·w·(To−T) + b0·Q_k + b1·Q_{k-1} + c·I + d
    X, y, idx = [], [], []
    for k in range(1, len(rows) - 1):
        r0, r1, rp = rows[k], rows[k + 1], rows[k - 1]
        if r1["ts"] - r0["ts"] != 3600 or r0["ts"] - rp["ts"] != 3600:
            continue
        w = r0.get("wind") if _ok(r0.get("wind")) else 0.0
        irr = r0.get("irr") if _ok(r0.get("irr")) else 0.0
        if not _ok(r0["room"], r1["room"], r0["out"], r0["q"], rp["q"]):
            continue
        d = r0["out"] - r0["room"]
        X.append([d, w * d, r0["q"], rp["q"], irr, 1.0])
        y.append(r1["room"] - r0["room"])
        idx.append(k)
    res.hours_house = len(X)
    sol = _solve_normal(X, y) if len(X) >= 72 else None
    if sol is None:
        msgs.append(f"house: too little data ({len(X)} usable hours, need 72)")
    else:
        (a1, a2, b0, b1, c, d), se, r2, _ = sol
        bsum = b0 + b1
        if bsum <= 0 or a1 <= 0:
            msgs.append("house: no physical solution (heat or loss coefficient ≤ 0); "
                        "data has too little variation")
        else:
            C = 1.0 / bsum
            p.thermal_mass, p.heat_loss = C, a1 * C
            p.heat_loss_wind, p.sun_gain, p.internal_gain = a2 * C, c * C, d * C
            res.house_r2 = r2
            res.stderr.update(heat_loss=se[0] * C, heat_loss_wind=se[1] * C,
                              thermal_mass=C * C * math.sqrt(se[2] ** 2 + se[3] ** 2),
                              sun_gain=se[4] * C, internal_gain=se[5] * C)
            res.params.update(heat_loss=p.heat_loss, heat_loss_wind=p.heat_loss_wind,
                              thermal_mass=p.thermal_mass, sun_gain=p.sun_gain,
                              internal_gain=p.internal_gain)
            res.house_rmse_24h, res.validation = _validate(rows, p)

    # ---- COP: rows with real heating and no DHW
    Xc, yc, pts = [], [], []
    for r in rows:
        if not _ok(r["q"], r["pel"], r["out"], r["flow"]):
            continue
        if r["q"] < 0.3 or r["pel"] < 0.1 or (_ok(r.get("dhw")) and r["dhw"] > 0.05):
            continue
        cm = r["q"] / r["pel"]
        if not 0.8 < cm < 10:
            continue
        Xc.append([cop_carnot(r["flow"], r["out"]), defrost_zone(r["out"]), 1.0])
        yc.append(cm)
        pts.append((r["out"], cm))
    res.hours_cop = len(Xc)
    solc = _solve_normal(Xc, yc) if len(Xc) >= 48 else None
    if solc is None:
        msgs.append(f"COP: too little data ({len(Xc)} usable hours, need 48)")
    else:
        (k, dz, m), se, r2, _ = solc
        if k <= 0:
            msgs.append("COP: no physical solution (Carnot factor ≤ 0)")
        else:
            p.cop_k, p.cop_defrost, p.cop_m = k, dz, m
            res.cop_r2 = r2
            res.stderr.update(cop_k=se[0], cop_defrost=se[1], cop_m=se[2])
            res.params.update(cop_k=k, cop_defrost=dz, cop_m=m)
            res.cop_points = [[round(r["out"], 1), round(r["q"] / r["pel"], 2),
                               round(cop(p, r["flow"], r["out"]), 2)]
                              for r in rows if _ok(r["q"], r["pel"], r["out"], r["flow"])
                              and r["q"] >= 0.3 and r["pel"] >= 0.1
                              and not (_ok(r.get("dhw")) and r["dhw"] > 0.05)
                              and 0.8 < r["q"] / r["pel"] < 10][-500:]

    # ---- emitters: log Q = log U + n·log(T_flow − T_room)
    Xe, ye = [], []
    for r in rows:
        if _ok(r["q"], r["flow"], r["room"]) and r["q"] >= 0.3 and r["flow"] - r["room"] > 1:
            Xe.append([math.log(r["flow"] - r["room"]), 1.0])
            ye.append(math.log(r["q"]))
    sole = _solve_normal(Xe, ye) if len(Xe) >= 48 else None
    if sole is None:
        msgs.append(f"emitters: too little data ({len(Xe)} hours)")
    else:
        (n, lu), se, _, _ = sole
        if not 0.9 <= n <= 1.6:
            n = defaults.emitter_n                     # fix exponent, fit U only
            lu = sum(yy - n * xx[0] for xx, yy in zip(Xe, ye)) / len(Xe)
        p.emitter_n, p.emitter_u = n, math.exp(lu)
        res.params.update(emitter_n=p.emitter_n, emitter_u=p.emitter_u)

    # ---- capacity is NOT fitted: operating data shows what was asked, not what the
    # heat pump can do. Report observed hourly heat output as information only.
    qs = [r["q"] for r in rows if _ok(r["q"]) and r["q"] >= 0.3
          and not (_ok(r.get("dhw")) and r["dhw"] > 0.05)]
    if qs:
        res.observed_q = {"p05": round(_pct(qs, 0.05), 2), "p50": round(_pct(qs, 0.5), 2),
                          "p95": round(_pct(qs, 0.95), 2), "max": round(max(qs), 2)}

    res.ok = "heat_loss" in res.params
    res.message = "; ".join(msgs) if msgs else "ok"
    return res


def _validate(rows: list[dict], p: Params):
    """Free-running simulation, reset to the measurement every 24 h. Returns (rmse, series)."""
    err, series = [], []
    t_sim = None
    for k, r in enumerate(rows):
        if not _ok(r["room"], r["out"], r["q"]):
            t_sim = None
            continue
        if t_sim is None or k % 24 == 0 or (k and r["ts"] - rows[k - 1]["ts"] != 3600):
            t_sim = r["room"]
        else:
            err.append(t_sim - r["room"])
        series.append([r["ts"], round(r["room"], 2), round(t_sim, 2)])
        w = r["wind"] if _ok(r.get("wind")) else 0.0
        irr = r["irr"] if _ok(r.get("irr")) else 0.0
        t_sim = room_step(p, t_sim, r["q"], r["out"], w, irr, 1.0)
    rmse = math.sqrt(sum(e * e for e in err) / len(err)) if err else math.nan
    return rmse, series[-168:]
