"""Fitting the models (model.py) on hourly statistics: the house, the COP (Carnot fit, and the low-output
gain on the service-manual table with the heat per Hz), the emitters, Q_min at the lowest compressor frequency
and the start-up profile, over one window of heating days. Pure Python (no numpy)."""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from . import reference_tables
from .config import CFG
from .linalg import _ok, _pct, _solve_normal
from .model import (Params, base_cop, cop, cop_carnot, defrost_zone, heat_at, local_air, local_hour, mass_rows,
                    mass_step, room_step, smooth_irr_rows, t_eff)

_FIT = CFG["fit"]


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
    local_air: dict = field(default_factory=dict)    # fit_local_air: the air at the unit and the alternative sensor's reading
    off_drop: dict = field(default_factory=dict)     # fit_off_drop: the drop after the heat stops, from 5-minute data
    water_loop: dict = field(default_factory=dict)   # fit_water_loop: capacity, emitter U and n, in use or why not
    power_model: dict = field(default_factory=dict)  # powermodel.fit_power_model: electricity per Hz and high pressure
    house_diag: dict = field(default_factory=dict)   # a rejected house fit: what it had to work with
    start_profile: list = field(default_factory=list)  # [{"minute", "heat", "elec"}, ...]
    n_starts: int = 0


def fit_all(rows: list[dict], defaults: Params, rows5: list[dict] | None = None,
            defrost_hours: set | None = None, defrost_ts: list[float] | None = None,
            table: dict | None = None, heat_days: int | None = None, emitters_ok: bool = False) -> FitResult:
    """rows: hourly dicts sorted by ts with keys
    ts, room, out, wind, irr, q (kW heat), pel (kW el), dhw (kW), flow (°C outlet),
    and optionally fmin / fmax (hourly min / max compressor frequency, Hz).
    rows5: 5-minute dicts with ts, q, pel, dhw, fmin, fmax (for the start-up profile)."""
    res = FitResult()
    msgs = []
    p = Params(**defaults.as_dict())
    tm = dict(zip((r["ts"] for r in rows), mass_rows(rows)))   # building-mass temperature, warmed up before the window
    rows = last_heating_days(rows, heat_days)          # one window for the house and the heat pump

    # the emitter law and the water's capacity come from the Water loop model (fit_water_loop, run first); the House
    # model takes its room heat from the water node, or the measured heat until the emitter law is usable (emitters_ok)
    ph = p if emitters_ok else Params(**{**p.as_dict(), "emitter_u": 0.0})
    _fit_house(rows, ph, res, msgs, tm, rows5)
    if not emitters_ok:                                # the house fit's own parameters back on p, the emitters' kept
        p = Params(**{**ph.as_dict(), "emitter_u": p.emitter_u})
    _fit_cop(rows, p, res, msgs, defrost_hours)

    # ---- the air at the outdoor unit and the alternative sensor's reading (heat pump's own outdoor reading)
    la = fit_local_air(rows)
    for key, pre in (("air", "air_"), ("alt", "alt_")):
        if la[key] is None:
            msgs.append(f"{'air at the unit' if key == 'air' else 'alternative sensor reading'}: too few hours, the values in use are kept")
            continue
        for f in ("offset", "sun", "wind"):
            setattr(p, pre + f, la[key][f])
            res.params[pre + f] = la[key][f]
    res.local_air = la

    # ---- table COP × low-load factor (cop_source "table"), read at the air at the unit
    if table:
        tab = fit_cop_table(rows, table, defrost_hours, p=p)
        if tab is None:
            msgs.append("table COP: too few hours running the whole hour")
        else:
            p.cop_part, p.hz_kw0, p.hz_kw1, p.hz_c = tab["cop_part"], tab["hz_kw0"], tab["hz_kw1"], tab["hz_c"]
            res.params.update(cop_part=p.cop_part, hz_kw0=p.hz_kw0, hz_kw1=p.hz_kw1, hz_c=p.hz_c)
            res.cop_table = tab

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


COMPLETE_KEYS = ("room", "out", "q", "wind", "irr", "flow")   # a fit input; counted where its source has any data
COMPLETE_DAY_H = _FIT["complete_day_hours"]                    # hours of a day that must have every input


def complete_days(rows: list[dict]) -> set[int]:
    """Days (UTC, as ts // 86400) with every fit input in at least COMPLETE_DAY_H hours: room, outdoor and heat, and
    wind, sun and flow where those sources have any data in the rows (an input the user has not set stays out of
    it). The fit and its window count only these: before 0.28 a day with heating but without room data (here 175
    days, a room sensor without statistics from Nov 2025 to May 2026) took a place in the window and gave
    nothing, so at the start of a season a 60-day window held 6 days of data (heat loss fitted at 1.25 kW/K)."""
    keys = [k for k in COMPLETE_KEYS if any(_ok(r.get(k)) for r in rows)]
    n: dict[int, int] = {}
    for r in rows:
        if all(_ok(r.get(k)) for k in keys):
            d = int(r["ts"]) // 86400
            n[d] = n.get(d, 0) + 1
    return {d for d, h in n.items() if h >= COMPLETE_DAY_H}


def heating_days(rows: list[dict]) -> set[int]:
    """Days (UTC, as ts // 86400) with at least HEAT_DAY_MIN_H hours of heating and complete data (complete_days).
    The house fit only uses these: a summer or autumn without heating (windows open, strong sun, no heat input) is
    a different house, and fitting it in made the thermal mass come out twice as large. Tested walk-forward over
    the past year: 1-8 h all about equal, stricter (only cold days left) worse."""
    n: dict[int, int] = {}
    for r in rows:
        if _ok(r.get("q")) and r["q"] >= HEAT_HOUR_KW:
            d = int(r["ts"]) // 86400
            n[d] = n.get(d, 0) + 1
    full = complete_days(rows)
    return {d for d, h in n.items() if h >= HEAT_DAY_MIN_H and d in full}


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


def room_heat_series(rows: list[dict], p: Params | None, rows5: list[dict] | None = None) -> dict:
    """The heat into the room per hourly row (by ts), from the Water loop model's water node in every hour, heating
    or not: the measured house heat goes into the water (model.water_step, its capacity model.water_mass: the fitted
    one or the default), the emitters give emit(water − room) to the room, so after a stop the cooling water keeps
    warming the room and after a start the water warms first, exactly as the plan's simulation and the live node.
    Within an hour with all twelve 5-minute rows (rows5) the node steps per 5 minutes (the hour's mean), else once
    per hour; the state is carried from hour to hour and starts at the measured water (or the steady state) after a
    gap. A heating hour without a flow reading is a gap (None; without HeishaMon nothing runs). Without an accepted
    emitter law (p.emitter_u 0, the bootstrap): the measured heat. (Before 0.28: the emitter law on the measured flow
    while heating, the measured heat otherwise; walk-forward then 0.197 → 0.176 K against the measured heat.)"""
    from .model import water_steady, water_step
    if p is None or not HOUSE_EMITTER_HEAT or p.emitter_u <= 0:
        return {r["ts"]: r.get("q") for r in rows}
    five: dict[int, list[dict]] = {}
    for r in rows5 or ():
        if _ok(r.get("q")):
            five.setdefault(int(r["ts"]) // 3600 * 3600, []).append(r)
    out, x, prev = {}, None, None
    for r in rows:
        ts, q = r["ts"], r.get("q")
        if prev is None or ts - prev != 3600:
            x = None
        prev = ts
        if not _ok(q) or (q >= HEATING_KW and not _ok(r.get("flow"), r.get("room"))):
            out[ts], x = None, None
            continue
        if x is None:
            x = max(0.0, _water(p, r) - r["room"]) if _ok(r.get("flow"), r.get("room")) else water_steady(p, max(0.0, q))
        f = five.get(int(ts))
        if f and len(f) == 12:
            e = 0.0
            for s in sorted(f, key=lambda z: z["ts"]):
                x, qr = water_step(p, x, max(0.0, s["q"]), 1.0 / 12.0)
                e += qr / 12.0
            out[ts] = e
        else:
            x, out[ts] = water_step(p, x, max(0.0, q), 1.0)
    return out


def _profile_cols(ts: float) -> list[float]:
    """The internal gains' daily profile (model.gain_profile) as regression columns, at the middle of the hour."""
    if not HOUSE_GAIN_PROFILE:
        return []
    from .model import local_hour
    a = 2.0 * math.pi * local_hour(ts + 1800) / 24.0
    return [math.cos(a), math.sin(a), math.cos(2 * a), math.sin(2 * a)]


def _house_xy(rows: list[dict], hd: set[int], sun: bool, tm: dict | None, p: Params | None = None,
              rh: dict | None = None):
    """Regression rows: ΔT_k against the drivers. With tm (building-mass temperature by ts): q_k and the mass
    term T_m − T; without: q_k and q_{k−1} (one node, the lag standing in for the mass). q: room_heat (the
    radiators' output while heating, with p); the internal gains' daily profile as four more columns."""
    slow = smooth_irr_rows(rows)
    rh = room_heat_series(rows, p) if rh is None else rh
    X, y = [], []
    for k in range(1, len(rows) - 1):
        r0, r1, rp = rows[k], rows[k + 1], rows[k - 1]
        if r1["ts"] - r0["ts"] != 3600 or r0["ts"] - rp["ts"] != 3600:
            continue
        w = r0.get("wind") if _ok(r0.get("wind")) else 0.0
        irr = r0.get("irr") if _ok(r0.get("irr")) else 0.0
        if not _ok(r0["room"], r1["room"], r0["out"], r0["q"], rp["q"]) or int(r0["ts"]) // 86400 not in hd:
            continue
        third = None
        if tm is not None:
            third = tm.get(r0["ts"])
            if third is None:
                continue
            third -= r0["room"]
        qr = rh.get(r0["ts"])
        if qr is None:                                 # heating without a flow reading: a gap
            continue
        d = r0["out"] - r0["room"]
        X.append([d, w * d, qr, rp["q"] if tm is None else third] + ([irr, slow[k]] if sun else []) + [1.0]
                 + _profile_cols(r0["ts"]))
        y.append(r1["room"] - r0["room"])
    return X, y


def _fit_house(rows: list[dict], p: Params, res: FitResult, msgs: list[str], tm: dict | None = None,
               rows5: list[dict] | None = None) -> None:
    """House, over the hours of heating days only (heating_days):
        ΔT_k = a1·(To−T) + a2·w·(To−T) + b·Q_k + m·(T_m − T) + c·I + cs·I_slow + d
    with T_m the building mass (the room smoothed over MASS_TAU_H): C = 1/b, Hm = m·C. Tested walk-forward
    (60 heating days, three periods) against the one-node fit with Q_{k−1}: the room error 24 h ahead 21-50 %
    smaller, at every horizon better; the lag only mimicked the heat going into the walls. Without a usable
    mass term (no tm, m ≤ 0) the one-node fit with Q_{k−1}, C = 1/(b0 + b1), Hm = 0."""
    hd = heating_days(rows)
    rh = room_heat_series(rows, p, rows5)              # the room heat from the water node, every hour (once)
    sun = any(_ok(r.get("irr")) and r["irr"] > 0 for r in rows)   # no irradiance: leave the sun out
    tried = []                                        # why each form was rejected (for the status)
    for mass in ((True, False) if tm is not None else (False,)):
        X, y = _house_xy(rows, hd, sun, tm if mass else None, p, rh)
        res.hours_house = len(X)
        # an input with no history (a wind source without statistics: every reading 0) gives an all-zero column
        # and no unique solution: leave such columns out, their coefficient 0
        zero = [j for j in range(len(X[0])) if all(row[j] == 0.0 for row in X)] if X else []
        Xu = [[v for j, v in enumerate(row) if j not in zero] for row in X] if zero else X
        sol = _solve_normal(Xu, y) if len(X) >= HOUSE_MIN_HOURS else None
        if sol is None:
            if len(X) >= HOUSE_MIN_HOURS:
                tried.append(f"{'with building mass' if mass else 'one node'}: no unique solution (an input does not vary)")
            continue
        coef, se, r2, _ = sol
        for j in zero:                               # back to the full layout
            coef, se = coef[:j] + [0.0] + coef[j:], se[:j] + [0.0] + se[j:]
        if 1 in zero and not any(m.startswith("house: no wind") for m in msgs):
            msgs.append("house: no wind readings, the wind term is left out")
        if not sun:                                  # same layout as with the sun columns
            coef, se = coef[:4] + [0.0, 0.0] + coef[4:], se[:4] + [0.0, 0.0] + se[4:]
        prof = coef[7:11] if HOUSE_GAIN_PROFILE else [0.0, 0.0, 0.0, 0.0]
        a1, a2, b0, b1, c, cs, d = coef[:7]
        bsum = b0 if mass else b0 + b1
        if bsum <= 0 or a1 <= 0 or (mass and b1 <= 0):
            bad = ([f"heat → room {bsum:+.4f} K per kWh"] if bsum <= 0 else []) + \
                  ([f"heat loss {a1:+.4f} K/h per K"] if a1 <= 0 else []) + \
                  ([f"building-mass coupling {b1:+.4f}"] if mass and b1 <= 0 else [])
            tried.append(f"{'with building mass' if mass else 'one node'}: {', '.join(bad)} (must be > 0)")
            continue
        C = 1.0 / bsum
        p.thermal_mass, p.heat_loss = C, a1 * C
        p.heat_loss_wind, p.internal_gain = a2 * C, d * C
        p.sun_gain, p.sun_gain_slow = c * C, cs * C
        p.mass_coupling = b1 * C if mass else 0.0
        p.gain_c1, p.gain_s1, p.gain_c2, p.gain_s2 = (v * C for v in prof)
        res.house_r2 = r2
        res.stderr.update(heat_loss=se[0] * C, heat_loss_wind=se[1] * C,
                          thermal_mass=C * C * (se[2] if mass else math.sqrt(se[2] ** 2 + se[3] ** 2)),
                          internal_gain=se[6] * C)
        if mass:
            res.stderr.update(mass_coupling=se[3] * C)
        if sun:
            res.stderr.update(sun_gain=se[4] * C, sun_gain_slow=se[5] * C)
        res.params.update(heat_loss=p.heat_loss, heat_loss_wind=p.heat_loss_wind,
                          thermal_mass=p.thermal_mass, mass_coupling=p.mass_coupling, sun_gain=p.sun_gain,
                          sun_gain_slow=p.sun_gain_slow, internal_gain=p.internal_gain,
                          gain_c1=p.gain_c1, gain_s1=p.gain_s1, gain_c2=p.gain_c2, gain_s2=p.gain_s2)
        if not mass and tm is not None:
            msgs.append("house: no building-mass term found (one node)")
        res.house_rmse_24h, res.validation = _validate(rows, p, hd, tm if mass else None, rh)
        return
    X, _ = _house_xy(rows, hd, sun, None, p, rh)
    res.house_diag = _house_diag(rows, hd, X, tried)
    if len(X) < HOUSE_MIN_HOURS:
        msgs.append(f"house: too little data ({len(X)} usable hours, need {HOUSE_MIN_HOURS}); {res.house_diag['summary']}")
    else:
        msgs.append(f"house: no physical solution ({'; '.join(tried)}); {res.house_diag['summary']}"
                    + (f"; {res.house_diag['hint']}" if res.house_diag.get("hint") else "")
                    + "; see docs/troubleshooting.md")


def _house_diag(rows: list[dict], hd: set[int], X: list, tried: list[str]) -> dict:
    """What the house fit had to work with after filtering (for a rejected fit): hours, hours with heat, the
    ranges of room, outdoor and heat, and a hint when another heat source is likely (few heated hours while the
    room holds: a boiler on its own thermostat, a stove)."""
    use = [r for r in rows if int(r["ts"]) // 86400 in hd and _ok(r.get("room"), r.get("out"), r.get("q"))]
    def rng(k):
        v = [r[k] for r in use]
        return [round(min(v), 1), round(max(v), 1)] if v else None
    heated = sum(1 for r in use if r["q"] >= HEATING_KW)
    out = {"hours": len(X), "heating_days": len(hd), "hours_with_heat": heated, "room": rng("room"),
           "outdoor": rng("out"), "heat": rng("q"), "rejected": tried}
    mean_q = sum(r["q"] for r in use) / len(use) if use else 0.0
    mean_dt = sum(r["room"] - r["out"] for r in use) / len(use) if use else 0.0
    out["summary"] = (f"{len(X)} hours on {len(hd)} heating days, {heated} of them with heat; room "
                      f"{out['room'][0]}–{out['room'][1]} °C, outdoor {out['outdoor'][0]}–{out['outdoor'][1]} °C, "
                      f"heat {out['heat'][0]}–{out['heat'][1]} kW" if use else f"{len(X)} hours")
    if use and (heated < 0.3 * len(use) or mean_q < 0.05 * max(1.0, mean_dt)):
        out["hint"] = ("few hours with measured heat while the house stays warm: is another heat source heating it "
                       "(a boiler on its own thermostat, a stove)? Set its activity as the source *Boiler active* so "
                       "those hours are left out")
    return out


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


def _water(p: Params, r: dict) -> float:
    """The heating water's mean temperature in a row (model.water_reading: outlet and inlet with Params.loop_dt)."""
    from .model import water_reading
    return water_reading(p, r["flow"], r.get("inlet") if _ok(r.get("inlet")) else None, r.get("q"))


EMITTER_U_REL_SD = 0.10          # an emitter fit with U less certain than this (relative standard error) is not used
EMITTER_DESIGN_OUT = -10.0       # °C: the design outdoor temperature (Q_design = the house's heat loss there)
EMITTER_DESIGN_ROOM = 20.0
EMITTER_DESIGN_DT = (5.0, 40.0)  # K: the mean water − room at the design heat, a logical range
EMITTER_EN442 = (2.0, 60.0)      # kW at 50 K (EN 442 rating) without a house model yet


def house_known(p: Params) -> bool:
    """A house model in use (its heat loss differs from the default): the emitter range then from its design heat."""
    return p.heat_loss > 0 and abs(p.heat_loss - CFG["model_defaults"]["heat_loss"]) > 1e-9


def emitter_range(p: Params, n: float, house_known: bool) -> tuple[float, float, str]:
    """The logical range of U (kW/K^n) for this house: the design heat Q_design (heat loss at −10 °C) delivered at
    a mean water 5–40 K above the room; without a house model yet the emitters' rating 2–60 kW at 50 K (EN 442)."""
    if house_known and p.heat_loss > 0:
        q = p.heat_loss * (EMITTER_DESIGN_ROOM - EMITTER_DESIGN_OUT)
        lo, hi = EMITTER_DESIGN_DT
        return q / hi ** n, q / lo ** n, f"Q_design {q:.1f} kW at {lo:g}-{hi:g} K"
    lo, hi = EMITTER_EN442
    return lo / 50.0 ** n, hi / 50.0 ** n, f"{lo:g}-{hi:g} kW at 50 K (EN 442; no house model yet)"

def _validate(rows: list[dict], p: Params, days: set[int] | None = None, tm: dict | None = None,
              rh: dict | None = None):
    """Free-running simulation, reset to the measurement every 24 h (on `days` only, when given); the
    building mass (tm: measured, by ts) is reset with it and then follows the simulated room.
    Returns (rmse, series)."""
    err, series = [], []
    t_sim = t_m = None
    slow = smooth_irr_rows(rows)
    rh = room_heat_series(rows, p) if rh is None else rh
    for k, r in enumerate(rows):
        if not _ok(r["room"], r["out"], r["q"]) or (days is not None and int(r["ts"]) // 86400 not in days):
            t_sim = None
            continue
        if t_sim is None or k % VALIDATE_RESET_H == 0 or (k and r["ts"] - rows[k - 1]["ts"] != 3600):
            t_sim = r["room"]
            t_m = tm.get(r["ts"]) if tm else None
        else:
            err.append(t_sim - r["room"])
        series.append([r["ts"], round(r["room"], 2), round(t_sim, 2)])
        w = r["wind"] if _ok(r.get("wind")) else 0.0
        irr = r["irr"] if _ok(r.get("irr")) else 0.0
        qr = rh.get(r["ts"])
        if qr is None:                                 # heating without a flow reading: a gap, restart after it
            t_sim = None
            continue
        t_new = room_step(p, t_sim, qr, r["out"], w, irr, 1.0, slow[k], t_m, local_hour(r["ts"] + 1800))
        t_m = None if t_m is None else mass_step(t_m, t_new, 1.0)
        t_sim = t_new
    rmse = math.sqrt(sum(e * e for e in err) / len(err)) if err else math.nan
    return rmse, series[-168:]


HOUSE_EMITTER_HEAT = CFG["house"]["fit_emitter_heat"]   # the house fit takes the radiators' output while heating
HOUSE_GAIN_PROFILE = CFG["house"]["fit_gain_profile"]   # ... and the internal gains' daily profile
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


def _table_hours(rows: list[dict], table: dict, defrost_hours: set | None) -> list[dict]:
    """Hours for the table fits: the compressor ran the whole hour, heating only, no defrost, plausible COP."""
    cand = []
    for r in rows:
        if not _ok(r["q"], r["pel"], r["out"], r["flow"], r.get("f"), r.get("fmin")):
            continue
        if (r["fmin"] < CT_MIN_FMIN_HZ or r["q"] < CT_MIN_HEAT_KW or r["pel"] < CT_MIN_ELEC_KW
                or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW)):
            continue
        if r.get("heater") or (defrost_hours and int(r["ts"]) // 3600 in defrost_hours):
            continue
        if base_cop(table, t_eff(r["out"], r.get("rh")), r["flow"], r["q"]) is None:
            continue
        if not COP_PLAUSIBLE[0] < r["q"] / r["pel"] < COP_PLAUSIBLE[1]:
            continue
        cand.append(r)
    return cand


def fit_cop_table(rows: list[dict], table: dict, defrost_hours: set | None = None,
                  min_hours: int = CT_MIN_HOURS, p: Params | None = None) -> dict | None:
    """Low-output gain on the service-manual COP (table_cop), from hours the compressor ran the whole hour
    (no starts in them, which the start-up profile covers; no defrosts, whose reversed run and stops distort
    heat / electricity; they are not priced separately either: below 0 °C on the coil their cost and the
    humidity gain cancel). The table is read at the wet-bulb effective temperature (t_eff) when the hour has a
    humidity. First the heat per Hz (q = hz_c + f·(hz_kw0 + hz_kw1·T_out); a line through zero, hz_c = 0, when
    the hours do not span enough speeds to tell the offset from the slope). Then each hour's output q̂ from its
    measured Hz on that line, independent of the measured heat (with the measured heat on both sides, its noise
    pulls the gain to 0), and the gain a in COP = base COP(q̂) · env · (1 + a·max(0, 1 − q̂/q_ref)), weighted by
    electricity so it is right where the cost is. The table is read at the air at the unit (model.local_air of p;
    None: the station temperature)."""
    cand = _table_hours(rows, table, defrost_hours)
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
    pp = Params(**{**(p or Params()).as_dict(), "hz_kw0": k0, "hz_kw1": k1, "hz_c": c, "cop_part": 0.0})
    if p is None:
        pp.air_offset = pp.air_sun = pp.air_wind = 0.0
    pts = []                                           # (row, base COP at the air at the unit at q̂, gain term)
    for r in cand:
        qh = heat_at(pp, r["f"], r["out"])
        sc = base_cop(table, t_eff(r["out"] + local_air(pp, None, r.get("wind")), r.get("rh")), r["flow"], qh)   # no sun: model.table_cop
        if sc is None:
            continue
        ct = sc[0]
        pts.append((r, ct, max(0.0, 1.0 - qh / max(0.1, sc[1]))))
    if len(pts) < min_hours:
        return None
    num = sum(r["pel"] * gi * (r["q"] / r["pel"] / ct - 1.0) for r, ct, gi in pts)
    den = sum(r["pel"] * gi * gi for r, _, gi in pts)
    a = min(COP_PART_MAX, max(0.0, num / den)) if den > 0 else 0.0
    el = sum(r["pel"] for r, _, _ in pts)
    return {"cop_part": a, "hz_kw0": k0, "hz_kw1": k1, "hz_c": c, "hours": len(pts),
            "with_humidity": sum(1 for r, _, _ in pts if r.get("rh") is not None),
            "series": [t["name"] for t in reference_tables.series_of(table)],
            "electricity_table": round(sum(r["q"] / ct for r, ct, _ in pts) / el, 3),
            "electricity_fitted": round(sum(r["q"] / (ct * (1 + a * gi)) for r, ct, gi in pts) / el, 3)}


BOILER_ON_KW = CFG["hybrid"]["boiler_on_kw"]
BOILER_ACTIVE_MIN = CFG["hybrid"]["active_min"]   # the source Boiler active: above this the boiler counts as on


def boiler_on(r: dict) -> bool:
    """The boiler heated in this period: planned (row "boiler", sensor.wpo_boiler_heat) or really active (row
    "bact", the source Boiler active: its maximum in the period above BOILER_ACTIVE_MIN)."""
    return ((_ok(r.get("boiler")) and r["boiler"] > BOILER_ON_KW)
            or (_ok(r.get("bact")) and r["bact"] > BOILER_ACTIVE_MIN))


def drop_boiler_hours(rows: list[dict]) -> int:
    """Hours with the boiler on (boiler_on: planned, or active by the source Boiler active) get no heat, so every
    fit leaves them out: the boiler's heat is not measured, and in shadow mode a boiler on its own thermostat heats
    the house without any of it showing (issue #2: the house fit found no physical solution). Returns their number."""
    n = 0
    for r in rows:
        if boiler_on(r):
            r["q"], n = None, n + 1
    return n


_HO = CFG["house"]


def fit_off_drop(rows5: list[dict], p: Params, min_off_min: float = 15, min_on_min: float = 15) -> dict:
    """The extra drop of the room reading after the heat stops (Params.off_drop), from 5-minute rows (room, out,
    wind, irr, q, boiler). Every off block (heat < HEATING_KW for at least min_off_min, after at least min_on_min of
    heating) is followed for off_drop_horizon_h, past the restart: the room is simulated with the house model and
    the measured inputs, and the remaining error fitted as A × the drop state for A = 1 (model.drop_step: down
    while off, recovering while on), least squares in closed form. A short gap (a defrost of a few minutes) is not
    a block. Returns {"blocks", "off_drop" (None with fewer than off_drop_min_blocks), "rmse_before", "rmse_after"}."""
    from .model import drop_step, mass_step, smooth_irr, water_step
    rr = sorted((dict(r) for r in rows5), key=lambda r: r["ts"])
    last: dict = {}
    for r in rr:                                       # short gaps held; boiler steps: heat unknown
        for k in ("out", "wind", "irr", "q"):
            if _ok(r.get(k)):
                last[k] = r[k]
            else:
                r[k] = last.get(k)
        if boiler_on(r):
            r["q"] = None
    tm = sl = None
    for r in rr:
        r["tm"], r["sl"] = tm, sl
        sl = smooth_irr(sl, r["irr"] or 0.0, 1 / 12) if _ok(r.get("irr")) else sl
        if _ok(r.get("room")):
            tm = mass_step(tm, r["room"], 1 / 12)
    off = lambda r: _ok(r.get("q")) and r["q"] < HEATING_KW
    on = lambda r: _ok(r.get("q")) and r["q"] >= HEATING_KW
    n_off, n_on, n_h = max(1, round(min_off_min / 5)), max(1, round(min_on_min / 5)), int(_HO["off_drop_horizon_h"] * 12)
    unit = Params(off_drop=1.0)
    pts, blocks, k = [], 0, max(n_on, int(MASS_WARM_5MIN))
    while k < len(rr) - n_off:
        if all(off(rr[j]) for j in range(k, k + n_off)) and all(on(rr[j]) for j in range(k - n_on, k)) \
                and _ok(rr[k].get("room"), rr[k].get("tm")):
            e = k
            while e < len(rr) and off(rr[e]):
                e += 1
            t, tmm, g, ok = rr[k]["room"], rr[k]["tm"], 0.0, False
            prev = rr[k - 1]                           # the water from the last reading with the pump running
            x = (_water(p, prev) - prev["room"]) if p.water_mass > 0 and _ok(prev.get("flow"), prev.get("room")) else None
            for j in range(k, min(k + n_h, len(rr) - 1)):
                r = rr[j]
                if not _ok(r.get("out"), r.get("q")):
                    break
                q_room = r["q"]
                if x is not None:
                    x, q_room = water_step(p, x, r["q"], 1 / 12)
                t = room_step(p, t, q_room, r["out"], r.get("wind") or 0.0, r.get("irr") or 0.0, 1 / 12, r.get("sl"), tmm,
                              local_hour(r["ts"] + 150))
                tmm = mass_step(tmm, t, 1 / 12)
                g = drop_step(g, off(r), unit, 1 / 12)
                y = rr[j + 1].get("room")
                if _ok(y):
                    pts.append((t - y, -g))
                    ok = True
            blocks += ok
            k = e
        else:
            k += 1
    out = {"blocks": blocks, "off_drop": None, "points": len(pts),
           "days": round((rr[-1]["ts"] - rr[0]["ts"]) / 86400, 1) if rr else 0}
    if not pts or not any(g for _, g in pts):
        return out
    a = max(0.0, min(1.0, sum(e * g for e, g in pts) / sum(g * g for _, g in pts)))
    out["rmse_before"] = round(math.sqrt(sum(e * e for e, _ in pts) / len(pts)), 3)
    out["rmse_after"] = round(math.sqrt(sum((e - a * g) ** 2 for e, g in pts) / len(pts)), 3)
    if blocks >= _HO["off_drop_min_blocks"]:
        out["off_drop"] = round(a, 3) if a >= _HO["off_drop_min_k"] else 0.0   # too small to plan with
    return out


def water_loop_error(rows5: list[dict], p: Params, c: float) -> dict:
    """The Water loop model's error at capacity c (kWh/K) with p's emitter law, on 5-minute rows (room, q = the
    house heat, flow = outlet, inlet, flow_min, dhw): the water is simulated along the whole series with the measured
    heat (model.water_step: warming while heating, cooling through the emitters while off) and compared every 5
    minutes with the heat pump heating against the water's mean as measured (_water: from outlet and inlet with
    Params.loop_dt, so the pump flow of the time counts). The simulation restarts from the measured water after a
    gap, a defrost or hot water (the model is not meant for them). Measured here: 0.88 K rms at 0.10 kWh/K against
    1.32 K for a water always at its steady value. → {"rmse", "rmse_steady" (the steady water's error), "hours"
    (of heating compared), "enough" (at least water_min_hours), "days" ({day: [squared error sum, points]}, for the
    leave-one-day-out spread)}"""
    from .model import water_steady, water_step
    rr = sorted(rows5, key=lambda r: r["ts"])
    on = lambda r: _ok(r.get("q")) and r["q"] >= HEATING_KW
    skip = lambda r: ((_ok(r.get("flow_min"), r.get("inlet")) and r["flow_min"] < r["inlet"] - 1.0)
                      or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) or not _ok(r.get("room"), r.get("q")))

    def run(c: float, u: float | None = None):
        pc = Params(**{**p.as_dict(), "water_mass": c, **({"emitter_u": u} if u is not None else {})})
        x, se, ss, n, days = None, 0.0, 0.0, 0, {}
        for k in range(1, len(rr)):
            r, prev = rr[k], rr[k - 1]
            if skip(r) or r["ts"] - prev["ts"] > 600:
                x = None
                continue
            if x is None:
                if not (on(prev) and _ok(prev.get("flow"), prev.get("room"))) or skip(prev):
                    continue
                x = _water(p, prev) - prev["room"]
            x2 = water_step(pc, x, max(0.0, r["q"]), 1 / 12)[0]
            if on(r) and _ok(r.get("flow")):               # the water's mean as measured (_water), against the model's
                w = _water(p, r)
                e2 = (r["room"] + 0.5 * (x + x2) - w) ** 2
                se += e2
                ss += (r["room"] + water_steady(p, r["q"]) - w) ** 2
                n += 1
                d = days.setdefault(int(r["ts"]) // 86400, [0.0, 0])
                d[0] += e2
                d[1] += 1
            x = x2
        return se, ss, n, days

    se, ss, n, days = run(c)
    if not n:
        return {"rmse": None, "rmse_steady": None, "hours": 0.0, "enough": False, "days": {}}
    return {"rmse": math.sqrt(se / n), "rmse_steady": round(math.sqrt(ss / n), 2), "hours": round(n / 12, 1),
            "enough": n / 12 >= _HO["water_min_hours"], "days": days}

EMITTER_N_GRID = (1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6)   # fancoils ≈ 1.0, underfloor ≈ 1.1, radiators ≈ 1.3; on the
                                                        # developer's house the best n sat at 1.4, the old edge (9 Dec)
EMITTER_N_MAX_SD = 0.1     # the fitted n is used only when this certain (leave-one-day-out spread), else the start
EMITTER_N_START = 1.2      # n until the Water loop model fits it to ±0.1 (the type is fitted, not asked)
EMITTER_TYPE_N = {"radiators": 1.3, "underfloor": 1.1, "fancoil": 1.0}   # the advanced override only: it pins n


def _best_n(scores: dict) -> float:
    """The n of the least error over the grid, refined by a parabola through the best point and its neighbours
    (at the grid's edge: the edge)."""
    ns = sorted(scores)
    k = min(range(len(ns)), key=lambda i: scores[ns[i]])
    if k == 0 or k == len(ns) - 1:
        return ns[k]
    (x0, x1, x2), (y0, y1, y2) = ns[k - 1:k + 2], [scores[x] for x in ns[k - 1:k + 2]]
    den = (y0 - 2 * y1 + y2)
    return x1 if den <= 0 else x1 + 0.5 * (x1 - x0) * (y0 - y2) / den


def emitter_n_spread(days_by_n: dict) -> tuple[float | None, bool]:
    """The fitted n's uncertainty by leaving one day out (jackknife): per day the best n (_best_n) on the other days'
    errors (days_by_n: {n: {day: [squared error sum, points]}} at each n's fit), sd = √((D−1)/D · Σ(n_i − n̄)²).
    → (sd, at_edge): sd None with fewer than 3 days; at_edge when the best n over all days lies at the grid's edge
    (then n is not determined: the gate fails)."""
    ns = sorted(days_by_n)
    if len(ns) < 3:
        return None, False
    tot = {n: [sum(v[0] for v in days_by_n[n].values()), sum(v[1] for v in days_by_n[n].values())] for n in ns}
    if any(t[1] == 0 for t in tot.values()):
        return None, False
    full = {n: tot[n][0] / tot[n][1] for n in ns}
    k = min(ns, key=full.get)
    at_edge = k in (ns[0], ns[-1])
    days = sorted(set().union(*[set(days_by_n[n]) for n in ns]))
    if len(days) < 3:
        return None, at_edge
    est = []
    for d in days:
        sc = {}
        for n in ns:
            e, c = days_by_n[n].get(d, [0.0, 0])
            if tot[n][1] - c <= 0:
                break
            sc[n] = (tot[n][0] - e) / (tot[n][1] - c)
        else:
            est.append(_best_n(sc))
    if len(est) < 3:
        return None, at_edge
    m = sum(est) / len(est)
    return math.sqrt((len(est) - 1) / len(est) * sum((x - m) ** 2 for x in est)), at_edge


def _golden(f, lo: float, hi: float, steps: int = 12) -> tuple[float, float]:
    """Minimum of a unimodal f on [lo, hi]: (x, f(x))."""
    g = 0.6180339887
    a, b = lo, hi
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = f(c), f(d)
    for _ in range(steps):
        if fc <= fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = f(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = f(d)
    return (c, fc) if fc <= fd else (d, fd)


def _profile_sd(f, x0: float, h: float, hours: float) -> float | None:
    """The standard error of a parameter at its best x0 from the error profile f (rmse): a parabola in rmse² through
    x0 ± h, sd = rmse / √(hours · a); None when flat."""
    y0, ym, yp = f(x0) ** 2, f(x0 - h) ** 2, f(x0 + h) ** 2
    a = (yp + ym - 2 * y0) / (2 * h * h)
    return math.sqrt(y0) / math.sqrt(hours * a) if a > 0 and hours > 0 else None


def fit_water_loop(rows5: list[dict], p: Params, n_default: float | None = None, fit_n: bool = True,
                   house_known: bool = False) -> dict:
    """The Water loop model's one fit: the water's heat capacity, the emitter law's U and its exponent n together on
    5-minute rows (the integration's own history over the House model's window), by the same simulation
    (water_loop_error), searched by golden sections (U as the output at 12 K water excess in log steps, and the
    capacity, in turn). n: over 1.0-1.6 (fit_n), used when certain to ±EMITTER_N_MAX_SD (emitter_n_spread: leave one day out) and not
    at the range's edge, else
    n_default (EMITTER_N_START, the last certain fit, or the override's), and U and the capacity are fitted again at it; the
    range check for U uses that n. U: used only within the logical
    range for the house (emitter_range: the design heat at 5-40 K, or EN 442 without a house model, house_known) and
    certain to ±EMITTER_U_REL_SD; else not in use (the House model takes the measured heat: the bootstrap). On the
    developer's 7 days (excess 5-13 K) the 1 h return error by n: 1.0 0.91 K, 1.1 0.79, 1.3 0.66, 1.4 0.65.
    Returns {"water_mass", "emitter_u", "emitter_n" (None where not usable), "emitter_u_fitted", "emitter_u_rel_sd",
    "emitter_u_ok", "range", "range_from", "why", "emitter_n_fitted", "emitter_n_sd", "emitter_n_at_edge", "emitter_n_ok", "n_from",
    "n_scores", "rmse", "rmse_steady", "hours"}."""
    n_default = p.emitter_n if n_default is None else n_default
    q12 = p.emitter_u * 12.0 ** p.emitter_n if p.emitter_u > 0 else 0.35 * 12.0 ** 1.3   # the search's centre

    def search(n: float):
        def err(lq, c):
            r = water_loop_error(rows5, Params(**{**p.as_dict(), "emitter_u": q12 * math.exp(lq) / 12.0 ** n,
                                                  "emitter_n": n}), c)
            return r["rmse"] if r["rmse"] is not None else 1e9
        lq, c = 0.0, (p.water_mass if p.water_mass and p.water_mass > 0 else 0.16)
        # coordinate search: U, then the capacity; then once more in a narrow range around both (a daily fit over
        # 30 days of 5-minute rows: about 50 simulations per n)
        lq, _e = _golden(lambda x: err(x, c), math.log(0.2), math.log(5.0))
        c, _e = _golden(lambda x: err(lq, x), 0.02, 0.6)
        lq, _e = _golden(lambda x: err(x, c), lq - 0.3, lq + 0.3, 9)
        c, _e = _golden(lambda x: err(lq, x), max(0.02, c - 0.08), c + 0.08, 9)
        u = q12 * math.exp(lq) / 12.0 ** n
        return u, c, lq, err, water_loop_error(rows5, Params(**{**p.as_dict(), "emitter_u": u, "emitter_n": n}), c)

    none = {"water_mass": None, "emitter_u": None, "emitter_n": None, "emitter_u_ok": False, "emitter_n_ok": False,
            "hours": 0.0, "why": "no heating in the 5-minute history"}
    fits, scores = {}, {}
    for n in (EMITTER_N_GRID if fit_n else ()):
        u, c, lq, err, r = search(n)
        if r["rmse"] is not None:
            fits[n], scores[n] = (u, c, lq, err, r), round(r["rmse"], 3)
    n_fit = min(scores, key=scores.get) if scores else None
    sd, at_edge = emitter_n_spread({k: v[4]["days"] for k, v in fits.items()}) if n_fit is not None else (None, False)
    n_ok = n_fit is not None and not at_edge and sd is not None and sd <= EMITTER_N_MAX_SD
    if n_ok:
        n, n_from = n_fit, f"fitted, ± {sd:.2f} (leave one day out)"
    else:
        n = n_default
        n_from = (f"{n_default:g}, not fitted" if not fit_n else
                  f"{n_default:g} until fitted; fitted n {n_fit} not used: " +
                  ("at the range's edge" if at_edge else "uncertain" if sd is None else f"± {sd:.2f} > {EMITTER_N_MAX_SD:g}"))
    if n not in fits:
        u, c, lq, err, r = search(n)
        if r["rmse"] is None:
            return {**none, "n_scores": scores}
        fits[n] = (u, c, lq, err, r)
    u, c, lq, err, r = fits[n]
    rel = _profile_sd(lambda x: err(x, c), lq, 0.05, r["hours"])
    lo, hi, what = emitter_range(p, n, house_known)
    why = None
    if not r["enough"]:
        why = f"too little heating ({r['hours']} h)"
    elif rel is None or rel > EMITTER_U_REL_SD:
        why = "U uncertain" + ("" if rel is None else f" (±{100 * rel:.0f} % > {100 * EMITTER_U_REL_SD:.0f} %)")
    elif not lo <= u <= hi:
        why = f"U {u:.3f} outside {lo:.3f}-{hi:.3f} ({what})"
    return {"water_mass": round(c, 3) if r["enough"] else None, "emitter_u": round(u, 4) if why is None else None,
            "emitter_n": n, "emitter_u_fitted": round(u, 4), "emitter_u_rel_sd": None if rel is None else round(rel, 4),
            "emitter_u_ok": why is None, "range": [round(lo, 4), round(hi, 4)], "range_from": what, "why": why,
            "emitter_n_fitted": n_fit, "emitter_n_sd": None if sd is None else round(sd, 3), "emitter_n_at_edge": at_edge, "emitter_n_ok": n_ok,
            "n_from": n_from, "n_scores": scores, "rmse": round(r["rmse"], 2), "rmse_steady": r["rmse_steady"],
            "hours": r["hours"]}

MASS_WARM_5MIN = 12 * 12                               # 5-minute steps: the mass temperature settles first (12 h)
NET_RATIO_MIN_HOURS = _FIT["net_ratio_min_hours"]
NET_RATIO_RANGE = tuple(_FIT["net_ratio_range"])


def heat_scale(rows: list[dict], net_q: dict[int, float]) -> tuple[float, int]:
    """Net heat / HeishaMon heat over the hours with both (heating, no hot water): (ratio, hours). The net heat
    (flow × ΔT with the learned sensor offset) is what the integration sees live; HeishaMon's own heat read
    3-6 % lower here. With too few hours: (1.0, hours)."""
    a = b = 0.0
    n = 0
    for r in rows:
        q, nq = r.get("q"), net_q.get(r["ts"])
        if not _ok(q, nq) or q < HEATING_KW or nq < HEATING_KW or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW):
            continue
        a, b, n = a + nq, b + q, n + 1
    if n < NET_RATIO_MIN_HOURS or b <= 0:
        return 1.0, n
    return min(NET_RATIO_RANGE[1], max(NET_RATIO_RANGE[0], a / b)), n


def scale_heat(rows: list[dict], net_q: dict[int, float], ratio: float) -> int:
    """In place: the net heat where recorded, else HeishaMon's heat × ratio. Returns the hours with net heat."""
    n = 0
    for r in rows:
        nq = net_q.get(r["ts"])
        if _ok(nq):
            r["q"], n = nq, n + 1
        elif _ok(r.get("q")):
            r["q"] = r["q"] * ratio
    return n


_CA = _FIT["local_air"]
AIR_MIN_OFF = _CA["min_hours_off"]
AIR_MIN_ON = _CA["min_hours_on"]
AIR_ON_BELOW = _CA["on_below_k"]
AIR_ABOVE = _CA["above_k"]
AIR_JUMP = _CA["jump_k"]


def fit_local_air(rows: list[dict]) -> dict:
    """The air at the outdoor unit against the station, from the heat pump's own outdoor reading (hp_out): its
    difference to the station regressed on [1, irr/100, (wind − ref)/10] over every hour of the window (running
    or not). Hours with the alternative sensor fully on (the reading clearly low against the window's median
    difference) are fitted on their own: the reading the heat pump then judges its frequency limit by. Hours
    whose reading moved by AIR_JUMP or more (the sensor switched, a defrost) are left out. Returns
    {"air": {...}|None, "alt": {...}|None} with offset, sun, wind and hours. Walk-forward the COP read at that air
    predicted the daily electricity as well as a fitted sun / wind COP factor and the hour-to-hour better."""
    from .model import WIND_REF
    pts = [r for r in rows if _ok(r.get("hp_out"), r.get("out"), r.get("irr"), r.get("wind"))
           and (r.get("hp_jump") is None or r["hp_jump"] < AIR_JUMP)]
    out: dict = {"air": None, "alt": None}
    if not pts:
        return out
    med = _pct([r["hp_out"] - r["out"] for r in pts], 0.5)
    groups = {"air": [r for r in pts if -AIR_ON_BELOW < r["hp_out"] - r["out"] - med < AIR_ABOVE],
              "alt": [r for r in pts if r["hp_out"] - r["out"] - med <= -AIR_ON_BELOW]}
    for key, rr in groups.items():
        if len(rr) < (AIR_MIN_OFF if key == "air" else AIR_MIN_ON):
            continue
        sol = _solve_normal([[1.0, r["irr"] / 100.0, (r["wind"] - WIND_REF) / 10.0] for r in rr],
                            [r["hp_out"] - r["out"] for r in rr])
        if sol is not None:
            a, b, c = sol[0]
            out[key] = {"offset": a, "sun": b, "wind": c, "hours": len(rr)}
    return out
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
