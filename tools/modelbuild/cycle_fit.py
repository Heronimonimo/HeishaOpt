"""Fitting the cycle model (custom_components/wp_optimizer/cycle_model.py) on steady periods of public monitored units:
weighted least squares by a projected Levenberg–Marquardt (bounds by projection: a parameter at a bound whose gradient
pushes it outwards is held for that step; pinned parameters never move), with soft priors. Rows are sampled evenly over
outdoor-temperature bands so the many mild hours do not dominate. Pure Python.

Model-build only (ADR-0001): the integration never fits the cycle model; it only scales the shipped Fitted model per unit
with the Unit heat factor (unit_factors.py). Per-unit factors here follow the same definition, on the heat side:
measured heat = model heat × factor ("unit_heat_factor:<group>")."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, replace
from typing import Callable

from . import core

RF = core.load_module("cycle_model")
from .oem_pump import pump_kw  # noqa: E402  (legacy fits: the training units' pump)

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


FACTOR_KEY = "unit_heat_factor:"   # parameter key prefix of a per-group (per-unit) Unit heat factor
FACTOR_RANGE = (0.7, 1.3)          # a Unit heat factor outside this is not a meter difference
ANCHOR_SD = 0.01                   # the mean ln(factor) over the groups is held at 0 (± this): the shared model carries
                                   # the common level, the factors only the units' differences


# the compressor's datasheet point (Panasonic 9KD240, P-JIS, 57.5 Hz: 6845 W, 2489 W): backed out at plausible P-JIS
# conditions, volumetric efficiency 0.76-0.82 and overall 0.62-0.64; a band (free within, steep outside). Weight 0: off.
COMP_SPEC = {"hz": 57.5, "te": 7.0, "tc": 54.2, "t_suc": 26.0, "ev": (0.74, 0.84), "eo": (0.60, 0.66)}
# physical ranges from specs and literature (free within, steep outside: 1 per 5 % of the range beyond it). Off: {}.
SPEC_BANDS = {
    "inverter_loss_share": (0.02, 0.07),   # inverter + PFC of a 1-3 kW drive: 93-98 % efficient
    "suction_superheat_k":   (0.5, 8.0),     # K: suction superheat under the electronic expansion valve
    "compressor_shell_loss_kw_per_k":  (0.003, 0.02),  # kW/K: a rotary compressor's shell (~0.5 m², 10-30 W/m²K with the fan)
    "discharge_pressure_drop_coefficient":  (40.0, 500.0),  # MPa/(kg/s)²: 0.01-0.1 MPa discharge-line drop at 0.015 kg/s
    "outside_pipe_sensor_offset_k": (-1.0, 1.0),    # K: NTC sensors, ±1 K class
    "inside_pipe_sensor_offset_k": (-1.5, 1.5),
}
# the water side of the plate exchanger (36 brazed plates, 68.3 × 121 × 333 mm, ~1.0 m²; at 15 l/min ~0.09 m/s in 18
# channels of 1.4 mm, Re ~330: h 3000-7000 W/m²K): with SPEC_BANDS_HEX on
SPEC_BANDS_HEX = {"plate_hex_water_ua_kw_per_k": (2.5, 8.0)}
SPEC_BANDS_COIL = {"coil_ua_kw_per_k": (0.5, 1.8)}   # kW/K at 520 rpm: 2 rows × 30 × 17 FPI, 762 × 874 mm, ~35 m² of fin (with opts.spec_bands_hex)


@dataclass
class FitOptions:
    """How one fit runs: everything a caller may change, passed to fit() / residual_vector() (no module state).
    unpin: name → (low, high), parameters freed (or pinned with low == high) for this fit; group: a row → its group
    (e.g. the unit, 'u648') for one Unit heat factor per group ("unit_heat_factor:<group>", measured heat = model
    heat × factor), None: no factors; factor_range: their bounds; the mean ln(factor) is anchored at 0 (± anchor_sd),
    no prior per factor (a meter offset of one unit is absorbed in full); spec_bands / spec_bands_hex: the physical
    ranges as soft bands; comp_weight: the compressor datasheet band (0: off); table / cold_table: (points, weight,
    band) of the service manual's capacity tables; q_sigma_meas: the heat residual's noise from the measurement instead
    of a fixed weight; cool_sensors: cooling rows also fit the refrigerant sensors; row_residuals: (p, rows, opts) →
    the per-row residuals, already weighted (None: the default per-row model residuals) — the seam the model build
    uses for its direct-heat residuals and worker pool. The solver choice is not an option here: it travels with the
    parameters (p["_newton"])."""
    unpin: dict = field(default_factory=dict)
    group: Callable[[dict], str] | None = None
    factor_range: tuple = FACTOR_RANGE
    anchor_sd: float = ANCHOR_SD
    spec_bands: bool = False
    spec_bands_hex: bool = False
    comp_weight: float = 0.0
    table: tuple = ([], 0.0, None)
    cold_table: tuple = ([], 0.0, 0.15)
    q_sigma_meas: bool = False
    cool_sensors: bool = False
    row_residuals: Callable[[dict, list, "FitOptions"], list] | None = None
    log_priors: dict = field(default_factory=dict)   # name → (ref name or None, centre, sd): soft prior on ln p[name]
    #   around ln(centre · p[ref]) (ref None: around ln centre), e.g. a Series' discharge drop around the base Series'
    #   value scaled by the hardware

    def factor(self, p: dict, row: dict) -> float:
        """The Unit heat factor of a row's group (1 without groups)."""
        return p.get(FACTOR_KEY + self.group(row), 1.0) if self.group is not None else 1.0


DEFAULT = FitOptions()


def make_spec(rows: list[dict] | None = None, opts: FitOptions = DEFAULT) -> dict:
    """The model's parameters (bounds per opts.unpin) plus one free Unit heat factor per group in the rows (start 1)."""
    spec = dict(RF.PARAMS)
    for k, (lo, hi) in opts.unpin.items():
        x0, _, _, sc = spec[k]
        spec[k] = (min(max(x0, lo), hi) if x0 > 0 else (lo + hi) / 4, lo, hi, sc)
    if opts.group is not None and rows:
        lo, hi = opts.factor_range
        for g in sorted({opts.group(r) for r in rows}):
            spec[FACTOR_KEY + g] = (1.0, lo, hi, "log")
    return spec


def to_z(p: dict, spec: dict) -> dict:
    z = {}
    for k, (x0, lo, hi, sc) in spec.items():
        if lo < hi:
            z[k] = math.log(max(1e-12, p[k]) / x0) if sc == "log" else (p[k] - x0) / sc
    return z


def from_z(z: dict, base: dict, spec: dict) -> dict:
    p = dict(base)
    for k, v in z.items():
        x0, lo, hi, sc = spec[k]
        x = x0 * math.exp(max(-30.0, min(30.0, v))) if sc == "log" else x0 + v * sc
        p[k] = min(hi, max(lo, x))
    return p


def clip(p: dict, spec: dict) -> dict:
    q = dict(p)
    for k, (x0, lo, hi, _) in spec.items():
        q[k] = min(hi, max(lo, q.get(k, x0)))
    return q


FAN_RATED = {"MDC05J3E5": 520.0, "MDC07J3E5": 560.0, "MDC09J3E5": 670.0}   # rpm in heating (service manual)
FAN_RATED.update({"MXC09J3E8": 460.0, "MXC12J9E8": 510.0,                     # T-CAP J: two fans, mean (manual)
                  "WDG05LE5": 440.0, "WDG07LE5": 490.0, "WDG09LE5": 560.0})    # L (manual)
DP_INT_KPA, Q_NOM, PUMP_ETA = 12.0, 14.3, 0.25                            # EN 14511: the pump share for the unit's own 12 kPa


def _fan_rated(mdl: str) -> float:
    """rpm in heating: FAN_RATED (as fitted so far), else the Model file's fan_rated_rpm (e.g. the H generation), else 520."""
    if mdl in FAN_RATED:
        return FAN_RATED[mdl]
    HC = core.load_module("hardware_config")
    v = HC.value((HC.load_models().get(mdl) or {}).get("fan_rated_rpm"))
    return float(v) if v else 520.0


def table_points(models=("MDC05J3E5",), warm_only: bool = True, cold_only: bool = False) -> list[dict]:
    """The service manual's full-load points (capacity, input) as fit anchors: the water ΔT 5 K (EN 14511), the
    rated fan speed; warm_only drops the points at ≤ 2 °C (their values include defrost, the model is steady)."""
    TABLES = core.load_module("reference_tables_data").TABLES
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
                                "ret": w - 5.0, "lpm": c / 1000.0 / (4.18 * 5) * 60, "fan": _fan_rated(mdl)})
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
        q = RF.for_hw(p, pt["hw"]) if pt.get("hw") else p      # a Model's point: its Series' and its own sizes
        try:
            rh = pt.get("rh", 85.0)                            # the rating humidity (tables.with_rating), else 85 %
            hz = RF.hz_for_heat(q, pt["cap"], pt["ret"], pt["lpm"], pt["out"], rh, pt.get("fan"))
            pw = None if hz is None else RF.heating(q, hz, pt["ret"], pt["lpm"], pt["out"], rh, pt.get("fan")).power_kw
        except (OverflowError, ValueError, ZeroDivisionError):   # the cycle did not solve (far outside the range)
            pw = None
        if pw is None or not pw > 0:                           # no positive power: unsolved as well
            out.append(10.0 * s)
            continue
        d = p.get("table_defrost_loss_share", 0.0)            # joint_fit --table-defrost (tables.defrost_factor)
        if d:
            pw *= 1.0 + d * max(0.0, 1.0 - abs(pt["out"] - 1.0) / 7.0)
        pw += pt.get("defrost_kw", 0.0)                       # the integration's defrost cost there (tables.with_rating)
        pw += DP_INT_KPA * (pt["lpm"] / Q_NOM) ** 1.85 * pt["lpm"] / 60000.0 / PUMP_ETA
        rel = (pw - pt["pin"]) / pt["pin"]
        if band is None:
            out.append(rel / 0.05 * s)
        else:
            ex = max(0.0, abs(rel) - band)
            out.append((ex if rel > 0 else -ex) / 0.01 * s)
    return out


def row_residuals(p: dict, rows: list[dict], opts: FitOptions = DEFAULT) -> list[float]:
    """The default per-row part: the model's residuals per row, weighted by the band weight over the rows' count."""
    n = max(1, len(rows))
    r = []
    for row in rows:
        w = math.sqrt(row.get("_w", 1.0) / n)          # the band weight (sample_rows), the rows' mean
        r += [v * w for v in RF.residuals(p, row, pump_kw(row["lpm"]), opts.factor(p, row), opts.q_sigma_meas,
                                          opts.cool_sensors)]
    return r


def residual_vector(p: dict, rows: list[dict], opts: FitOptions = DEFAULT) -> list[float]:
    """Tables, then the rows (opts.row_residuals or the default), then priors and bands."""
    r = table_residuals(p, *opts.table) + table_residuals(p, *opts.cold_table)
    r += (opts.row_residuals or row_residuals)(p, rows, opts)
    for k, (mu, sd) in RF.PRIORS.items():
        r.append((p[k] - mu) / sd)
    for k, (ref, c, sd) in opts.log_priors.items():
        mu = c * (p[ref] if ref else 1.0)
        r.append((math.log(max(1e-9, p[k])) - math.log(max(1e-9, mu))) / sd)
    logs = [math.log(v) for k, v in p.items() if k.startswith(FACTOR_KEY) and v > 0]
    if logs:                                           # the common level stays in the shared model
        r.append(sum(logs) / len(logs) / opts.anchor_sd)
    if opts.spec_bands:
        for k, (lo, hi) in {**SPEC_BANDS, **(SPEC_BANDS_HEX if opts.spec_bands_hex else {}),
                              **(SPEC_BANDS_COIL if opts.spec_bands_hex and p.get("coil_ua_kw_per_k", 0) > 0 else {})}.items():
            r.append(max(0.0, lo - p[k], p[k] - hi) / (0.05 * (hi - lo)))
    if opts.comp_weight > 0:
        c = COMP_SPEC
        ev, eo = RF.comp_eff(p, c["hz"], c["te"], c["tc"], c["t_suc"])
        for v, (lo, hi) in ((ev, c["ev"]), (eo, c["eo"])):
            r.append(math.sqrt(opts.comp_weight) * max(0.0, lo - v, v - hi) / (0.01 * 0.5 * (lo + hi)))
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
        table: list[dict] | None = None, table_weight: float = 0.0, table_band: float | None = None,
        opts: FitOptions | None = None) -> tuple[dict, float]:
    """Fit the free parameters on the rows (steady periods); returns (parameters, cost = Σ residual²). With opts.group
    the parameters include one Unit heat factor per group ("unit_heat_factor:u648").
    table/table_weight/table_band: the service manual's points as a light anchor or a band (shorthand for opts.table)."""
    opts = opts or DEFAULT
    if table is not None or table_weight or table_band is not None:
        opts = replace(opts, table=(table or [], table_weight, table_band))
    spec = make_spec(calib_rows or rows, opts)
    p = clip({**{k: v[0] for k, v in spec.items() if k.startswith(FACTOR_KEY)}, **(start or {})}, spec)
    p = clip({**{k: v[0] for k, v in spec.items()}, **p}, spec)
    z = to_z(p, spec)
    keys = list(z)
    rv = lambda q: residual_vector(q, rows, opts)
    r = rv(p)
    f = sum(v * v for v in r)
    lam, fails = 1e-2, 0
    for it in range(iters):
        J = {}
        for k in keys:
            zz = dict(z)
            zz[k] += h
            rk = rv(from_z(zz, p, spec))
            J[k] = [(a - b) / h for a, b in zip(rk, r)]
        g = {k: sum(a * b for a, b in zip(J[k], r)) for k in keys}
        free = []
        for k in keys:
            _, lo, hi, _ = spec[k]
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
            pn = from_z(zn, p, spec)
            zn = to_z(pn, spec)
            rn = rv(pn)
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
    LAST.clear()
    try:                                               # Gauss–Newton standard errors (last Jacobian, free parameters)
        LAST.update(stderr(JTJ, free, spec, p, f, len(r)))
    except (NameError, ZeroDivisionError, ValueError):
        pass
    return p, f


LAST: dict = {}   # the last fit's standard errors: name → (value, se) — se relative (of ln) for "log" parameters


def stderr(JTJ: list, free: list, spec: dict, p: dict, cost: float, n: int) -> dict:
    """Standard errors of the free parameters from the Gauss–Newton covariance s²·(JᵀJ)⁻¹, s² = cost / (n − k) (the
    residuals' scale estimated from the fit): name → {"value", "se", "relative"} (for "log" parameters se is of ln p,
    i.e. relative; else absolute). Approximate: the Jacobian of the last step, bounds and priors ignored."""
    k = len(free)
    s2 = cost / max(1, n - k)
    out = {}
    for i, name in enumerate(free):
        e = [0.0] * k
        e[i] = 1.0
        var = _solve(JTJ, e)[i] * s2
        sc = spec[name][3]
        se = math.sqrt(max(0.0, var)) * (1.0 if sc == "log" else sc)
        out[name] = {"value": p[name], "se": round(se, 6), "relative": sc == "log"}
    return out


def score(p: dict, rows: list[dict], opts: FitOptions = None) -> dict:
    """Mean error (bias) and RMS of the electricity (S0) and heat on rows, kW (heat × the row's Unit heat factor)."""
    opts = opts or DEFAULT
    ep, eq = [], []
    for row in rows:
        pt = RF.heating(p, row["f"], row["inlet"], row["lpm"], row["out"], row.get("rh"), row.get("fan"))
        ep.append(pt.power_kw + pump_kw(row["lpm"]) - row["pel"])
        eq.append(pt.heat_kw * opts.factor(p, row) - row["q"])
    n = max(1, len(rows))
    rms = lambda v: math.sqrt(sum(e * e for e in v) / n)
    return {"n": len(rows), "power_bias": sum(ep) / n, "power_rms": rms(ep), "heat_bias": sum(eq) / n, "heat_rms": rms(eq)}


KGF_TO_KPA = 98.0665     # HeishaMon reported the high pressure in kgf/cm² before ~Feb 2026 (values < 200)


def steady_rows(rows: list[dict], local_air=None) -> list[dict]:
    """Steady heating hours from history rows (hourly recorder rows: an earlier local fit; kept for studies) for the fit: the compressor ran all hour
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
