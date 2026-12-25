"""The Local fit's maths on the measured history: the House model (models/house_model.py), the Water loop model
(emitters, water mass), the start-up profile and the lowest steady frequency, over one window of heating days. The House model's own maths (numpy) is in house_fit.py."""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from ..config import CFG
from .linalg import _ok, _pct, _solve_normal
from .house_model import WATER_MASS_DEFAULT, Params, local_hour, mass_rows, mass_step, room_step, smooth_irr_rows, water_delay_h
from .rounding import rnd

_FIT = CFG["fit"]


@dataclass
class FitResult:
    ok: bool = False
    message: str = ""
    params: dict = field(default_factory=dict)       # fitted values (subset of Params)
    stderr: dict = field(default_factory=dict)
    house_r2: float = math.nan
    house_rmse_24h: float = math.nan                 # K, free-running 24 h simulation
    hours_house: int = 0
    validation: list = field(default_factory=list)   # [[ts, measured, simulated], ...] last 7 days
    observed_q: dict = field(default_factory=dict)   # kW heat percentiles (information)
    min_freq: float = math.nan                       # Hz, lowest steady compressor frequency
    qmin_hours: int = 0
    qmin_points: list = field(default_factory=list)  # [[t_out, flow, q], ...]
    local_air: dict = field(default_factory=dict)    # fit_local_air: the air at the unit (alternative sensor off)
    off_drop: dict = field(default_factory=dict)     # fit_off_drop: the drop after the heat stops, from 5-minute data
    water_loop: dict = field(default_factory=dict)   # fit_water_loop: capacity, emitter U and n, in use or why not
    house_diag: dict = field(default_factory=dict)   # a rejected house fit: what it had to work with
    start_profile: list = field(default_factory=list)  # [{"minute", "heat", "elec"}, ...]
    n_starts: int = 0
    other_heat: dict = field(default_factory=dict)   # per Other heat source: learned kW (or airco scale), on-hours, note


def fit_all(rows: list[dict], defaults: Params, rows5: list[dict] | None = None,
            defrost_hours: set | None = None, defrost_ts: list[float] | None = None,
            heat_days: int | None = None, emitters_ok: bool = False,
            others: list[dict] | None = None) -> FitResult:
    """rows: hourly dicts sorted by ts with keys
    ts, room, out, wind, irr, q (kW heat), pel (kW el), dhw (kW), flow (°C outlet),
    and optionally fmin / fmax (hourly min / max compressor frequency, Hz).
    rows5: 5-minute dicts with ts, q, pel, dhw, fmin, fmax (for the start-up profile).
    others: the Other heat sources (otherheat.parse_sources); each row's "other" holds {id: (on share, heat kW)}."""
    res = FitResult()
    msgs = []
    p = Params(**defaults.as_dict())
    tm = dict(zip((r["ts"] for r in rows), mass_rows(rows)))   # building-mass temperature, warmed up before the window
    rows = last_heating_days(rows, heat_days)          # one window for the house and the heat pump

    # the emitter law and the water's capacity come from the Water loop model (fit_water_loop, run first); the House
    # model takes its room heat from the water node, or the measured heat until the emitter law is usable (emitters_ok)
    ph = p if emitters_ok else Params(**{**p.as_dict(), "emitter_u": 0.0})
    _fit_house(rows, ph, res, msgs, tm, rows5, others)
    if not emitters_ok:                                # the house fit's own parameters back on p, the emitters' kept
        p = Params(**{**ph.as_dict(), "emitter_u": p.emitter_u})
    # no local heat-pump fits since step 7 (COP, heat per Hz, Q_min, the power model): the heat pump's side comes from
    # the heat pump's numbers: the unit map (heatpump/unit_live.py); one House model fit here

    # ---- the air at the outdoor unit (its own reading against the station), from hours with the alternative sensor off
    la = fit_local_air(rows)
    if la["air"] is None:
        msgs.append("air at the unit: too few hours, the values in use are kept")
    else:
        for f in ("offset", "sun", "wind"):
            setattr(p, "air_" + f, la["air"][f])
            res.params["air_" + f] = la["air"][f]
    res.local_air = la

    # ---- capacity is NOT fitted: operating data shows what was asked, not what the
    # heat pump can do. Report observed hourly heat output as information only.
    qs = [r["q"] for r in rows if _ok(r["q"]) and r["q"] >= HEATING_KW
          and not (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW)]
    if qs:
        res.observed_q = {"p05": rnd(_pct(qs, 0.05), "power_kw"), "p50": rnd(_pct(qs, 0.5), "power_kw"),
                          "p95": rnd(_pct(qs, 0.95), "power_kw"), "max": rnd(max(qs), "power_kw")}

    # ---- the lowest steady compressor frequency (observed; the heat there is no longer fitted: no Q_min fit)
    qm = fit_qmin(rows)
    if qm:
        res.min_freq, res.qmin_hours, res.qmin_points = qm["min_freq"], qm["hours"], qm["points"]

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
HOUSE_LOW_HEAT_R2 = _FIT["house_low_heat_r2"]   # with little measured heat (the hint of _house_diag) R² must be at least this
HOUSE_LOSS_RANGE = tuple(_FIT["house_loss_range"])   # kW/K: a heat loss outside is not a house: the fit is not used
VALIDATE_RESET_H = _FIT["validate_reset_h"]  # the validation simulation is reset to the measurement this often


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


def room_heat_series(rows: list[dict], p: Params | None, rows5: list[dict] | None = None, excess: dict | None = None) -> dict:
    """The heat into the room per hourly row (by ts), from the Water loop model's water node in every hour, heating
    or not: the measured house heat goes into the water (model.water_step, its capacity model.water_mass: the fitted
    one or the default), the emitters give emit(water − room) to the room, so after a stop the cooling water keeps
    warming the room and after a start the water warms first, exactly as the plan's simulation and the live node.
    Within an hour with all twelve 5-minute rows (rows5) the node steps per 5 minutes (the hour's mean), else once
    per hour; the state is carried from hour to hour and starts at the measured water (or the steady state) after a
    gap. A heating hour without a flow reading is a gap (None; without HeishaMon nothing runs). Without an accepted
    emitter law (p.emitter_u 0, the bootstrap): the measured heat. (Before 0.28: the emitter law on the measured flow
    while heating, the measured heat otherwise; walk-forward then 0.197 → 0.176 K against the measured heat.)"""
    from .house_model import water_steady, water_step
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
        x0 = x
        f = five.get(int(ts))
        if f and len(f) == 12:
            e = 0.0
            for s in sorted(f, key=lambda z: z["ts"]):
                x, qr = water_step(p, x, max(0.0, s["q"]), 1.0 / 12.0)
                e += qr / 12.0
            out[ts] = e
        else:
            x, out[ts] = water_step(p, x, max(0.0, q), 1.0)
        if excess is not None:
            excess[ts] = 0.5 * (x0 + x)                # the store's mean excess over the room in the hour
    return out


def _house_data(rows: list[dict], hd: set[int], tm: dict, rh: dict, specs: list[dict] | None = None):
    """The rows as house_fit.HouseData: the heat into the room (room_heat_series) with the known Other heat sources, one
    column per learned one. An hour outside the heating days, without an input, heating without a flow reading (a gap)
    or with an Other heat source on whose heat is unknown is not usable."""
    import numpy as np
    from .house_fit import HouseData
    slow = smooth_irr_rows(rows)
    n_x = sum(1 for sp in specs or () if sp["col"] in ("gain", "scale"))
    nan, col = math.nan, {k: [] for k in ("room", "out", "heat", "wind", "sun", "cos", "sin", "mass", "ok", "extra")}
    for r, sl in zip(rows, slow):
        known, cols, skip = _other_row(r, specs)
        q, m = rh.get(r["ts"]), tm.get(r["ts"])
        ok = _ok(r["room"], r["out"], r["q"]) and q is not None and not skip and int(r["ts"]) // 86400 in hd
        a = 2.0 * math.pi * local_hour(r["ts"] + 1800) / 24.0
        irr = r["irr"] if _ok(r.get("irr")) else 0.0
        for k, v in (("room", r["room"] if _ok(r["room"]) else nan), ("out", r["out"] if _ok(r["out"]) else nan),
                     ("heat", q + known if ok else nan), ("wind", r["wind"] if _ok(r.get("wind")) else 0.0),
                     ("sun", 0.5 * (irr + sl)), ("cos", math.cos(a)), ("sin", math.sin(a)),
                     ("mass", nan if m is None else m), ("ok", ok), ("extra", cols if ok else [0.0] * n_x)):
            col[k].append(v)
    arr = {k: np.array(v, dtype=bool if k == "ok" else float) for k, v in col.items()}
    arr["extra"] = arr["extra"].reshape(len(rows), n_x)
    return HouseData(ts=np.array([float(r["ts"]) for r in rows]), **arr)


class _Loop:
    """The water's side of the joint fit (house_fit.fit_house): with trial values of the emitters' U, the store and its
    resistance the heat into the room per hour (room_heat_series) and the error of the water's temperature in the hours of
    steady heating. The water alone shows a radiator loop well and a heavy floor badly, the room the other way round: an
    underfloor house (#118) learned a store of 5 kWh/K and 7 h from both, its room error 24 h ahead 0.31 -> 0.27 K; houses
    with radiators keep the values of the water loop's own fit."""

    def __init__(self, rows: list[dict], hd: set[int], p: Params, rows5: list[dict] | None, usable) -> None:
        self.rows, self.p, self.rows5, self.usable = rows, p, rows5, usable
        self.water = p.water_mass if p.water_mass > 0 else WATER_MASS_DEFAULT
        self.normal = {k: (p.emitter_u if v[0] is None else v[0], v[1]) for k, v in _FIT["loop_normal"].items()}
        lo = _FIT["loop_min_kw"]
        self.at = []                                   # (row, its measured water, over the room, without the resistance)
        still = Params(**{**p.as_dict(), "water_resistance": 0.0, "unit": None})
        for k in range(1, len(rows)):
            r, b = rows[k], rows[k - 1]
            if (r["ts"] - b["ts"] == 3600 and _ok(r.get("q"), b.get("q"), r.get("flow"), r.get("room"), r.get("out")) and r["q"] >= lo
                    and b["q"] >= lo and not (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) and int(r["ts"]) // 86400 in hd
                    and not (_ok(r.get("flow_min"), r.get("inlet")) and r["flow_min"] < r["inlet"] - 1.0)):
                self.at.append((r, _water(still, r) - r["room"]))
        self.enough = len(self.at) >= _FIT["loop_min_hours"]

    def learned(self, v: dict) -> dict:
        return {"emitter_u": v["emitter_u"], "water_mass": self.water + v["store_extra"], "water_resistance": v["water_resistance"]}

    def params(self, v: dict) -> Params:
        return Params(**{**self.p.as_dict(), "unit": None, **self.learned(v)})

    def run(self, v: dict) -> tuple[list[float], list[float]]:
        """(the emitters' heat per row, the water's errors in K) with these values."""
        p, x = self.params(v), {}
        rh = room_heat_series(self.rows, p, self.rows5, x)
        return ([rh[r["ts"]] if u else 0.0 for r, u in zip(self.rows, self.usable)],
                [x[r["ts"]] + p.water_resistance * r["q"] - w for r, w in self.at if r["ts"] in x])


def _fit_house(rows: list[dict], p: Params, res: FitResult, msgs: list[str], tm: dict | None = None,
               rows5: list[dict] | None = None, others: list[dict] | None = None) -> None:
    """House, over the hours of heating days only (heating_days): house_fit.fit_house, eight values from a normal house
    on predictions of a day (heat loss, the wind's share of it, the thermal mass of the room, the exchange with the
    building mass, sun, the internal heat gains and their daily wave). tm: the building mass, the room smoothed over
    MASS_TAU_H (None: made here).
    Other heat sources (others, models/other_heat.py): an electric heater with a power sensor adds its heat to Q; one without
    (a stove, an unmetered heater or airco) is learned as its kW while on, bounded to 0..MAX_KW (a value outside is fixed
    at the bound and the rest fitted again); a metered airco as a scale on its heat at the default COP curve
    (SCALE_RANGE). With fewer than MIN_ON_HOURS on-hours a source cannot be learned: the hours it was on are left out."""
    import numpy as np
    from .house_fit import fit_house
    from .other_heat import GAIN_NORMAL_KW, SCALE_NORMAL
    hd = heating_days(rows)
    p.water_resistance = 0.0                           # until the water loop is fitted along (_Loop)
    rh = room_heat_series(rows, p, rows5)              # the room heat from the water node, every hour (once)
    if tm is None:
        tm = dict(zip((r["ts"] for r in rows), mass_rows(rows)))
    fixed = {}
    if not any(_ok(r.get("wind")) and r["wind"] > 0 for r in rows):
        fixed["wind"] = 0.0
    if not any(_ok(r.get("irr")) and r["irr"] > 0 for r in rows):   # no irradiance: leave the sun out
        fixed["sun"] = 0.0
    specs = _other_specs(rows, hd, others)
    loop = None                                        # with an emitter law: the water loop fitted along (_Loop)
    hours, h, tried = 0, None, []
    for _attempt in range(1 + 2 * len(specs)):
        data = _house_data(rows, hd, tm, rh, specs)
        hours = res.hours_house = int(data.ok.sum())
        if hours < HOUSE_MIN_HOURS:
            break
        if p.emitter_u > 0:
            loop = _Loop(rows, hd, p, rows5, data.ok)
            if loop.enough:
                data.heat = data.heat - np.array([rh[r["ts"]] if u else 0.0 for r, u in zip(rows, data.ok)])   # the known sources
            else:
                loop = None
        h = fit_house(data, fixed, [GAIN_NORMAL_KW if sp["col"] == "gain" else SCALE_NORMAL
                                    for sp in specs if sp["col"] in ("gain", "scale")], loop)
        if h is None or not _other_bounds(specs, h.extra, h.extra_sd):
            break                                      # else a source fixed at its bound: fit the rest again
    diag = _house_diag(rows, hd, hours, tried)
    if h is not None and not HOUSE_LOSS_RANGE[0] <= h.value["heat_loss"] <= HOUSE_LOSS_RANGE[1]:
        tried.append(f"heat loss {h.value['heat_loss']:.3f} kW/K, outside {HOUSE_LOSS_RANGE[0]:g}-{HOUSE_LOSS_RANGE[1]:g}")
        h = None
    if h is not None and diag.get("hint") and h.r2 < HOUSE_LOW_HEAT_R2:   # little measured heat, and it explains little
        tried.append(f"little measured heat, and it does not explain the room temperature (R² {h.r2:.2f})")
        h = None
    if h is None:
        res.other_heat = _other_report(specs, [])
        res.house_diag = diag
        if hours < HOUSE_MIN_HOURS:
            msgs.append(f"house: too little data ({hours} usable hours, need {HOUSE_MIN_HOURS}); {diag['summary']}")
        else:
            msgs.append(f"house: no physical solution ({'; '.join(tried) or 'no uninterrupted hours'}); {diag['summary']}"
                        + (f"; {diag['hint']}" if diag.get("hint") else "")
                        + "; see https://heronimonimo.github.io/HeishaOpt/troubleshooting/")
        return
    if "wind" in fixed:
        msgs.append("house: no wind readings, the wind term is left out")
    v, e = h.value, h.sd
    out = {"heat_loss": v["heat_loss"], "heat_loss_wind": v["heat_loss"] * v["wind"], "thermal_mass": v["thermal_mass"],
           "mass_coupling": v["mass_coupling"], "sun_heat_gain": 0.5 * v["sun"], "sun_heat_gain_slow": 0.5 * v["sun"],
           "internal_heat_gain": v["internal_heat_gain"], "internal_heat_gain_c1": v["wave_cos"],
           "internal_heat_gain_s1": v["wave_sin"], "internal_heat_gain_c2": 0.0, "internal_heat_gain_s2": 0.0}
    if loop is not None:
        out.update(loop.learned(v))
        rh = room_heat_series(rows, loop.params(v), rows5)
        msgs.append(f"water and house fitted together: store {out['water_mass']:.2f} kWh/K, resistance {v['water_resistance']:.2f} K/kW, "
                    f"delay {water_delay_h(loop.params(v)):.1f} h")
        res.stderr.update(emitter_u=e["emitter_u"], water_mass=e["store_extra"], water_resistance=e["water_resistance"])
    for k, x in out.items():
        setattr(p, k, x)
    res.params.update(out)
    res.house_r2 = h.r2
    res.stderr.update(heat_loss=e["heat_loss"], heat_loss_wind=v["heat_loss"] * e["wind"], thermal_mass=e["thermal_mass"],
                      mass_coupling=e["mass_coupling"], internal_heat_gain=e["internal_heat_gain"])
    if "sun" not in fixed:
        res.stderr.update(sun_heat_gain=0.5 * e["sun"], sun_heat_gain_slow=0.5 * e["sun"])
    res.other_heat = _other_report(specs, msgs)
    res.house_rmse_24h, res.validation = _validate(rows, p, hd, tm, rh, _as_known(specs))


def _other_specs(rows: list[dict], hd: set[int], others: list[dict] | None) -> list[dict]:
    """How the house fit takes each Other heat source: col "gain" (its kW learned), "scale" (a metered airco's scale
    learned), "known" (a metered electric heater: its heat added to Q), "skip" (too few on-hours to learn: the hours
    it was on left out). Counted over the heating days' rows."""
    from .other_heat import MIN_ON_HOURS, ON_FRAC
    out = []
    for o in others or ():
        on_h = sum(1 for r in rows if int(r["ts"]) // 86400 in hd
                   and ((r.get("other") or {}).get(o["id"]) or (None, None))[0] is not None
                   and (r["other"][o["id"]][0] or 0.0) >= ON_FRAC)
        if o.get("mode") == "measured":
            col = "known" if o.get("kind") == "electric" or on_h < MIN_ON_HOURS else "scale"
        else:
            col = "gain" if on_h >= MIN_ON_HOURS else "skip"
        out.append({"id": o["id"], "name": o.get("name", o["id"]), "kind": o.get("kind"), "mode": o.get("mode"),
                    "col": col, "on_hours": on_h, "kw": None, "kw_sd": None, "scale": None, "scale_sd": None,
                    "note": None, "warm": o.get("warm")})
    return out


def _other_row(r: dict, specs: list[dict] | None) -> tuple[float, list[float], bool]:
    """One row's Other heat sources: (known heat kW into the room, the learned sources' columns, leave the row out)."""
    known, cols = 0.0, []
    if r.get("other_unknown"):                         # not known whether a source was on (history/other_heat_live.py)
        return 0.0, [], True
    for sp in specs or ():
        frac, q = (r.get("other") or {}).get(sp["id"]) or (None, None)
        on = (frac or 0.0) > 0.0
        col = sp["col"]
        if col == "gain":
            cols.append(frac or 0.0)
        elif col == "scale":
            if q is None and on:
                return 0.0, [], True
            cols.append(q or 0.0)
        elif col == "known":
            if q is None and on:
                return 0.0, [], True
            known += (q or 0.0) * (sp["scale"] if sp["scale"] is not None else 1.0)
        elif col == "known_gain":
            known += (sp["kw"] or 0.0) * (frac or 0.0)
        elif col == "skip" and on:
            return 0.0, [], True
    return known, cols, False


def _other_bounds(specs: list[dict], values: list[float], sds: list[float]) -> bool:
    """The learned sources' values (kW, or the scale on the COP curve) into their specs; one outside its bounds is fixed
    at the bound (as known heat) and True asks for the fit again."""
    from .other_heat import MAX_KW, SCALE_RANGE
    j, changed = 0, False
    for sp in specs:
        if sp["col"] not in ("gain", "scale"):
            continue
        v, e = (values[j], sds[j]) if j < len(values) else (0.0, 0.0)
        j += 1
        if sp["col"] == "gain":
            kw, sd = v, e
            if kw < 0 or kw > MAX_KW:
                sp.update(col="known_gain", kw=0.0 if kw < 0 else MAX_KW, kw_sd=None,
                          note=f"fitted {kw:.2f} kW, outside 0-{MAX_KW:g}: fixed at {0.0 if kw < 0 else MAX_KW:g} kW")
                changed = True
            else:
                sp.update(kw=kw, kw_sd=sd)
        else:
            sc, sd = v, e
            if not SCALE_RANGE[0] <= sc <= SCALE_RANGE[1]:
                b = min(SCALE_RANGE[1], max(SCALE_RANGE[0], sc))
                sp.update(col="known", scale=b, scale_sd=None, note=f"fitted scale {sc:.2f}, outside "
                          f"{SCALE_RANGE[0]:g}-{SCALE_RANGE[1]:g}: fixed at {b:g}")
                changed = True
            else:
                sp.update(scale=sc, scale_sd=sd)
    return changed


def _as_known(specs: list[dict]) -> list[dict]:
    """The specs with the learned values as known heat (for the simulation)."""
    out = []
    for sp in specs:
        if sp["col"] == "gain":
            out.append({**sp, "col": "known_gain"})
        elif sp["col"] == "scale":
            out.append({**sp, "col": "known"})
        else:
            out.append(sp)
    return out


def _other_report(specs: list[dict], msgs: list[str]) -> dict:
    """Per source what the fit did with it, and a line in the fit message."""
    from .other_heat import MIN_ON_HOURS
    out = {}
    for sp in specs:
        learned = sp["col"] in ("gain", "known_gain")
        rep = {"name": sp["name"], "kind": sp["kind"], "mode": sp["mode"], "on_hours": sp["on_hours"],
               "kw": None if sp["kw"] is None else rnd(sp["kw"], "power_kw"),
               "kw_sd": None if sp["kw_sd"] is None else rnd(sp["kw_sd"], "power_kw"),
               "scale": None if sp["scale"] is None else rnd(sp["scale"], "ratio"),
               "scale_sd": None if sp["scale_sd"] is None else rnd(sp["scale_sd"], "ratio"),
               "identified": sp["col"] != "skip", "warm": sp.get("warm"),
               "note": sp["note"]}
        if sp["col"] == "skip":
            rep["note"] = (f"{sp['on_hours']} on-hours, need {MIN_ON_HOURS} to learn its heat: the hours it was on "
                           "are left out of the fit")
            msgs.append(f"{sp['name']}: not identifiable ({sp['on_hours']} on-hours, need {MIN_ON_HOURS}), its hours left out")
        elif learned and sp["kw"] is not None:
            msgs.append(f"{sp['name']}: {sp['kw']:.2f}" + (f" ± {sp['kw_sd']:.2f}" if sp["kw_sd"] is not None else "")
                        + (f" kW while on, learned from {sp['on_hours']} on-hours" if not sp.get("warm") else
                           f" kW when hot ({sp['warm']['hot_k']:.0f} K above its usual level), learned from {sp['on_hours']} hot hours"
                           + (f", cooling time constant {sp['warm']['tau_h']:.1f} h" if sp["warm"].get("tau_h") else "")))
        elif sp["col"] == "known" and sp["kind"] == "airco":
            if sp["scale"] is None:
                rep["note"] = (f"{sp['on_hours']} on-hours, need {MIN_ON_HOURS} to refine its COP: the default COP curve "
                               "is used")
            msgs.append(f"{sp['name']}: measured, COP × {sp['scale'] if sp['scale'] is not None else 1.0:.2f}")
        elif sp["col"] == "scale":
            msgs.append(f"{sp['name']}: measured, COP × {sp['scale']:.2f}"
                        + (f" ± {sp['scale_sd']:.2f}" if sp["scale_sd"] is not None else ""))
        out[sp["id"]] = rep
    return out


def _house_diag(rows: list[dict], hd: set[int], hours: int, tried: list[str]) -> dict:
    """What the house fit had to work with after filtering (for a rejected fit): hours, hours with heat, the
    ranges of room, outdoor and heat, and a hint when another heat source is likely (few heated hours while the
    room holds: a boiler on its own thermostat, a stove)."""
    use = [r for r in rows if int(r["ts"]) // 86400 in hd and _ok(r.get("room"), r.get("out"), r.get("q"))]
    def rng(k):
        v = [r[k] for r in use]
        return [rnd(min(v), "envelope"), rnd(max(v), "envelope")] if v else None
    heated = sum(1 for r in use if r["q"] >= HEATING_KW)
    out = {"hours": hours, "heating_days": len(hd), "hours_with_heat": heated, "room": rng("room"),
           "outdoor": rng("out"), "heat": rng("q"), "rejected": tried}
    mean_q = sum(r["q"] for r in use) / len(use) if use else 0.0
    mean_dt = sum(r["room"] - r["out"] for r in use) / len(use) if use else 0.0
    out["summary"] = (f"{hours} hours on {len(hd)} heating days, {heated} of them with heat; room "
                      f"{out['room'][0]}–{out['room'][1]} °C, outdoor {out['outdoor'][0]}–{out['outdoor'][1]} °C, "
                      f"heat {out['heat'][0]}–{out['heat'][1]} kW" if use else f"{hours} hours")
    if use and (heated < _FIT["diag_min_heated_share"] * len(use) or mean_q < _FIT["diag_min_heat_kw_per_k"] * max(1.0, mean_dt)):
        out["hint"] = ("few hours with measured heat while the house stays warm: is another heat source heating it "
                       "(a boiler on its own thermostat, a stove)? Link a stove, fireplace or room heater as an *Other "
                       "heat source* (its heat is then learned), or a boiler's activity as the source *Second heat source active* "
                       "so those hours are left out")
    return out


def _water(p: Params, r: dict) -> float:
    """The heating water's mean temperature in a row (model.water_reading: outlet and inlet with Params.loop_dt)."""
    from .house_model import water_reading
    return water_reading(p, r["flow"], r.get("inlet") if _ok(r.get("inlet")) else None, r.get("q"))


EMITTER_U_REL_SD = CFG["emitters"]["u_rel_sd"]   # an emitter fit with U less certain than this (relative standard error) is not used
EMITTER_DESIGN_OUT = CFG["emitters"]["design_outdoor_c"]   # °C: the design outdoor temperature (Q_design = the house's heat loss there)
EMITTER_DESIGN_ROOM = CFG["emitters"]["design_room_c"]
EMITTER_DESIGN_DT = tuple(CFG["emitters"]["design_dt_k"])   # K: the mean water − room at the design heat, a logical range
EMITTER_EN442 = tuple(CFG["emitters"]["en442_kw"])   # kW at 50 K (EN 442 rating) without a house model yet


def house_known(p: Params) -> bool:
    """A house model in use (its heat loss differs from the default): the emitter range then from its design heat."""
    return p.heat_loss > 0 and abs(p.heat_loss - CFG["model_defaults"]["heat_loss"]) > 1e-9


def emitter_range(p: Params, n: float, house_known: bool) -> tuple[float, float, str]:
    """The logical range of U (kW/K^n) for this house: the design heat Q_design (heat loss at −10 °C) delivered at
    a mean water 2–40 K above the room; without a house model yet the emitters' rating 2–60 kW at 50 K (EN 442)."""
    if house_known and p.heat_loss > 0:
        q = p.heat_loss * (EMITTER_DESIGN_ROOM - EMITTER_DESIGN_OUT)
        lo, hi = EMITTER_DESIGN_DT
        return q / hi ** n, q / lo ** n, f"Q_design {q:.1f} kW at {lo:g}-{hi:g} K"
    lo, hi = EMITTER_EN442
    return lo / 50.0 ** n, hi / 50.0 ** n, f"{lo:g}-{hi:g} kW at 50 K (EN 442; no house model yet)"

def _validate(rows: list[dict], p: Params, days: set[int] | None = None, tm: dict | None = None,
              rh: dict | None = None, specs: list[dict] | None = None):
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
        series.append([r["ts"], rnd(r["room"], "temperature"), rnd(t_sim, "temperature")])
        w = r["wind"] if _ok(r.get("wind")) else 0.0
        irr = r["irr"] if _ok(r.get("irr")) else 0.0
        qr = rh.get(r["ts"])
        known, _c, skip = _other_row(r, specs)
        if qr is None or skip:                         # heating without a flow reading: a gap, restart after it
            t_sim = None
            continue
        qr += known                                    # the Other heat sources' heat, known or learned
        t_new = room_step(p, t_sim, qr, r["out"], w, irr, 1.0, slow[k], t_m, local_hour(r["ts"] + 1800))
        t_m = None if t_m is None else mass_step(t_m, t_new, 1.0)
        t_sim = t_new
    rmse = math.sqrt(sum(e * e for e in err) / len(err)) if err else math.nan
    return rmse, series[-168:]


HOUSE_EMITTER_HEAT = CFG["house"]["fit_emitter_heat"]   # the house fit takes the radiators' output while heating
BOILER_ON_KW = CFG["hybrid"]["boiler_on_kw"]
BOILER_ACTIVE_MIN = CFG["hybrid"]["active_min"]   # the source Second heat source active: above this the boiler counts as on


def boiler_on(r: dict) -> bool:
    """The boiler heated in this period: planned (row "boiler", sensor.wpo_second_heat_source_heat) or really active (row
    "bact", the source Second heat source active: its maximum in the period above BOILER_ACTIVE_MIN)."""
    return ((_ok(r.get("boiler")) and r["boiler"] > BOILER_ON_KW)
            or (_ok(r.get("bact")) and r["bact"] > BOILER_ACTIVE_MIN))


def drop_boiler_hours(rows: list[dict]) -> int:
    """Hours with the boiler on (boiler_on: planned, or active by the source Second heat source active) get no heat, so every
    fit leaves them out: the boiler's heat is not measured, and in shadow mode a boiler on its own thermostat heats
    the house without any of it showing (issue #2: the house fit found no physical solution). Returns their number."""
    n = 0
    for r in rows:
        if boiler_on(r):
            r["q"], n = None, n + 1
    return n


_HO = CFG["house"]


OFF_DROP_MIN_OFF_MIN = _FIT["off_drop_min_off_min"]   # min: off periods at least this long ...
OFF_DROP_MIN_ON_MIN = _FIT["off_drop_min_on_min"]     # ... after on periods at least this long


def fit_off_drop(rows5: list[dict], p: Params, min_off_min: float = OFF_DROP_MIN_OFF_MIN,
                 min_on_min: float = OFF_DROP_MIN_ON_MIN) -> dict:
    """The extra drop of the room reading after the heat stops (Params.off_drop), from 5-minute rows (room, out,
    wind, irr, q, boiler). Every off block (heat < HEATING_KW for at least min_off_min, after at least min_on_min of
    heating) is followed for off_drop_horizon_h, past the restart: the room is simulated with the house model and
    the measured inputs, and the remaining error fitted as A × the drop state for A = 1 (model.drop_step: down
    while off, recovering while on), least squares in closed form. A short gap (a defrost of a few minutes) is not
    a block. Returns {"blocks", "off_drop" (None with fewer than off_drop_min_blocks), "rmse_before", "rmse_after"}."""
    from .house_model import drop_step, mass_step, smooth_irr, water_step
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
           "days": rnd((rr[-1]["ts"] - rr[0]["ts"]) / 86400, "duration") if rr else 0}
    if not pts or not any(g for _, g in pts):
        return out
    a = max(0.0, min(1.0, sum(e * g for e, g in pts) / sum(g * g for _, g in pts)))
    out["rmse_before"] = rnd(math.sqrt(sum(e * e for e, _ in pts) / len(pts)), "temperature")
    out["rmse_after"] = rnd(math.sqrt(sum((e - a * g) ** 2 for e, g in pts) / len(pts)), "temperature")
    if blocks >= _HO["off_drop_min_blocks"]:
        out["off_drop"] = rnd(a, "temperature") if a >= _HO["off_drop_min_k"] else 0.0   # too small to plan with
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
    leave-one-day-out spread)}. The rows are
    prepared once (_water_rows) and the simulation runs on them (_water_run); the same arithmetic in the same order
    as row by row (_water_loop_error_py), some 8× faster: the fit runs it about 350 times."""
    return _water_result(_water_rows(rows5, p), p, c)


def _water_rows(rows5: list[dict], p: Params) -> list[tuple]:
    """water_loop_error's rows prepared once (they do not change with U, n or the capacity): the simulated stretches,
    each (x at its start, [heat], [(room, measured water, day) where compared, else None]). A stretch restarts after
    a gap, a defrost or hot water, from the measured water of a row with the heat pump heating."""
    rr = sorted(rows5, key=lambda r: r["ts"])
    on = lambda r: _ok(r.get("q")) and r["q"] >= HEATING_KW
    skip = lambda r: ((_ok(r.get("flow_min"), r.get("inlet")) and r["flow_min"] < r["inlet"] - 1.0)
                      or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) or not _ok(r.get("room"), r.get("q")))
    segs, cur = [], None
    for k in range(1, len(rr)):
        r, prev = rr[k], rr[k - 1]
        if skip(r) or r["ts"] - prev["ts"] > _FIT["water_loop_max_gap_s"]:
            cur = None
            continue
        if cur is None:
            if not (on(prev) and _ok(prev.get("flow"), prev.get("room"))) or skip(prev):
                continue
            cur = (_water(p, prev) - prev["room"], [], [])
            segs.append(cur)
        cur[1].append(max(0.0, r["q"]))
        cur[2].append((r["room"], _water(p, r), int(r["ts"]) // 86400, r["q"]) if on(r) and _ok(r.get("flow")) else None)
    return segs


def _water_run(segs: list[tuple], u: float, n: float, c: float) -> tuple[float, int, dict]:
    """The water simulated over the prepared stretches (_water_rows) with emitter law u, n and capacity c (kWh/K):
    model.water_step written out (WATER_SUBSTEPS pieces of 5 minutes, the same arithmetic). → (squared error sum,
    points, {day: [squared error sum, points]})."""
    from .house_model import WATER_SUBSTEPS
    C = c if c > 0 else WATER_MASS_DEFAULT
    m = max(1, WATER_SUBSTEPS)
    h = (1 / 12) / m
    exp, n1, nu = math.exp, n - 1.0, n * u
    se, cnt, days = 0.0, 0, {}
    for x, qs, cmp in segs:
        for q, z in zip(qs, cmp):
            x0 = x
            for _ in range(m):
                e0 = u * x ** n if x > 0 else 0.0
                g = nu * (x if x > 0.3 else 0.3) ** n1
                xs = x + (q - e0) / g
                x2 = xs + (x - xs) * exp(-g * h / C)
                x = 0.0 if x2 < 0 else x2
            if z is not None:
                e2 = (z[0] + 0.5 * (x0 + x) - z[1]) ** 2
                se += e2
                cnt += 1
                d = days.get(z[2])
                if d is None:
                    days[z[2]] = [e2, 1]
                else:
                    d[0] += e2
                    d[1] += 1
    return se, cnt, days


def _water_result(segs: list[tuple], p: Params, c: float) -> dict:
    """water_loop_error's result from the prepared rows at p's emitter law and capacity c."""
    from .house_model import water_steady
    se, n, days = _water_run(segs, p.emitter_u, p.emitter_n, c)
    if not n:
        return {"rmse": None, "rmse_steady": None, "hours": 0.0, "enough": False, "days": {}}
    ss = 0.0
    for _x, _qs, cmp in segs:
        for z in cmp:
            if z is not None:
                ss += (z[0] + water_steady(p, z[3]) - z[1]) ** 2
    return {"rmse": math.sqrt(se / n), "rmse_steady": rnd(math.sqrt(ss / n), "temperature"), "hours": rnd(n / 12, "duration"),
            "enough": n / 12 >= _HO["water_min_hours"], "days": days}


def _water_loop_error_py(rows5: list[dict], p: Params, c: float) -> dict:
    """The reference water_loop_error (row by row, as before 18 Dec): tests check the compiled one against it."""
    from .house_model import water_steady, water_step
    rr = sorted(rows5, key=lambda r: r["ts"])
    on = lambda r: _ok(r.get("q")) and r["q"] >= HEATING_KW
    skip = lambda r: ((_ok(r.get("flow_min"), r.get("inlet")) and r["flow_min"] < r["inlet"] - 1.0)
                      or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) or not _ok(r.get("room"), r.get("q")))

    def run(c: float, u: float | None = None):
        pc = Params(**{**p.as_dict(), "water_mass": c, **({"emitter_u": u} if u is not None else {})})
        x, se, ss, n, days = None, 0.0, 0.0, 0, {}
        for k in range(1, len(rr)):
            r, prev = rr[k], rr[k - 1]
            if skip(r) or r["ts"] - prev["ts"] > _FIT["water_loop_max_gap_s"]:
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
    return {"rmse": math.sqrt(se / n), "rmse_steady": rnd(math.sqrt(ss / n), "temperature"), "hours": rnd(n / 12, "duration"),
            "enough": n / 12 >= _HO["water_min_hours"], "days": days}

EMITTER_N_GRID = tuple(CFG["emitters"]["n_grid"])   # the emitter exponents tried (settings.yaml: why)
EMITTER_N_MAX_SD = CFG["emitters"]["n_max_sd"]   # the fitted n is used only when this certain (leave-one-day-out spread), else the start
EMITTER_N_START = CFG["emitters"]["n_start"]   # n until the Water loop model fits it to ±0.1 (the type is fitted, not asked)


def _best_n(scores: dict) -> float:
    """The n of the least error over the grid, refined by a parabola through the best point and its neighbours
    (at the grid's edge: the edge)."""
    ns = sorted(scores)
    k = min(range(len(ns)), key=lambda i: scores[ns[i]])
    if k == 0 or k == len(ns) - 1:
        return ns[k]
    (x0, x1, _), (y0, y1, y2) = ns[k - 1:k + 2], [scores[x] for x in ns[k - 1:k + 2]]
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
    p = Params(**{**p.as_dict(), "unit": p.unit, "water_resistance": 0.0})   # the water as its own store: the joint fit's start (_Loop)
    ws = _FIT["water_loop_search"]
    q12 = p.emitter_u * 12.0 ** p.emitter_n if p.emitter_u > 0 else ws["start_u"] * 12.0 ** ws["start_n"]   # the search's centre

    segs = _water_rows(rows5, p)                       # the rows prepared once for the some 350 simulations

    def search(n: float):
        def err(lq, c):
            se, k, _d = _water_run(segs, q12 * math.exp(lq) / 12.0 ** n, n, c)
            return math.sqrt(se / k) if k else 1e9
        lq, c = 0.0, (p.water_mass if p.water_mass and p.water_mass > 0 else WATER_MASS_DEFAULT)
        # coordinate search: U, then the capacity; then once more in a narrow range around both (a daily fit over
        # 30 days of 5-minute rows: about 50 simulations per n)
        lq, _e = _golden(lambda x: err(x, c), math.log(ws["u_factor_range"][0]), math.log(ws["u_factor_range"][1]))
        c, _e = _golden(lambda x: err(lq, x), ws["mass_range"][0], ws["mass_range"][1])
        lq, _e = _golden(lambda x: err(x, c), lq - ws["u_refine"], lq + ws["u_refine"], ws["refine_iter"])
        c, _e = _golden(lambda x: err(lq, x), max(ws["mass_range"][0], c - ws["mass_refine"]), c + ws["mass_refine"], ws["refine_iter"])
        u = q12 * math.exp(lq) / 12.0 ** n
        return u, c, lq, err, _water_result(segs, Params(**{**p.as_dict(), "emitter_u": u, "emitter_n": n}), c)

    none = {"water_mass": None, "emitter_u": None, "emitter_n": None, "emitter_u_ok": False, "emitter_n_ok": False,
            "hours": 0.0, "why": "no heating in the 5-minute history"}
    fits, scores = {}, {}
    for n in (EMITTER_N_GRID if fit_n else ()):
        u, c, lq, err, r = search(n)
        if r["rmse"] is not None:
            fits[n], scores[n] = (u, c, lq, err, r), rnd(r["rmse"], "temperature")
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
    return {"water_mass": rnd(c, "parameter") if r["enough"] else None, "emitter_u": rnd(u, "parameter") if why is None else None,
            "emitter_n": n, "emitter_u_fitted": rnd(u, "parameter"), "emitter_u_rel_sd": None if rel is None else rnd(rel, "parameter"),
            "emitter_u_ok": why is None, "range": [rnd(lo, "parameter"), rnd(hi, "parameter")], "range_from": what, "why": why,
            "emitter_n_fitted": n_fit, "emitter_n_sd": None if sd is None else rnd(sd, "parameter"), "emitter_n_at_edge": at_edge, "emitter_n_ok": n_ok,
            "n_from": n_from, "n_scores": scores, "rmse": rnd(r["rmse"], "temperature"), "rmse_steady": r["rmse_steady"],
            "hours": r["hours"]}

MASS_WARM_5MIN = _FIT["mass_warm_steps"]               # 5-minute steps: the mass temperature settles first (12 h)
NET_RATIO_MIN_HOURS = _FIT["net_ratio_min_hours"]
NET_RATIO_RANGE = tuple(_FIT["net_ratio_range"])


def heat_scale(rows: list[dict], house_q: dict[int, float]) -> tuple[float, int]:
    """House heat power / HeishaMon heat over the hours with both (heating, no hot water): (ratio, hours). The house heat power
    (flow × ΔT with the learned sensor offset) is what the integration sees live; HeishaMon's own heat read
    3-6 % lower here. With too few hours: (1.0, hours)."""
    a = b = 0.0
    n = 0
    for r in rows:
        q, nq = r.get("q"), house_q.get(r["ts"])
        if not _ok(q, nq) or q < HEATING_KW or nq < HEATING_KW or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW):
            continue
        a, b, n = a + nq, b + q, n + 1
    if n < NET_RATIO_MIN_HOURS or b <= 0:
        return 1.0, n
    return min(NET_RATIO_RANGE[1], max(NET_RATIO_RANGE[0], a / b)), n


def scale_heat(rows: list[dict], house_q: dict[int, float], ratio: float) -> int:
    """In place: the house heat power where recorded, else HeishaMon's heat × ratio (a heat meter's
    hours as measured). Returns the hours with house heat power."""
    n = 0
    for r in rows:
        nq = house_q.get(r["ts"])
        if _ok(nq):
            r["q"], n = nq, n + 1
        elif _ok(r.get("q")) and not r.get("meter"):
            r["q"] = r["q"] * ratio
    return n


_CA = _FIT["local_air"]
AIR_MIN_OFF = _CA["min_hours_off"]
AIR_ON_BELOW = _CA["on_below_k"]
AIR_ABOVE = _CA["above_k"]
AIR_JUMP = _CA["jump_k"]


def fit_local_air(rows: list[dict]) -> dict:
    """The air at the outdoor unit against the station, from the heat pump's own outdoor reading (hp_out): its
    difference to the station regressed on [1, irr/100, (wind − ref)/10] over the hours with the alternative sensor
    OFF (hours with the reading clearly low against the window's median difference are the sensor on and left out;
    its reading is the settings' offset + slope since step 7). Hours whose reading moved by AIR_JUMP or more (the
    sensor switched, a defrost) are left out too. Returns {"air": {offset, sun, wind, hours} | None}."""
    from .house_model import WIND_REF
    pts = [r for r in rows if _ok(r.get("hp_out"), r.get("out"), r.get("irr"), r.get("wind"))
           and (r.get("hp_jump") is None or r["hp_jump"] < AIR_JUMP) and r.get("alt_on") is not True]
    out: dict = {"air": None}
    if not pts:
        return out
    med = _pct([r["hp_out"] - r["out"] for r in pts], 0.5)
    rr = [r for r in pts if -AIR_ON_BELOW < r["hp_out"] - r["out"] - med < AIR_ABOVE]
    if len(rr) >= AIR_MIN_OFF:
        sol = _solve_normal([[1.0, r["irr"] / 100.0, (r["wind"] - WIND_REF) / 10.0] for r in rr],
                            [r["hp_out"] - r["out"] for r in rr])
        if sol is not None:
            a, b, c = sol[0]
            out["air"] = {"offset": a, "sun": b, "wind": c, "hours": len(rr)}
    return out


_QM = _FIT["qmin"]
QMIN_TOL_HZ = _QM["tol_hz"]                # Hz: the hour never went above the lowest frequency + this
QMIN_LOW_PCT = _QM["low_pct"]              # the lowest frequency: this percentile of the hourly minimum
QMIN_MIN_HOURS = _QM["min_hours"]          # steady hours needed
QMIN_LINE_HOURS = _QM["line_min_hours"]    # a line in the outdoor temperature from this many hours ...
QMIN_LINE_SPREAD = _QM["line_min_spread_k"]  # ... spanning at least this many K (else a constant)


def fit_qmin(rows: list[dict], tol_hz: float = QMIN_TOL_HZ) -> dict | None:
    """Heat output at the lowest compressor frequency, from hours where the compressor ran the
    whole hour (hourly min > 0) and never went above the lowest frequency + tol_hz."""
    run = [r for r in rows if _ok(r.get("fmin"), r.get("fmax"), r["q"], r["out"], r["flow"])
           and r["fmin"] > 0 and not (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) and not r.get("heater")]
    if not run:
        return None
    f_lo = _pct([r["fmin"] for r in run], QMIN_LOW_PCT)
    sel = [r for r in run if r["fmax"] <= f_lo + tol_hz]
    out = {"min_freq": rnd(f_lo, "frequency_hz"), "hours": len(sel),
           "points": [[rnd(r["out"], "temperature"), rnd(r["flow"], "temperature"), rnd(r["q"], "power_kw")] for r in sel][-300:]}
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
    return [{"minute": 5 * k, "heat": rnd(_pct(heat[k], 0.5), "power_kw"), "elec": rnd(_pct(elec[k], 0.5), "power_kw")}
            for k in range(bins)], n
