"""Thermal models of the house and the heat pump, fitted on hourly statistics.

Pure Python (no numpy) so it runs anywhere and can be tested outside Home Assistant.

House (1R1C with wind and sun), per hour k:
    C·dT/dt = (H + Hw·wind)·(T_out − T) + Q + g·I + gs·I_slow + q0
I_slow is the irradiance smoothed with a 3 h time constant (SUN_TAU_H): sun warms the room
quickly, but part of that heat goes into the building mass and comes back later.
Heat pump COP:
    COP = k·COP_carnot(T_flow, T_out) + d·defrost_zone(T_out) + m   (fallback without a service-manual table)
    with a table: COP = table(t_eff, T_flow) · (1 + a·max(0, (45 − Hz)/45)), t_eff the wet-bulb effective temperature
Emitters (radiators, underfloor, fancoils), exponent n set (not fitted), U fitted:
    Q = U · (T_flow − T_room)^n
Capacity: Q_max from the service-manual table (or settings). Q_min, the heat output at the
lowest compressor frequency, is learned from hours that ran steadily at that frequency:
    Q_min(T_out) = qmin + qmin_out·T_out
Start-up: heat and electricity as a fraction of steady state per 5 min after a compressor
start, learned from the 5-minute statistics.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import functools
import math

from . import hp_tables
from .config import CFG

_FIT, _HP, _D = CFG["fit"], CFG["heat_pump"], CFG["model_defaults"]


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
    # initial values: settings.yaml, model_defaults
    heat_loss: float = _D["heat_loss"]            # H, kW/K
    heat_loss_wind: float = _D["heat_loss_wind"]  # Hw, kW/K per km/h
    thermal_mass: float = _D["thermal_mass"]      # C, kWh/K
    sun_gain: float = _D["sun_gain"]              # g, kW per W/m² (immediate)
    sun_gain_slow: float = _D["sun_gain_slow"]    # gs, kW per W/m² of the 3 h smoothed irradiance
    internal_gain: float = _D["internal_gain"]    # q0, kW
    cop_k: float = _D["cop_k"]                    # fraction of Carnot
    cop_defrost: float = _D["cop_defrost"]        # COP change in the defrost zone
    cop_m: float = _D["cop_m"]
    emitter_u: float = _D["emitter_u"]            # kW per K^n
    emitter_n: float = _D["emitter_n"]            # radiators ≈ 1.3, underfloor ≈ 1.1, fancoils ≈ 1.0 (set, not fitted)
    qmin: float = _D["qmin"]                      # kW heat at lowest frequency, 0 °C outdoor
    qmin_out: float = _D["qmin_out"]              # kW per K outdoor
    qmax0: float = _D["qmax0"]                    # kW heat at 0 °C outdoor
    qmax1: float = _D["qmax1"]                    # kW per K outdoor
    cop_part: float = _D["cop_part"]              # table COP bonus at low compressor speed (cop_source "table")
    hz_kw0: float = _D["hz_kw0"]                  # kW heat per Hz at 0 °C outdoor (heat = hz_c + Hz·(hz_kw0 + hz_kw1·T_out))
    hz_kw1: float = _D["hz_kw1"]                  # change of kW per Hz per K outdoor
    hz_c: float = _D["hz_c"]                      # kW heat offset of that line (heat per Hz falls as the speed rises)

    def as_dict(self) -> dict:
        return asdict(self)


def cop_carnot(t_flow: float, t_out: float) -> float:
    tc = t_flow + 273.15 + 3.0       # condensing a few K above flow
    te = t_out + 273.15 - 5.0        # evaporating a few K below ambient
    return tc / max(3.0, tc - te)


FROST_ZONE = tuple(_HP["frost_zone"])      # °C: full frost penalty at and below the first, none from the second
COP_RANGE = tuple(_HP["model_cop_range"])  # the fitted COP model is clamped to this


def defrost_zone(t_out: float) -> float:
    """Frost penalty weight: 1 at and below +1 °C, fading to 0 at +7 °C (FROST_ZONE). It stays 1 in hard frost:
    measured COP keeps falling below 0 °C, also outside defrost hours (frost on the coil, higher
    compressor speed)."""
    return max(0.0, min(1.0, 1.0 - (t_out - FROST_ZONE[0]) / (FROST_ZONE[1] - FROST_ZONE[0])))


def cop(p: Params, t_flow: float, t_out: float) -> float:
    v = p.cop_k * cop_carnot(t_flow, t_out) + p.cop_defrost * defrost_zone(t_out) + p.cop_m
    return min(COP_RANGE[1], max(COP_RANGE[0], v))


def heat_at(p: Params, hz: float, t_out: float, corr: float = 1.0) -> float:
    """Heat output (kW) at a compressor frequency: hz_c + Hz·(hz_kw0 + hz_kw1·T_out), times a
    measured correction. The offset makes the heat per Hz fall as the speed rises (measured this
    season: about 4 % more than a line through zero at 19-22 Hz, 10 % less above 40 Hz)."""
    return (p.hz_c + hz * max(0.03, p.hz_kw0 + p.hz_kw1 * t_out)) * max(0.5, corr)


def hz_at(p: Params, q: float, t_out: float, corr: float = 1.0) -> float:
    """Compressor frequency for q kW heat: the inverse of heat_at."""
    return max(0.0, (q / max(0.5, corr) - p.hz_c) / max(0.03, p.hz_kw0 + p.hz_kw1 * t_out))


RH_RATED = _HP["rh_rated"]                 # % RH of the table's rating points: A7(6) and A2(1) °C dry (wet-bulb)
FROST_LINE = tuple(_HP["frost_line"])      # °C: no humidity effect at and below the first, full from the second


def _e_sat(t: float) -> float:
    """Saturation vapour pressure over water, hPa (Magnus)."""
    return 6.112 * math.exp(17.62 * t / (243.12 + t))


def wet_bulb(t: float, rh: float, p_hpa: float = 1013.25) -> float:
    """Wet-bulb temperature (°C) from dry-bulb and relative humidity: the psychrometric equation
    e = e_sat(Tw) − γ·p·(T − Tw), solved by bisection (Stull's closed form is 0.5 K off near 0 °C)."""
    e = min(100.0, max(1.0, rh)) / 100.0 * _e_sat(t)
    lo, hi = t - 40.0, t
    for _ in range(40):
        tw = (lo + hi) / 2
        if _e_sat(tw) - 0.00066 * (1 + 0.00115 * tw) * p_hpa * (t - tw) > e:
            hi = tw
        else:
            lo = tw
    return (lo + hi) / 2


@functools.lru_cache(maxsize=4096)
def t_eff(t_out: float, rh: float | None) -> float:
    """Outdoor temperature the COP table is read at. A wet evaporator works on the air's enthalpy
    (wet-bulb), so air more humid than the table's rating behaves as warmer air: the shift is the
    wet-bulb difference against the rating humidity. Below the frost line the moisture freezes and
    the defrosts give the gain back (measured), so the shift fades out between 3 and 1 °C."""
    if rh is None or t_out is None:
        return t_out
    w = min(1.0, max(0.0, (t_out - FROST_LINE[0]) / (FROST_LINE[1] - FROST_LINE[0])))
    if w <= 0.0:
        return t_out
    return t_out + w * (wet_bulb(t_out, rh) - wet_bulb(t_out, RH_RATED))


def part_load(p: Params, q: float, q_ref: float) -> float:
    """Low-output gain on the table COP: 1 + cop_part · max(0, 1 − q / q_ref), q_ref the output of the series'
    smallest table point at that condition (about 5 kW for the J monobloc). The tables have no points below
    it; at lower output the heat pump does better (smaller temperature differences in both heat exchangers).
    The gain did not depend on the outdoor temperature (tested), so it is one number."""
    return 1.0 + p.cop_part * max(0.0, 1.0 - q / max(0.1, q_ref))


def table_cop(p: Params, table: dict, t_out: float, rh: float | None, flow: float, q: float) -> float | None:
    """COP from the service-manual tables for heat q: the series COP (hp_tables.series_cop; above the smallest
    model's point the larger models' points of the same machine) at the wet-bulb effective outdoor
    temperature, times the fitted low-output gain. None outside the tables."""
    sc = hp_tables.series_cop(table, t_eff(t_out, rh), flow, q)
    if sc is None:
        return None
    c, q_ref = sc
    return c * part_load(p, q, q_ref)


def flow_for(p: Params, q: float, t_room: float) -> float:
    """Flow temperature needed to deliver q kW into the house."""
    if q <= 0:
        return t_room
    return t_room + (q / max(1e-6, p.emitter_u)) ** (1.0 / max(0.5, p.emitter_n))


QMIN_FLOOR_KW = _HP["qmin_floor_kw"]       # the minimum heat output is never taken below this


def qmin_at(p: Params, t_out: float) -> float:
    return max(QMIN_FLOOR_KW, p.qmin + p.qmin_out * t_out)


def qmax(p: Params, t_out: float) -> float:
    return max(p.qmin, p.qmax0 + p.qmax1 * t_out)


SUN_TAU_H = CFG["house"]["sun_tau_h"]      # time constant of the smoothed irradiance, h


def smooth_irr(prev: float | None, irr: float, dt_h: float, tau_h: float = SUN_TAU_H) -> float:
    """One step of the exponential smoothing of irradiance (None: start at the current value)."""
    if prev is None:
        return irr
    return prev + (1.0 - math.exp(-max(0.0, dt_h) / tau_h)) * (irr - prev)


def smooth_irr_rows(rows: list[dict]) -> list[float]:
    """Smoothed irradiance per row (rows sorted by ts); missing values count as 0, gaps decay."""
    out, f, ts = [], None, None
    for r in rows:
        irr = r.get("irr") if _ok(r.get("irr")) else 0.0
        f = smooth_irr(f, irr, (r["ts"] - ts) / 3600 if ts is not None else 1.0)
        ts = r["ts"]
        out.append(f)
    return out


def sun_kw(p: Params, irr: float, irr_slow: float | None = None) -> float:
    return p.sun_gain * irr + p.sun_gain_slow * (irr if irr_slow is None else irr_slow)


def room_step(p: Params, t: float, q: float, t_out: float, wind: float, irr: float, dt_h: float,
              irr_slow: float | None = None) -> float:
    """irr_slow: smoothed irradiance (smooth_irr); None means steady state (= irr)."""
    h = p.heat_loss + p.heat_loss_wind * wind
    return t + dt_h * (h * (t_out - t) + q + sun_kw(p, irr, irr_slow) + p.internal_gain) / p.thermal_mass


# ----------------------------------------------------------------- fitting
@dataclass
class FitResult:
    ok: bool = False
    message: str = ""
    capacity: dict = field(default_factory=dict)     # learned frequency-limit capacity (capacity.fit_capacity)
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
    min_freq: float = math.nan                       # Hz, lowest steady compressor frequency
    qmin_hours: int = 0
    qmin_points: list = field(default_factory=list)  # [[t_out, flow, q], ...]
    cop_table: dict = field(default_factory=dict)    # table COP × low-load factor: fit summary
    start_profile: list = field(default_factory=list)  # [{"minute", "heat", "elec"}, ...]
    n_starts: int = 0


def fit_all(rows: list[dict], defaults: Params, rows5: list[dict] | None = None,
            defrost_hours: set | None = None, defrost_ts: list[float] | None = None,
            table: dict | None = None, heat_days: int | None = None) -> FitResult:
    """rows: hourly dicts sorted by ts with keys
    ts, room, out, wind, irr, q (kW heat), pel (kW el), dhw (kW), flow (°C outlet),
    and optionally fmin / fmax (hourly min / max compressor frequency, Hz).
    rows5: 5-minute dicts with ts, q, pel, dhw, fmin, fmax (for the start-up profile)."""
    res = FitResult()
    msgs = []
    p = Params(**defaults.as_dict())
    rows = last_heating_days(rows, heat_days)          # one window for the house and the heat pump

    _fit_house(rows, p, res, msgs)
    _fit_cop(rows, p, res, msgs, defrost_hours)

    # ---- table COP × low-load factor (cop_source "table")
    if table:
        tab = fit_cop_table(rows, table, defrost_hours)
        if tab is None:
            msgs.append("table COP: too few hours running the whole hour")
        else:
            p.cop_part, p.hz_kw0, p.hz_kw1, p.hz_c = tab["cop_part"], tab["hz_kw0"], tab["hz_kw1"], tab["hz_c"]
            res.params.update(cop_part=p.cop_part, hz_kw0=p.hz_kw0, hz_kw1=p.hz_kw1, hz_c=p.hz_c)
            res.cop_table = tab

    _fit_emitters(rows, p, res, msgs, defaults.emitter_n)

    # ---- capacity is NOT fitted: operating data shows what was asked, not what the
    # heat pump can do. Report observed hourly heat output as information only.
    qs = [r["q"] for r in rows if _ok(r["q"]) and r["q"] >= HEATING_KW
          and not (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW)]
    if qs:
        res.observed_q = {"p05": round(_pct(qs, 0.05), 2), "p50": round(_pct(qs, 0.5), 2),
                          "p95": round(_pct(qs, 0.95), 2), "max": round(max(qs), 2)}

    # ---- Q_min at the lowest compressor frequency
    qm = fit_qmin(rows)
    if qm:
        res.min_freq, res.qmin_hours, res.qmin_points = qm["min_freq"], qm["hours"], qm["points"]
        if "qmin" in qm:
            qm = _qmin_consistent(qm, res.cop_table, msgs)
            res.params.update({k: qm[k] for k in ("qmin", "qmin_out") if k in qm})
            res.stderr.update(qm.get("stderr", {}))
        else:
            msgs.append(f"Q_min: only {qm['hours']} steady hours at the lowest frequency (need {QMIN_MIN_HOURS})")
    elif any(_ok(r.get("fmin")) for r in rows):
        msgs.append("Q_min: no hours with the compressor running all hour")

    # ---- start-up profile
    if rows5:
        prof, n = fit_start_profile(rows5, defrost_ts=defrost_ts)
        res.start_profile, res.n_starts = prof, n
        if not prof:
            msgs.append(f"start profile: {n} clean starts in the 5-minute data (need {START_MIN_STARTS})")

    res.ok = "heat_loss" in res.params
    res.message = "; ".join(msgs) if msgs else "ok"
    return res


HEAT_DAY_MIN_H = _FIT["heat_day_min_h"]    # a day counts for the house fit from this many hours of heating
HEAT_HOUR_KW = _FIT["heat_hour_kw"]        # ... an hour with at least this much heat
HEATING_KW = _FIT["heating_kw"]            # less heat in an hour (5-min slot) is not heating: out of the other fits
DHW_MAX_KW = _FIT["dhw_max_kw"]            # an hour with more hot-water heat is left out of every fit
HOUSE_MIN_HOURS = _FIT["house_min_hours"]  # usable hours needed for the house fit
VALIDATE_RESET_H = _FIT["validate_reset_h"]  # the validation simulation is reset to the measurement this often
COP_MIN_HOURS = _FIT["cop_min_hours"]      # usable hours needed for the COP fit
COP_MIN_ELEC_KW = _FIT["cop_min_elec_kw"]  # an hour with less electricity is left out of the COP fit
COP_PLAUSIBLE = tuple(_FIT["cop_range"])   # a measured hourly COP outside (lo, hi) is left out
EMITTER_MIN_HOURS = _FIT["emitter_min_hours"]
EMITTER_MIN_DT = _FIT["emitter_min_dt_k"]  # K: flow − room above this for an emitter-fit hour


def heating_days(rows: list[dict]) -> set[int]:
    """Days (UTC, as ts // 86400) with at least HEAT_DAY_MIN_H hours of heating. The house fit only uses
    these: a summer or autumn without heating (windows open, strong sun, no heat input) is a different
    house, and fitting it in made the thermal mass come out twice as large. Tested walk-forward over
    the past year: 1-8 h all about equal, stricter (only cold days left) worse."""
    n: dict[int, int] = {}
    for r in rows:
        if _ok(r.get("q")) and r["q"] >= HEAT_HOUR_KW:
            d = int(r["ts"]) // 86400
            n[d] = n.get(d, 0) + 1
    return {d for d, h in n.items() if h >= HEAT_DAY_MIN_H}


def last_heating_days(rows: list[dict], n: int | None) -> list[dict]:
    """The rows of the last n heating days (heating_days): one window for every fit. Counted in heating
    days, not calendar days, so at the start of a season it reaches back to the last heating days of
    the spring (no summer in between) and mid-season it is the recent weeks. Tested walk-forward with
    30-180 heating days, at the season start and mid-season: the house the same for 30-120, the heat
    pump (its low-speed COP bonus changes between seasons) best at 60-90; 180 or a year of heating
    days predicted this season's electricity 3-7 % high."""
    if not n:
        return rows
    keep = set(sorted(heating_days(rows))[-int(n):])
    return [r for r in rows if int(r["ts"]) // 86400 in keep]


def _fit_house(rows: list[dict], p: Params, res: FitResult, msgs: list[str]) -> None:
    """House: ΔT_k = a1·(To−T) + a2·w·(To−T) + b0·Q_k + b1·Q_{k-1} + c·I + cs·I_slow + d, over the
    hours of heating days only (heating_days)."""
    slow = smooth_irr_rows(rows)
    hd = heating_days(rows)
    sun = any(_ok(r.get("irr")) and r["irr"] > 0 for r in rows)   # no irradiance: leave the sun out
    X, y, idx = [], [], []
    for k in range(1, len(rows) - 1):
        r0, r1, rp = rows[k], rows[k + 1], rows[k - 1]
        if r1["ts"] - r0["ts"] != 3600 or r0["ts"] - rp["ts"] != 3600:
            continue
        w = r0.get("wind") if _ok(r0.get("wind")) else 0.0
        irr = r0.get("irr") if _ok(r0.get("irr")) else 0.0
        if not _ok(r0["room"], r1["room"], r0["out"], r0["q"], rp["q"]) or int(r0["ts"]) // 86400 not in hd:
            continue
        d = r0["out"] - r0["room"]
        X.append([d, w * d, r0["q"], rp["q"]] + ([irr, slow[k]] if sun else []) + [1.0])
        y.append(r1["room"] - r0["room"])
        idx.append(k)
    res.hours_house = len(X)
    sol = _solve_normal(X, y) if len(X) >= HOUSE_MIN_HOURS else None
    if sol is None:
        msgs.append(f"house: too little data ({len(X)} usable hours, need {HOUSE_MIN_HOURS})")
    else:
        coef, se, r2, _ = sol
        if not sun:                                  # same layout as with the sun columns
            coef, se = coef[:4] + [0.0, 0.0] + coef[4:], se[:4] + [0.0, 0.0] + se[4:]
        a1, a2, b0, b1, c, cs, d = coef
        bsum = b0 + b1
        if bsum <= 0 or a1 <= 0:
            msgs.append("house: no physical solution (heat or loss coefficient ≤ 0); "
                        "data has too little variation")
        else:
            C = 1.0 / bsum
            p.thermal_mass, p.heat_loss = C, a1 * C
            p.heat_loss_wind, p.internal_gain = a2 * C, d * C
            p.sun_gain, p.sun_gain_slow = c * C, cs * C
            res.house_r2 = r2
            res.stderr.update(heat_loss=se[0] * C, heat_loss_wind=se[1] * C,
                              thermal_mass=C * C * math.sqrt(se[2] ** 2 + se[3] ** 2),
                              internal_gain=se[6] * C)
            if sun:
                res.stderr.update(sun_gain=se[4] * C, sun_gain_slow=se[5] * C)
            res.params.update(heat_loss=p.heat_loss, heat_loss_wind=p.heat_loss_wind,
                              thermal_mass=p.thermal_mass, sun_gain=p.sun_gain,
                              sun_gain_slow=p.sun_gain_slow, internal_gain=p.internal_gain)
            res.house_rmse_24h, res.validation = _validate(rows, p, hd)



def _cop_row(r: dict, defrost_hours: set | None) -> bool:
    """An hour for the COP fit: real heating, no hot water, no defrost (its reversed run and the stops
    around it distort heat / electricity), no backup heater, and a plausible COP."""
    if not _ok(r["q"], r["pel"], r["out"], r["flow"]):
        return False
    if r["q"] < HEATING_KW or r["pel"] < COP_MIN_ELEC_KW or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) or r.get("heater"):
        return False
    if defrost_hours and int(r["ts"]) // 3600 in defrost_hours:
        return False
    return COP_PLAUSIBLE[0] < r["q"] / r["pel"] < COP_PLAUSIBLE[1]


def _fit_cop(rows: list[dict], p: Params, res: FitResult, msgs: list[str], defrost_hours: set | None) -> None:
    """COP = k·Carnot + dz·frost zone + m, over the hours `_cop_row` accepts."""
    Xc, yc, pts = [], [], []
    for r in rows:
        if not _cop_row(r, defrost_hours):
            continue
        cm = r["q"] / r["pel"]
        Xc.append([cop_carnot(r["flow"], r["out"]), defrost_zone(r["out"]), 1.0])
        yc.append(cm)
        pts.append((r["out"], cm))
    res.hours_cop = len(Xc)
    solc = _solve_normal(Xc, yc) if len(Xc) >= COP_MIN_HOURS else None
    if solc is None:
        msgs.append(f"COP: too little data ({len(Xc)} usable hours, need {COP_MIN_HOURS})")
    else:
        (k, dz, m), se, r2, _ = solc
        if k <= 0:
            msgs.append("COP: no physical solution (Carnot factor ≤ 0)")
        else:
            p.cop_k, p.cop_defrost, p.cop_m = k, dz, m
            res.cop_r2 = r2
            res.stderr.update(cop_k=se[0], cop_defrost=se[1], cop_m=se[2])
            res.params.update(cop_k=k, cop_defrost=dz, cop_m=m)
            res.cop_points = [[round(r["out"], 1), round(r["q"] / r["pel"], 2), round(cop(p, r["flow"], r["out"]), 2)]
                              for r in rows if _cop_row(r, defrost_hours)][-500:]



def _fit_emitters(rows: list[dict], p: Params, res: FitResult, msgs: list[str], n: float) -> None:
    """log Q = log U + n·log(T_flow − T_room), with n fixed (the setting) and U fitted. A free n is
    poorly determined from the narrow flow range a heat pump runs at, and wanders (0.94–1.49 on a
    radiator house); a fixed n predicted the needed flow temperature better."""
    Xe, ye = [], []
    for r in rows:
        if _ok(r["q"], r["flow"], r["room"]) and r["q"] >= HEATING_KW and r["flow"] - r["room"] > EMITTER_MIN_DT:
            Xe.append([math.log(r["flow"] - r["room"]), 1.0])
            ye.append(math.log(r["q"]))
    if len(Xe) < EMITTER_MIN_HOURS:
        msgs.append(f"emitters: too little data ({len(Xe)} hours)")
    else:
        dev = [yy - n * xx[0] for xx, yy in zip(Xe, ye)]
        lu = sum(dev) / len(dev)
        sd = math.sqrt(sum((v - lu) ** 2 for v in dev) / (len(dev) - 1))
        p.emitter_u = math.exp(lu)
        res.params.update(emitter_u=p.emitter_u)
        res.stderr.update(emitter_u=p.emitter_u * sd / math.sqrt(len(dev)))



def _validate(rows: list[dict], p: Params, days: set[int] | None = None):
    """Free-running simulation, reset to the measurement every 24 h (on `days` only, when given).
    Returns (rmse, series)."""
    err, series = [], []
    t_sim = None
    slow = smooth_irr_rows(rows)
    for k, r in enumerate(rows):
        if not _ok(r["room"], r["out"], r["q"]) or (days is not None and int(r["ts"]) // 86400 not in days):
            t_sim = None
            continue
        if t_sim is None or k % VALIDATE_RESET_H == 0 or (k and r["ts"] - rows[k - 1]["ts"] != 3600):
            t_sim = r["room"]
        else:
            err.append(t_sim - r["room"])
        series.append([r["ts"], round(r["room"], 2), round(t_sim, 2)])
        w = r["wind"] if _ok(r.get("wind")) else 0.0
        irr = r["irr"] if _ok(r.get("irr")) else 0.0
        t_sim = room_step(p, t_sim, r["q"], r["out"], w, irr, 1.0, slow[k])
    rmse = math.sqrt(sum(e * e for e in err) / len(err)) if err else math.nan
    return rmse, series[-168:]


_CT = _FIT["cop_table"]
CT_MIN_HOURS = _CT["min_hours"]            # hours running the whole hour needed
CT_MIN_FMIN_HZ = _CT["min_fmin_hz"]        # the hour's lowest frequency at least this (no start in it)
CT_MIN_HEAT_KW = _CT["min_heat_kw"]
CT_MIN_ELEC_KW = _CT["min_elec_kw"]
HZ_SPREAD_MIN = _CT["hz_spread_min"]       # Hz between the 10th and 90th percentile hour, to fit the offset
HZ_SPREAD_PCT = tuple(_CT["hz_spread_pct"])  # ... those percentiles
HZ_C_RANGE = tuple(_CT["hz_c_range"])      # kW: a fitted offset outside this is not believed
HZ_KW_MIN = _CT["min_kw_per_hz"]           # kW/Hz: a fitted heat per Hz at or below this is not believed
COP_PART_MAX = _CT["cop_part_max"]         # the low-speed bonus is clamped to 0 .. this


def fit_cop_table(rows: list[dict], table: dict, defrost_hours: set | None = None,
                  min_hours: int = CT_MIN_HOURS) -> dict | None:
    """Low-output gain on the service-manual COP (table_cop), from hours the compressor ran the whole hour
    (no starts in them, which the start-up profile covers; no defrosts, whose reversed run and stops distort
    heat / electricity; they are not priced separately either: below the frost line their cost and the
    humidity gain cancel). The table is read at the wet-bulb effective temperature (t_eff) when the hour has a
    humidity. First the heat per Hz (q = hz_c + f·(hz_kw0 + hz_kw1·T_out); a line through zero, hz_c = 0, when
    the hours do not span enough speeds to tell the offset from the slope). Then each hour's output q̂ from its
    measured Hz on that line, independent of the measured heat (with the measured heat on both sides, its noise
    pulls the gain to 0), and the gain a in COP = series COP(q̂) · (1 + a·max(0, 1 − q̂/q_ref)), weighted by
    electricity so it is right where the cost is."""
    cand = []
    for r in rows:
        if not _ok(r["q"], r["pel"], r["out"], r["flow"], r.get("f"), r.get("fmin")):
            continue
        if (r["fmin"] < CT_MIN_FMIN_HZ or r["q"] < CT_MIN_HEAT_KW or r["pel"] < CT_MIN_ELEC_KW
                or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW)):
            continue
        if r.get("heater") or (defrost_hours and int(r["ts"]) // 3600 in defrost_hours):
            continue
        if hp_tables.series_cop(table, t_eff(r["out"], r.get("rh")), r["flow"], r["q"]) is None:
            continue
        if not COP_PLAUSIBLE[0] < r["q"] / r["pel"] < COP_PLAUSIBLE[1]:
            continue
        cand.append(r)
    if len(cand) < min_hours:
        return None
    fs = sorted(r["f"] for r in cand)
    c = k0 = k1 = None
    if fs[int(HZ_SPREAD_PCT[1] * (len(fs) - 1))] - fs[int(HZ_SPREAD_PCT[0] * (len(fs) - 1))] >= HZ_SPREAD_MIN:
        sol = _solve_normal([[1.0, r["f"], r["f"] * r["out"]] for r in cand], [r["q"] for r in cand])
        if sol is not None and HZ_C_RANGE[0] <= sol[0][0] <= HZ_C_RANGE[1] and sol[0][1] > HZ_KW_MIN:
            c, k0, k1 = sol[0]
    if c is None:
        sol = _solve_normal([[1.0, r["out"]] for r in cand], [r["q"] / r["f"] for r in cand])
        if sol is None or sol[0][0] <= HZ_KW_MIN:
            return None
        c, (k0, k1) = 0.0, sol[0]
    pp = Params(hz_kw0=k0, hz_kw1=k1, hz_c=c, cop_part=0.0)
    pts = []                                           # (row, series COP at q̂, gain term)
    for r in cand:
        qh = heat_at(pp, r["f"], r["out"])
        ct, q_ref = hp_tables.series_cop(table, t_eff(r["out"], r.get("rh")), r["flow"], qh)
        pts.append((r, ct, max(0.0, 1.0 - qh / max(0.1, q_ref))))
    num = sum(r["pel"] * gi * (r["q"] / r["pel"] / ct - 1.0) for r, ct, gi in pts)
    den = sum(r["pel"] * gi * gi for r, _, gi in pts)
    a = min(COP_PART_MAX, max(0.0, num / den)) if den > 0 else 0.0
    el = sum(r["pel"] for r, _, _ in pts)
    return {"cop_part": a, "hz_kw0": k0, "hz_kw1": k1, "hz_c": c, "hours": len(pts),
            "with_humidity": sum(1 for r, _, _ in pts if r.get("rh") is not None),
            "series": [t["name"] for t in hp_tables.series_of(table)],
            "electricity_table": round(sum(r["q"] / ct for r, ct, _ in pts) / el, 3),
            "electricity_fitted": round(sum(r["q"] / (ct * (1 + a * gi)) for r, ct, gi in pts) / el, 3)}


_QM = _FIT["qmin"]
QMIN_TOL_KW = _QM["tol_kw"]                # a fitted Q_min this far from the heat per Hz at the minimum is not believed
QMIN_TOL_HZ = _QM["tol_hz"]                # Hz: the hour never went above the lowest frequency + this
QMIN_LOW_PCT = _QM["low_pct"]              # the lowest frequency: this percentile of the hourly minimum
QMIN_MIN_HOURS = _QM["min_hours"]          # steady hours needed
QMIN_LINE_HOURS = _QM["line_min_hours"]    # a line in the outdoor temperature from this many hours ...
QMIN_LINE_SPREAD = _QM["line_min_spread_k"]  # ... spanning at least this many K (else a constant)


def _qmin_consistent(qm: dict, tab: dict | None, msgs: list[str]) -> dict:
    """Q_min must agree with the heat per Hz at the minimum frequency: heat = hz_c + f·(hz_kw0 + hz_kw1·T)
    is a line of the same form (hz_c + f·hz_kw0) + (f·hz_kw1)·T. A fitted Q_min that falls in milder
    weather, or is more than QMIN_TOL_KW off that line at the hours' mean outdoor temperature, is
    replaced by it (a year window once gave 2.36 kW at 8.6 °C, 16 Hz, against 2.8-2.95 kW measured)."""
    if not tab or not qm.get("points"):
        return qm
    f = qm["min_freq"]
    a, b = tab["hz_c"] + f * tab["hz_kw0"], f * tab["hz_kw1"]
    t_mean = sum(pt[0] for pt in qm["points"]) / len(qm["points"])
    fitted = qm["qmin"] + qm["qmin_out"] * t_mean
    if qm["qmin_out"] < 0 or abs(fitted - (a + b * t_mean)) > QMIN_TOL_KW:
        msgs.append(f"Q_min: fitted {fitted:.2f} kW at {t_mean:.1f} °C (slope {qm['qmin_out']:+.3f}) does not match the "
                    f"heat per Hz at {f:.0f} Hz ({a + b * t_mean:.2f} kW): that is used")
        qm = {**qm, "qmin": a, "qmin_out": b, "stderr": {}}
    return qm


def fit_qmin(rows: list[dict], tol_hz: float = QMIN_TOL_HZ) -> dict | None:
    """Heat output at the lowest compressor frequency, from hours where the compressor ran the
    whole hour (hourly min > 0) and never went above the lowest frequency + tol_hz."""
    run = [r for r in rows if _ok(r.get("fmin"), r.get("fmax"), r["q"], r["out"], r["flow"])
           and r["fmin"] > 0 and not (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) and not r.get("heater")]
    if not run:
        return None
    f_lo = _pct([r["fmin"] for r in run], QMIN_LOW_PCT)
    sel = [r for r in run if r["fmax"] <= f_lo + tol_hz]
    out = {"min_freq": round(f_lo, 1), "hours": len(sel),
           "points": [[round(r["out"], 1), round(r["flow"], 1), round(r["q"], 2)] for r in sel][-300:]}
    if len(sel) < QMIN_MIN_HOURS:
        return out
    # No flow-temperature term: in these hours the flow temperature follows from the heat
    # delivered (emitters), so a fitted flow coefficient has the cause and effect reversed.
    X = [[1.0, r["out"]] for r in sel]
    y = [r["q"] for r in sel]
    spread_out = max(r["out"] for r in sel) - min(r["out"] for r in sel)
    sol = _solve_normal(X, y) if len(sel) >= QMIN_LINE_HOURS and spread_out >= QMIN_LINE_SPREAD else None
    if sol:
        (a, b), se, _, _ = sol
        out.update(qmin=a, qmin_out=b, stderr={"qmin": se[0], "qmin_out": se[1]})
    else:                                            # too little spread: a constant
        out.update(qmin=_pct(y, 0.5), qmin_out=0.0)
    return out


_SP = _FIT["start_profile"]
START_BINS = _SP["bins"]                   # 5-minute bins after a start
START_STEADY = tuple(_SP["steady"])        # bins averaged as steady state
START_AFTER_DEFROST_S = _SP["after_defrost_s"]  # a start up to this long after a defrost hour is a restart
START_MIN_ELEC_KW = _SP["min_elec_kw"]
START_MAX_FRACTION = _SP["max_fraction"]   # a bin's fraction of steady state is clamped to 0 .. this
START_MIN_STARTS = _SP["min_starts"]       # clean starts needed


def fit_start_profile(rows5: list[dict], bins: int = START_BINS, steady=START_STEADY,
                      defrost_ts: list[float] | None = None) -> tuple[list, int]:
    """Median heat / electricity per 5 min after a compressor start, relative to the steady
    value 45–60 min after the start. Only starts after a full 5 min off, followed by an hour
    of uninterrupted running without DHW. defrost_ts: starts of hours with a defrost; a start in
    such an hour or up to 30 min after it is a restart after a defrost, not a normal start."""
    n_need = steady[1]
    heat, elec = [[] for _ in range(bins)], [[] for _ in range(bins)]
    n = 0
    for i in range(1, len(rows5) - n_need):
        prev, win = rows5[i - 1], rows5[i:i + n_need]
        if not _ok(prev.get("fmax")) or prev["fmax"] > 0 or not _ok(win[0].get("fmax")) or win[0]["fmax"] <= 0:
            continue
        if any(b["ts"] - a["ts"] != 300 for a, b in zip([prev] + win, win)):
            continue
        if any(not _ok(r.get("fmin"), r.get("q"), r.get("pel")) or r["fmin"] <= 0 for r in win[1:]):
            continue
        if any(_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW for r in win):
            continue
        if defrost_ts and any(0 <= win[0]["ts"] - d <= 3600 + START_AFTER_DEFROST_S for d in defrost_ts):
            continue                                 # restart after a defrost, not a normal start
        qs = sum(r["q"] for r in win[steady[0]:steady[1]]) / (steady[1] - steady[0])
        ps = sum(r["pel"] for r in win[steady[0]:steady[1]]) / (steady[1] - steady[0])
        if qs < HEATING_KW or ps < START_MIN_ELEC_KW:
            continue
        n += 1
        for k in range(bins):
            heat[k].append(min(START_MAX_FRACTION, max(0.0, win[k]["q"] / qs)))
            elec[k].append(min(START_MAX_FRACTION, max(0.0, win[k]["pel"] / ps)))
    if n < START_MIN_STARTS:
        return [], n
    return [{"minute": 5 * k, "heat": round(_pct(heat[k], 0.5), 3), "elec": round(_pct(elec[k], 0.5), 3)}
            for k in range(bins)], n
