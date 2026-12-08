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
    """The rows for the fit, balanced over the outdoor-temperature bands (so the many mild hours do not drown the few
    cold ones). Up to n rows: all of them, each weighted (_w, mean 1) by 1 / its band's count; more: sampled evenly
    per band, a band's unused share passed on to the others (all bands then weigh about the same)."""
    bands = [[r for r in rows if lo <= r["out"] < hi] for lo, hi in BANDS]
    bands = [b for b in bands if b]
    if not bands:
        return []
    if len(rows) <= n:                                 # few rows (e.g. a new install's 5-minute data): keep them all
        k = len(bands)
        out = []
        for b in bands:
            w = len(rows) / (k * len(b))
            out += [{**r, "_w": w} for r in b]
        return out
    rnd = random.Random(seed)
    out, left = [], n
    for i, b in enumerate(sorted(bands, key=len)):     # the sparse bands first, their unused share to the rest
        per = left // (len(bands) - i)
        take = rnd.sample(b, min(per, len(b)))
        out += take
        left -= len(take)
    return out


KF_RANGE = (0.8, 1.2)       # the flow sensor's calibration per period


def period(ts: float) -> str:
    """The half-year a row belongs to: the flow-sensor calibration is fitted per period."""
    import datetime as _dt
    d = _dt.datetime.fromtimestamp(ts, _dt.timezone.utc)
    return f"{d.year}{'a' if d.month <= 6 else 'b'}"


REF = dict(hz=(19.0, 24.0), out=(4.0, 9.0), outlet=(29.0, 34.0))   # the reference operating point for calibration
MIN_REF_ROWS = 30


def flow_calibration(rows: list[dict]) -> dict:
    """The flow sensor's factor per period from a fixed operating point, independent of the model: the measured heat
    per Hz at the reference point, the latest period = 1 (true flow = measured × factor). A period with too few
    reference rows gets 1. Fitting these freely lets the fit use them as knobs; this keeps them a calibration."""
    ref = {}
    for r in rows:
        if "ts" not in r or not (REF["hz"][0] <= r["f"] <= REF["hz"][1] and REF["out"][0] <= r["out"] <= REF["out"][1]
                                 and REF["outlet"][0] <= r["flow"] <= REF["outlet"][1]):
            continue
        ref.setdefault(period(r["ts"]), []).append(r["q"] / r["f"])
    grps = sorted({period(r["ts"]) for r in rows if "ts" in r})
    med = {g: sorted(v)[len(v) // 2] for g, v in ref.items() if len(v) >= MIN_REF_ROWS}
    last = next((g for g in reversed(grps) if g in med), None)
    if last is None:
        return {g: 1.0 for g in grps}
    return {g: min(KF_RANGE[1], max(KF_RANGE[0], med[last] / med[g])) if g in med else 1.0 for g in grps}


KF_FREE = False             # test: the flow/heat measurement's gain per period free (prior 1 ± KF_PRIOR_SD), the latest pinned
KF_PRIOR_SD = 0.03
KF_PIN_LAST = True         # with KF_FREE: the latest period pinned at 1 (False: all free, the physics sets the scale)
# the compressor's datasheet point (Panasonic 9KD240, P-JIS, 57.5 Hz: 6845 W, 2489 W): backed out at plausible P-JIS
# conditions, volumetric efficiency 0.76-0.82 and overall 0.62-0.64; a band (free within, steep outside). Weight 0: off.
COMP_SPEC = {"hz": 57.5, "te": 7.0, "tc": 54.2, "t_suc": 26.0, "ev": (0.74, 0.84), "eo": (0.60, 0.66)}
COMP_WEIGHT = 0.0
# physical ranges from specs and literature (free within, steep outside: 1 per 5 % of the range beyond it). Off: {}.
SPEC_BANDS_ON = False
SPEC_BANDS = {
    "kinv": (0.02, 0.07),   # inverter + PFC of a 1-3 kW drive: 93-98 % efficient
    "sh":   (0.5, 8.0),     # K: suction superheat under the electronic expansion valve
    "ksh":  (0.003, 0.02),  # kW/K: a rotary compressor's shell (~0.5 m², 10-30 W/m²K with the fan)
    "dpd":  (40.0, 500.0),  # MPa/(kg/s)²: 0.01-0.1 MPa discharge-line drop at 0.015 kg/s
    "offe": (-1.0, 1.0),    # K: NTC sensors, ±1 K class
    "offl": (-1.5, 1.5),
}
# the water side of the plate exchanger (36 brazed plates, 68.3 × 121 × 333 mm, ~1.0 m²; at 15 l/min ~0.09 m/s in 18
# channels of 1.4 mm, Re ~330: h 3000-7000 W/m²K): with SPEC_BANDS_HEX on
SPEC_BANDS_HEX = {"uaw": (2.5, 8.0)}
SPEC_BANDS_COIL = {"uac": (0.5, 1.8)}   # kW/K at 520 rpm: 2 rows × 30 × 17 FPI, 762 × 874 mm, ~35 m² of fin (with SPEC_BANDS_HEX_ON)
SPEC_BANDS_HEX_ON = False
UNPIN: dict = {}            # name → (low, high): parameters freed for a fit (tests of new physics)


def _spec(rows: list[dict] | None = None) -> dict:
    """The model's parameters plus one flow-sensor factor per period in the rows, pinned at its calibration."""
    spec = dict(RF.PARAMS)
    for k, (lo, hi) in UNPIN.items():
        x0, _, _, sc = spec[k]
        spec[k] = (min(max(x0, lo), hi) if x0 > 0 else (lo + hi) / 4, lo, hi, sc)
    cal = flow_calibration(rows) if rows else {}
    for g, k in cal.items():
        spec["kf:" + g] = (k, KF_RANGE[0], KF_RANGE[1], "log") if KF_FREE and (g != max(cal) or not KF_PIN_LAST) else (k, k, k, "log")
    return spec


_SPEC = dict(RF.PARAMS)


def _free() -> list[str]:
    return [k for k, (_, lo, hi, _) in _SPEC.items() if lo < hi]


def to_z(p: dict) -> dict:
    z = {}
    for k in _free():
        x0, lo, hi, sc = _SPEC[k]
        z[k] = math.log(max(1e-12, p[k]) / x0) if sc == "log" else (p[k] - x0) / sc
    return z


def from_z(z: dict, base: dict) -> dict:
    p = dict(base)
    for k, v in z.items():
        x0, lo, hi, sc = _SPEC[k]
        x = x0 * math.exp(max(-30.0, min(30.0, v))) if sc == "log" else x0 + v * sc
        p[k] = min(hi, max(lo, x))
    return p


def clip(p: dict) -> dict:
    q = dict(p)
    for k, (x0, lo, hi, _) in _SPEC.items():
        q[k] = min(hi, max(lo, q.get(k, x0)))
    return q


FAN_RATED = {"MDC05J3E5": 520.0, "MDC07J3E5": 560.0, "MDC09J3E5": 670.0}   # rpm in heating (service manual)
FAN_RATED.update({"MXC09J3E8": 460.0, "MXC12J9E8": 510.0,                     # T-CAP J: two fans, mean (manual)
                  "WDG05LE5": 440.0, "WDG07LE5": 490.0, "WDG09LE5": 560.0})    # L (manual)
DP_INT_KPA, Q_NOM, PUMP_ETA = 12.0, 14.3, 0.25                            # EN 14511: the pump share for the unit's own 12 kPa


def table_points(models=("MDC05J3E5",), warm_only: bool = True, cold_only: bool = False) -> list[dict]:
    """The service manual's full-load points (capacity, input) as fit anchors: the water ΔT 5 K (EN 14511), the
    rated fan speed; warm_only drops the points at ≤ 2 °C (their values include defrost, the model is steady)."""
    from .hp_tables_data import TABLES
    pts = []
    for mdl in models:
        t = TABLES.get(mdl)
        if not t:
            continue
        for i, o in enumerate(t["outdoor"]):
            if (warm_only and o <= 2) or (cold_only and o > -7):
                continue
            for j, w in enumerate(t["water"]):
                c, pin = t["cap"][i][j], t["pin"][i][j]
                if c and pin:
                    pts.append({"model": mdl, "out": float(o), "water": float(w), "cap": c / 1000.0, "pin": pin / 1000.0,
                                "ret": w - 5.0, "lpm": c / 1000.0 / (4.18 * 5) * 60, "fan": FAN_RATED.get(mdl, 520.0)})
    return pts


def table_residuals(p: dict, pts: list[dict], weight: float, band: float | None = None) -> list[float]:
    """(model power at the table's capacity − table power) / 5 %, the pump at its EN 14511 share, × √weight / √n.
    With a band (e.g. 0.05): a boundary condition instead: no penalty within ± band of the table, a steep one
    (per 1 % beyond) outside it, so the table bounds the model without pulling it to the table's values."""
    if not pts or weight <= 0:
        return []
    s = math.sqrt(weight / len(pts))
    out = []
    for pt in pts:
        hz = RF.hz_for_heat(p, pt["cap"], pt["ret"], pt["lpm"], pt["out"], 85.0, pt["fan"])
        if hz is None:
            out.append(10.0 * s)
            continue
        pw = RF.heating(p, hz, pt["ret"], pt["lpm"], pt["out"], 85.0, pt["fan"]).power_kw
        pw += DP_INT_KPA * (pt["lpm"] / Q_NOM) ** 1.85 * pt["lpm"] / 60000.0 / PUMP_ETA
        rel = (pw - pt["pin"]) / pt["pin"]
        if band is None:
            out.append(rel / 0.05 * s)
        else:
            ex = max(0.0, abs(rel) - band)
            out.append((ex if rel > 0 else -ex) / 0.01 * s)
    return out


_TABLE: tuple = ([], 0.0, None)           # (points, weight, band) for the current fit


# the table's cold points (−7, −15, −20 °C; they include defrost, the model does not): a wider band, optional
COLD_TABLE: tuple = ([], 0.0, 0.15)


def residual_vector(p: dict, rows: list[dict]) -> list[float]:
    n = max(1, len(rows))
    r = table_residuals(p, *_TABLE) + table_residuals(p, *COLD_TABLE)
    for row in rows:
        kf = p.get("kf:" + period(row["ts"]), 1.0) if "ts" in row else 1.0
        w = math.sqrt(row.get("_w", 1.0) / n)          # the band weight (sample_rows), the rows' mean
        r += [v * w for v in RF.residuals(p, row, pump_kw(row["lpm"]), kf)]
    for k, (mu, sd) in RF.PRIORS.items():
        r.append((p[k] - mu) / sd)
    if KF_FREE:
        r += [(v - 1.0) / KF_PRIOR_SD for k, v in p.items() if k.startswith("kf:")]
    if SPEC_BANDS_ON:
        for k, (lo, hi) in {**SPEC_BANDS, **(SPEC_BANDS_HEX if SPEC_BANDS_HEX_ON else {}),
                              **(SPEC_BANDS_COIL if SPEC_BANDS_HEX_ON and p.get("uac", 0) > 0 else {})}.items():
            r.append(max(0.0, lo - p[k], p[k] - hi) / (0.05 * (hi - lo)))
    if COMP_WEIGHT > 0:
        c = COMP_SPEC
        ev, eo = RF.comp_eff(p, c["hz"], c["te"], c["tc"], c["t_suc"])
        for v, (lo, hi) in ((ev, c["ev"]), (eo, c["eo"])):
            r.append(math.sqrt(COMP_WEIGHT) * max(0.0, lo - v, v - hi) / (0.01 * 0.5 * (lo + hi)))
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
        log: Callable[[str], None] | None = None, calib_rows: list[dict] | None = None,
        table: list[dict] | None = None, table_weight: float = 0.0, table_band: float | None = None) -> tuple[dict, float]:
    """Fit the free parameters on the rows (steady periods); returns (parameters, cost = Σ residual²). The parameters
    include a flow-sensor factor per half-year ("kf:2024b"), the latest period pinned at 1 (the current measurement)."""
    global _SPEC, _TABLE
    _SPEC = _spec(calib_rows or rows)
    _TABLE = (table or [], table_weight, table_band)  # the service manual's points: a light anchor or a band (optional)
    p = clip({**(start or {}), **{k: v[0] for k, v in _SPEC.items() if k.startswith('kf:')}})
    p = clip({**{k: v[0] for k, v in _SPEC.items()}, **p})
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
            _, lo, hi, _ = _SPEC[k]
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
        kf = p.get("kf:" + period(row["ts"]), 1.0) if "ts" in row else 1.0
        pt = RF.heating(p, row["f"], row["inlet"], row["lpm"] * kf, row["out"], row.get("rh"), row.get("fan"))
        ep.append(pt.power_kw + pump_kw(row["lpm"]) - row["pel"])
        eq.append(pt.heat_kw / kf - row["q"])
    n = max(1, len(rows))
    rms = lambda v: math.sqrt(sum(e * e for e in v) / n)
    return {"n": len(rows), "power_bias": sum(ep) / n, "power_rms": rms(ep), "heat_bias": sum(eq) / n, "heat_rms": rms(eq)}


KGF_TO_KPA = 98.0665     # HeishaMon reported the high pressure in kgf/cm² before ~Feb 2026 (values < 200)


def steady_rows(rows: list[dict], local_air=None) -> list[dict]:
    """Steady heating hours from history rows (history.fetch_refrigerant_rows) for the fit: the compressor ran all hour
    (≥ 15 Hz, within 6 Hz), no hot water, no defrost (the outlet never fell below the inlet), the pressure never fell
    below 500 kPa, heat ≥ 0.5 kW, the pump moving water. Pressure in kPa (old kgf/cm² converted). local_air(irr, wind)
    → K to add to the station's temperature for the air at the unit (model.local_air), or None."""
    out = []
    for r in rows:
        f, fmin, fmax = r.get("f"), r.get("fmin"), r.get("fmax")
        need = (f, fmin, fmax, r.get("pel"), r.get("q"), r.get("flow"), r.get("inlet"), r.get("out"), r.get("lpm"), r.get("hp_p"))
        if any(v is None for v in need):
            continue
        if fmin < 15 or fmax - fmin > 6 or (r.get("dhw") or 0) > 0.05 or r["q"] < 0.5 or r["lpm"] <= 5:
            continue
        if r.get("flow_min") is not None and r["flow_min"] < r["inlet"] - 1:
            continue
        php = r["hp_p"] * (KGF_TO_KPA if r["hp_p"] < 200 else 1.0)
        pmin = r.get("hp_p_min")
        if pmin is not None and pmin * (KGF_TO_KPA if pmin < 200 else 1.0) < 500:
            continue
        air = r["out"] + (local_air(r.get("irr"), r.get("wind")) if local_air else 0.0)
        out.append({"ts": r["ts"], "f": f, "pel": r["pel"], "q": r["q"], "flow": r["flow"], "inlet": r["inlet"], "out": air,
                    "rh": r.get("rh"), "lpm": r["lpm"], "php": php, "pipe": r.get("pipe"), "eva": r.get("eva"),
                    "ipipe": r.get("ipipe"), "hex": r.get("hex"), "dis": r.get("dis"), "fan": r.get("fan"), "ipm": r.get("ipm"),
                    "run": None, "prpm_max": r.get("prpm_max"), "fmax": fmax})
    return out
