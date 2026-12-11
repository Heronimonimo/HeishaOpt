"""The Simple model (ADR-0008): a steady R32 cycle fitted on the Model's table points only, for the Series in
hardware/simple_model.yaml (now the J monobloc). It replaces the fitted Cycle model (cycle_model.py) for those Series
behind the same two calls the unit map and the unit factors make:

  heating(p, hz, t_ret, lpm, t_air, rh)      -> Point (heat to the water and electricity at a frequency)
  hz_for_heat(p, q, t_ret, lpm, t_air, rh)   -> the frequency for a heat (None: not reachable below hi)

The model (the study simple_v9d of tools/modelbuild, round SVA14 job ramp3; the integration reproduces it within 0.1 %):
  - the condensing temperature: Tc = T_out + 3 K + b·(Q/5 kW)·(1 − split); the liquid leaves the condenser at
    min(Tc − 1, T_return + asc) (subcooling down to the return water);
  - the coil: the surface temperature Ts from the moist-air balance g_eff·(h_air − h_sat(Ts)) = Q_evap (latent heat,
    ice below 0 °C), g_eff = g·(fan rpm / 520)^fan_exp; Te = Ts − 2 K − b·(Q/5 kW)·split;
  - the compressor (Panasonic 9KD240, 24 cm³): mass flow = V·hzs·Hz·ρ_suction·η_vol, η_vol = 1 − cv·(r^(1/1.15) − 1),
    η_is = e0 − e1·(ln r − ln 3)² − ks·(Hz/50)², 5 K superheat, 95 % of the compressor work into the gas;
  - electricity = compressor + fan (fan0·(rpm/520)³, the rated-points fan curve × the Model's fan scale) + 10 W;
  - the defrosts on average, as fitted: the compressor input / (1 − min(0.5, d·frost)), frost = the g of ice per kg of
    air the coil collects at its surface temperature Ts, weighted min(1, −Ts / fw) (fw: the frost onset width, K; just
    below 0 °C the deposit is soft and partly runs off) (the tables' integrated capacities include the defrosts). This
    is the plan's defrost cost for these Models; defrost_plan (the Cycle model's per-defrost estimate) is not added.
The pump is not included (measured_history.pump_kw is added by the callers, as for the Cycle model).

rh: % (as cycle_model); None: 85 %. Pure Python, no Home Assistant imports (the model build imports it too)."""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import cycle_model as RF

V_M3 = 2.4e-5                 # m³ per revolution: Panasonic 9KD240 (24.0 cm³), the J Series file
SC_K, SH_K, CPV = 3.0, 5.0, 1.1
XREF_KW = 5.0                 # the load approach b is per 5 kW
RH_DEFAULT = 85.0
FAN_PTS = ((33.0, 520.0), (47.0, 560.0), (60.0, 670.0))   # (≈ rated Hz, rated rpm) of the 5J / 7J / 9J (manual)
CONTROLS_KW = 0.010
P_ATM, CP_AIR, CP_VAP, H_VAP, H_FUS = 101325.0, 1006.0, 1860.0, 2.501e6, 3.335e5
SURFACE_SPAN_K, BISECT_STEPS, NEWTON_TOL_K, NEWTON_MAX, STEP_BRACKET_K = 40.0, 22, 1.0e-4, 40, 0.05
OUTER_IT = 4                  # heating(): heat ↔ outlet temperature (the approach depends on the heat)
INNER_IT = 4                  # the coil ↔ cycle iteration at a fixed heat (as fitted)

# the fitted parameters (hardware/simple_model.yaml "parameters") and their defaults (0: the term is off)
PARAMS = ("cv", "e0", "e1", "g", "hzs", "ks", "b", "split", "asc", "fan_exp", "fan0", "d", "pfac")
OPTIONAL = {"kv": 0.0, "kv1": 0.0, "kl": 0.0, "ks1": 0.0, "pf": 0.0, "wl": 0.0, "kq": 0.0, "sh": SH_K, "fw": 0.0}


# ------------------------------------------------------------------------------------------------ moist air
def psat_w(t: float) -> float:
    return 611.2 * math.exp(22.46 * t / (272.62 + t)) if t < 0 else 611.2 * math.exp(17.62 * t / (243.12 + t))


def _dpsat(t: float, p: float) -> float:
    return p * (22.46 * 272.62 / (272.62 + t) ** 2 if t < 0 else 17.62 * 243.12 / (243.12 + t) ** 2)


def w_of(p: float) -> float:
    return 0.622 * p / (P_ATM - p)


def h_air(t: float, w: float) -> float:
    return CP_AIR * t + w * (H_VAP + CP_VAP * t)


def h_sat(ts: float) -> float:
    """Saturated air at the coil surface (J/kg); below 0 °C the vapour leaves as ice."""
    w = w_of(psat_w(ts))
    return h_air(ts, w) - (H_FUS * w if ts < 0 else 0.0)


def _h_sat_d(ts: float) -> tuple[float, float]:
    p = psat_w(ts)
    w = w_of(p)
    dw = 0.622 * P_ATM / (P_ATM - p) ** 2 * _dpsat(ts, p)
    lat = H_VAP + CP_VAP * ts - (H_FUS if ts < 0 else 0.0)
    return CP_AIR * ts + w * lat, CP_AIR + CP_VAP * w + lat * dw


def _duty(ha: float, ts: float, ta: float, g: float) -> float:
    return g * max(0.0, ha - min(ha, h_sat(ts))) / 1000.0 if ts < ta else 0.0


def surface_temp_bisect(ta: float, rh: float, qe: float, g: float) -> float:
    """The reference solve (rh as a fraction)."""
    ha = h_air(ta, w_of(rh * psat_w(ta)))
    lo, hi = ta - SURFACE_SPAN_K, ta
    for _ in range(BISECT_STEPS):
        mid = (lo + hi) / 2
        if _duty(ha, mid, ta, g) > qe:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def surface_temp(ta: float, rh: float, qe: float, g: float) -> float:
    """°C: the coil surface at which g kg/s of air at (ta, rh fraction) gives qe kW. A safeguarded Newton on
    [ta − 40, ta] (bisection when a step leaves the bracket or in the ice step at 0 °C): the reference's result."""
    ha = h_air(ta, w_of(rh * psat_w(ta)))
    lo, hi = ta - SURFACE_SPAN_K, ta
    if qe <= 0.0:
        return hi
    if _duty(ha, lo, ta, g) <= qe:
        return lo
    k = g / 1000.0
    hs, dh = _h_sat_d(ta)
    x = ta - qe / (k * max(dh, 1.0))
    if not lo < x < hi:
        x = (lo + hi) / 2
    for _ in range(NEWTON_MAX):
        hs, dh = _h_sat_d(x)
        f = k * max(0.0, ha - min(ha, hs)) - qe if x < ta else -qe
        if f > 0:
            lo = x
        else:
            hi = x
        if hi - lo < NEWTON_TOL_K:
            break
        if lo < 0.0 <= hi and hi - lo < STEP_BRACKET_K:
            return surface_temp_bisect(ta, rh, qe, g)
        nx = x + f / (k * dh) if dh > 0 and ha > hs else None
        if nx is not None and abs(nx - x) < NEWTON_TOL_K and lo <= nx <= hi:
            x = nx
            break
        x = nx if nx is not None and lo < nx < hi else (lo + hi) / 2
    return min(hi, max(lo, x))


# ------------------------------------------------------------------------------------------------ the cycle
def rpm(p: dict, hz: float) -> float:
    """The fan speed: the rated-points curve over Hz × the Model's fan scale (fan_scale)."""
    (f0, r0), (f1, r1), (f2, r2) = FAN_PTS
    r = max(300.0, r0 + (r1 - r0) / (f1 - f0) * (hz - f0)) if hz <= f1 else min(900.0, r1 + (r2 - r1) / (f2 - f1) * (hz - f1))
    return min(1100.0, max(250.0, r * p.get("fan_scale", 1.0)))


def _state(p: dict, te: float, tc: float, hz: float) -> tuple[float, float, float]:
    pc = RF.psat(tc)
    r = pc / RF.psat(te)
    s2 = (hz / 50.0) ** 2
    etav = max(0.15, 1 - p["cv"] * (r ** (1 / 1.15) - 1) - p.get("kv", 0.0) * s2 - p.get("kv1", 0.0) * hz / 50.0
               - p.get("kl", 0.0) * (50.0 / max(hz, 5.0)) * (r - 1) / 3)
    etai = max(0.2, p["e0"] - p["e1"] * (math.log(r) - math.log(3.0)) ** 2 - p.get("ks", 0.0) * s2
               - p.get("ks1", 0.0) * hz / 50.0)
    return pc, etav, etai


def _cycle(p: dict, te: float, tc: float, hz: float, tl: float) -> tuple[float, float]:
    """Per Hz: (heat kW, compressor electricity kW) at evaporating te, condensing tc, liquid tl."""
    pc, etav, etai = _state(p, te, tc, hz)
    sh = p.get("sh", SH_K)
    tsuc = te + sh
    rho = RF.rho_v(te) * (te + 273.15) / (tsuc + 273.15)
    hs = RF.h_v(te) + CPV * sh
    dh_is = RF.h_ps(pc, RF.s_v(te) + CPV * math.log((tsuc + 273.15) / (te + 273.15))) - hs
    w = dh_is / etai
    m = V_M3 * p["hzs"] * rho * etav
    return m * (hs + 0.95 * w - RF.h_l(tl)), m * w


def _liquid(p: dict, tc: float, tw: float, tret: float | None) -> float:
    tret = min(tw - 0.5, tw - 5.0 if tret is None else tret)
    return max(tret, min(tc - 1.0, tret + p.get("asc", 2.0)))


def solve(p: dict, q: float, t_air: float, t_out: float, rh_frac: float, hz: float | None = None,
          t_ret: float | None = None, frost: bool = False) -> tuple[float, float, float, float]:
    """The study's power(): at heat q (the approach) and outlet t_out. Returns (electricity kW, Hz, heat kW, Te °C):
    hz None: the frequency for q (heat = q); hz given: the heat at that frequency (q only sets the approach)."""
    x = q / XREF_KW
    b, sp = p["b"], p.get("split", 0.5)
    tc = t_out + 3 + b * x * (1 - sp)
    tl = _liquid(p, tc, t_out, t_ret)
    qe, f = q * 0.75, hz or q / 0.15
    rr = rpm(p, f)
    ts = te = t_air
    qhz = phz = 0.0
    qq = q
    for _ in range(INNER_IT):
        rr = rpm(p, f)
        geff = p["g"] * (rr / 520.0) ** p.get("fan_exp", 0.75)
        ts = surface_temp(t_air, rh_frac, qe, geff)
        te = ts - 2 - b * x * sp
        qhz, phz = _cycle(p, te, tc, f, tl)
        f = hz or q / qhz
        qq = f * qhz
        qe = max(0.05, qq - f * phz * 0.95)
    fan = min(0.200, p.get("fan0", 0.020) * (rpm(p, f) / 520.0) ** 3)
    pcomp = f * phz
    pcomp += p.get("pf", 0.0) * f / 50.0 + p.get("wl", 0.0) + p.get("kq", 0.0) * pcomp * pcomp
    if frost:
        fr = frost_rate(t_air, rh_frac, ts) * 1000
        fw = p.get("fw")
        if fw:                       # the frost onset: weighted min(1, −Ts / fw) (no jump at a surface of 0 °C)
            fr *= min(1.0, max(0.0, -ts) / max(0.1, fw))
        pcomp /= 1 - min(0.5, p.get("d", 0.0) * fr)
    return pcomp + fan + CONTROLS_KW, f, qq, te


def frost_rate(ta: float, rh_frac: float, ts: float) -> float:
    """kg of frost per kg of air on a coil surface ts (the fit's defrost term)."""
    return max(0.0, w_of(rh_frac * psat_w(ta)) - w_of(psat_w(ts))) if ts < 0 else 0.0


@dataclass
class Point:
    """One steady operating point (the fields the unit map and the unit factors read from cycle_model.Point)."""
    power_kw: float        # the outdoor unit and electronics (no pump)
    heat_kw: float         # to the water
    outlet: float          # °C
    t_evap: float          # °C


def _rh(rh: float | None) -> float:
    return max(0.05, min(1.0, (RH_DEFAULT if rh is None else rh) / 100.0))


def heating(p: dict, hz: float, t_ret: float, lpm: float, t_air: float, rh: float | None = None,
            fan: float | None = None, it: int = OUTER_IT, ice: float = 0.0) -> Point:
    """The model at a frequency, a return temperature, a pump flow (l/min) and the air (cycle_model.heating's
    signature; fan and ice are not used: the fan follows the frequency). The defrosts on average are included
    (p["_frost"], default on; off: the clean coil)."""
    if hz <= 0 or lpm <= 0:
        raise ValueError("no frequency or no flow")
    mc = max(0.5, lpm) * RF.CW
    rhf = _rh(rh)
    q = max(0.3, hz * 0.13)
    e = te = 0.0
    for _ in range(max(1, it)):
        t_out = t_ret + q / mc
        e, _f, qn, te = solve(p, q, t_air, t_out, rhf, hz=hz, t_ret=t_ret, frost=p.get("_frost", True))
        if not math.isfinite(qn) or qn <= 0:
            raise ValueError("no heat")
        done = abs(qn - q) < 0.002
        q = qn
        if done:
            break
    return Point(power_kw=e, heat_kw=q, outlet=t_ret + q / mc, t_evap=te)


def hz_for_heat(p: dict, q: float, t_ret: float, lpm: float, t_air: float, rh: float | None = None,
                fan: float | None = None, lo: float = 8.0, hi: float = 130.0) -> float | None:
    """The frequency that gives heat q (kW); None when even hi does not (cycle_model.hz_for_heat's signature)."""
    qh = heating(p, hi, t_ret, lpm, t_air, rh).heat_kw
    if qh < q:
        return None
    ql = heating(p, lo, t_ret, lpm, t_air, rh).heat_kw
    if ql >= q:
        return lo
    for _ in range(10):
        mid = min(hi - 0.25, max(lo + 0.25, lo + (q - ql) * (hi - lo) / max(1e-9, qh - ql)))
        qm = heating(p, mid, t_ret, lpm, t_air, rh).heat_kw
        if abs(qm - q) < 0.003:
            return mid
        if qm < q:
            lo, ql = mid, qm
        else:
            hi, qh = mid, qm
    return lo + (q - ql) * (hi - lo) / max(1e-9, qh - ql)


# ------------------------------------------------------------------------------------------------ the parameter file
def validate(doc: dict, models: dict) -> list[str]:
    """Problems of hardware/simple_model.yaml (empty: usable) against the Model files (models: code → Model dict)."""
    probs: list[str] = []
    head = doc.get("header") or {}
    if head.get("format") != 1:
        probs.append(f"format {head.get('format')!r} (this code reads 1)")
    par = doc.get("parameters") or {}
    for k in PARAMS:
        v = (par.get(k) or {}).get("value") if isinstance(par.get(k), dict) else None
        if not isinstance(v, (int, float)) or not math.isfinite(v):
            probs.append(f"parameter {k}: missing or not a number")
        elif not (par[k].get("source") or "").strip():
            probs.append(f"parameter {k}: no source")
    for k in par:
        if k not in PARAMS and k not in OPTIONAL:
            probs.append(f"unknown parameter {k}")
    for code, m in (doc.get("models") or {}).items():
        if code not in models:
            probs.append(f"model {code}: no Model file")
            continue
        for k, ent in (m or {}).items():
            if k not in ("fan_scale", "current_limit_kw"):
                probs.append(f"model {code}: unknown entry {k}")
            elif not isinstance((ent or {}).get("value"), (int, float)) or not (ent.get("source") or "").strip():
                probs.append(f"model {code}: {k} needs a value and a source")
    if not doc.get("models"):
        probs.append("no models")
    return probs


def params_for(doc: dict, code: str) -> dict:
    """The parameter set of one Model ('_kind': 'simple'); fan_scale and the electricity cap from its entry."""
    p = {k: float(v["value"]) for k, v in (doc.get("parameters") or {}).items()}
    m = (doc.get("models") or {}).get(code) or {}
    p["fan_scale"] = float((m.get("fan_scale") or {}).get("value", 1.0))
    cap = (m.get("current_limit_kw") or {}).get("value")
    if cap is not None:
        p["_p_limit_kw"] = float(cap)
    p["_kind"] = "simple"
    return p
