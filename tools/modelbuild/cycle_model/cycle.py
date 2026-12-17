"""The Cycle model's shared parts (model.py): the Series' hardware (use_series), the coil's moist-air surface and
frost, the table points and frequency limits of a Model file, Nelder-Mead. The refrigerant cycle is model.py's, with
CoolProp states (props.py); the old v9 study fit that lived here (polynomial properties) was removed on 13 Dec 2026.
"""
import functools
import os


from .. import core

PH = core.load_module('models.physics')        # the physical constants and moist-air formulas (physics.yaml)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SC, SH = 3.0, 5.0         # K: liquid subcooling and suction superheat (model assumptions; states from props.py)
# The Series' hardware (use_series): displacement V (m³), revolutions per second per HeishaMon Hz HZS (1.0 where
# the file has none), the compressor datasheet anchor DS (None: the Series has none), the refrigerant and the
# fan curve. Read from the Series file, never written here.
V = HZS = DS = None
SERIES = SERIES_FLUID = None
FAN_FROM_SERIES = False        # the Series file has its own fan_curve (else the J curve)
SERIES_DIR = os.path.join(ROOT, 'tools/modelbuild/hw/hardware')
DS_KEYS = {'te': 'evaporating_c', 'tc': 'condensing_c', 'sh': 'superheat_k', 'tl': 'liquid_c', 'rps': 'rps',
           'q': 'cooling_kw', 'p': 'input_kw'}


@functools.lru_cache(maxsize=None)
def series_hw(series: str) -> dict:
    """The fit's hardware of one Series from its Series file (hw/hardware/series/<series>.yaml): refrigerant,
    displacement, rps per Hz (1.0 when the file has none), the compressor datasheet point (None when
    the file has none or any of its values is unknown) and the fan curve [(Hz, rpm), ...] (None: fan_curve.py's)."""
    HC = core.load_module('hardware_config')
    doc = HC.load_series(SERIES_DIR).get(series)
    if doc is None:
        raise SystemExit(f'no Series file hw/hardware/series/{series}.yaml')
    c = HC.constants(doc)
    if c.get('compressor_displacement_m3') is None:
        raise SystemExit(f'series/{series}.yaml: constants.compressor_displacement_m3 is needed for the fit')
    ds = doc.get('compressor_datasheet') or {}
    dsv = {k: HC.value(ds.get(f)) for k, f in DS_KEYS.items()}
    fan = HC.value(doc.get('fan_curve'))
    return {'series': series, 'fluid': c['_fluid'], 'V': float(c['compressor_displacement_m3']),
            'HZS': float(c.get('compressor_rps_per_hz', 1.0)),
            'DS': {k: float(v) for k, v in dsv.items()} if ds and None not in dsv.values() else None,
            'fan_pts': [tuple(float(v) for v in pt) for pt in fan] if fan else None}


def use_series(series: str) -> dict:
    """Make the cycle compute for this Series (its refrigerant for this thread, V, HZS, DS, the fan curve)."""
    global V, HZS, DS, SERIES, FAN_FROM_SERIES, SERIES_FLUID
    hw = dict(series_hw(series))
    from . import props
    props.use_fluid(hw['fluid'])
    V, HZS, DS, SERIES, SERIES_FLUID = hw['V'], hw['HZS'], hw['DS'], series, hw['fluid']
    FAN_FROM_SERIES = bool(hw['fan_pts'])
    from . import fan_curve
    fan_curve.use_fan_curve(hw['fan_pts'])
    return hw


@functools.lru_cache(maxsize=None)
def _model_files() -> dict:
    return core.load_module('hardware_config').load_models(SERIES_DIR)


def series_of(models) -> str:
    """The one Series of these Models (their Model files' series); a fit covers one Series."""
    files = _model_files()
    found = {m: (files.get(m) or {}).get('series') for m in models}
    missing = [m for m, s in found.items() if not s]
    if missing:
        raise SystemExit(f'no Model file (or no series) for {", ".join(missing)}')
    if len(set(found.values())) != 1:
        raise SystemExit('one Series per fit: ' + ', '.join(f'{m} {s}' for m, s in found.items()))
    return next(iter(found.values()))


# ------------------------------------------------------------------------ moist air (same as the cycle model)
psat_w = PH.psat
h_air = PH.h_air


def h_sat(ts):
    w = w_of(psat_w(ts))
    return h_air(ts, w) - (H_FUS * w if ts < 0 else 0.0)


# the integration's safeguarded Newton coil solve (simple_model.py, branch simple-model), same result as the bisection
P_ATM, CP_AIR, CP_VAP, H_VAP, H_FUS = PH.P_ATM, PH.CP_AIR, PH.CP_VAP, PH.H_VAP, PH.H_FUS
SURFACE_SPAN_K, BISECT_STEPS, NEWTON_TOL_K, NEWTON_MAX, STEP_BRACKET_K = 40.0, 22, 1.0e-4, 40, 0.05
def _dpsat(t: float, p: float) -> float:
    """d psat / dt at t (p = psat_w(t))."""
    return PH.dpsat(t, p)


def w_of(p: float) -> float:
    """Humidity ratio (kg water per kg dry air) at vapour pressure p (Pa)."""
    return PH.humidity_ratio(p)


def _h_sat_d(ts: float) -> tuple[float, float]:
    """h_sat and its slope (J/(kg·K)) at ts (the step at 0 °C has no slope)."""
    p = psat_w(ts)
    w = w_of(p)
    dw = PH.EPS * P_ATM / (P_ATM - p) ** 2 * _dpsat(ts, p)
    lat = H_VAP + CP_VAP * ts - (H_FUS if ts < 0 else 0.0)
    return CP_AIR * ts + w * lat, CP_AIR + CP_VAP * w + lat * dw


def _duty(ha: float, ts: float, ta: float, g: float) -> float:
    """kW the air gives when cooled from enthalpy ha to saturation at ts (0 at or above ta), as fitted."""
    return g * max(0.0, ha - min(ha, h_sat(ts))) / 1000.0 if ts < ta else 0.0


def surface_temp_bisect(ta: float, rh: float, qe: float, g: float) -> float:
    """The reference solve: 18 bisection steps on [ta − 40, ta]. rh as a fraction (0..1)."""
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
    """The coil surface temperature (°C) at which g kg/s of air at (ta, rh) gives qe kW: a safeguarded Newton on the
    bracket [ta − 40, ta] (a step outside the bracket, or one that does not shrink it, bisects). The duty is
    monotonic but steps down by g·1.26 kW·s/kg at ts = 0 (the ice): a duty inside that step has no exact root and the
    bracket closes on 0 °C, as the bisection does. Same result as surface_temp_bisect within its 0.00015 K
    resolution (the bracket ends are kept as the bisection's: the duty at ta − 40 too small gives ta − 40)."""
    ha = h_air(ta, w_of(rh * psat_w(ta)))
    lo, hi = ta - SURFACE_SPAN_K, ta
    if qe <= 0.0:
        return hi
    if _duty(ha, lo, ta, g) <= qe:                # more duty than the span can give: the bracket's cold end
        return lo
    k = g / 1000.0
    # start: linear in the saturation slope at ta
    hs, dh = _h_sat_d(ta)
    x = ta - qe / (k * max(dh, 1.0))
    if not lo < x < hi:
        x = (lo + hi) / 2
    for _ in range(NEWTON_MAX):
        hs, dh = _h_sat_d(x)
        f = k * max(0.0, ha - min(ha, hs)) - qe if x < ta else -qe
        if f > 0:                                 # too much duty: the surface is warmer
            lo = x
        else:
            hi = x
        if hi - lo < NEWTON_TOL_K:
            break
        if lo < 0.0 <= hi and hi - lo < STEP_BRACKET_K:   # the root sits in the ice step: as the reference does
            return surface_temp_bisect(ta, rh, qe, g)
        nx = x + f / (k * dh) if dh > 0 and ha > hs else None   # f = duty − qe falls with x: x + f / (k·dh)
        if nx is not None and abs(nx - x) < NEWTON_TOL_K and lo <= nx <= hi:
            x = nx
            break
        x = nx if nx is not None and lo < nx < hi else (lo + hi) / 2
    return min(hi, max(lo, x))


def frost_rate(ta, rh, ts):
    return max(0.0, w_of(rh * psat_w(ta)) - w_of(psat_w(ts))) if ts < 0 else 0.0


def rh_test(ta):
    wb = {2: 1.0, 7: 6.0, -7: -8.0, 12: 11.0}.get(round(ta))
    if wb is None:
        return 0.6 if ta < -10 else 0.84
    pv = psat_w(wb) - PH.PSYCHRO_A * P_ATM * (ta - wb)
    return max(0.05, min(1.0, pv / psat_w(ta)))


def p_fan(f):
    # 5J manual: DC fan 60 W output, 520 rpm at the heating rating (~34 Hz); 20 W input there assumed; P ~ speed³
    return min(0.070, 0.020 * (0.35 + 0.65 * f / 34.0) ** 3)


# ------------------------------------------------------------------------ the R32 cycle


# ------------------------------------------------------------------------ table points from the Model file
def _hc():
    from tools.modelbuild import core
    return core.load_module('hardware_config')


def fit_limits(code):
    """The frequency limits the fit reads: [(outdoor_c, min_hz, max_hz or None)] of the rows with a minimum, from the
    Verified limits and the Proposals (limits.inputs: never a fitted value); a known maximum somewhere: the rows
    without one are left out; all unknown: kept, the maximum None (not known yet)."""
    from tools.modelbuild import limits as LIM
    lim = [(float(r['outdoor_c']), float(r['min_hz']), None if r.get('max_hz') is None else float(r['max_hz']))
           for r in LIM.inputs(code)['frequency_limits'] if r.get('min_hz') is not None]
    if any(r[2] is not None for r in lim):
        lim = [r for r in lim if r[2] is not None]
    return sorted(lim)


def read_model(code, tmax=15.0):
    lim = fit_limits(code)
    pts = []
    tp = (_hc().load_model(code) or {}).get('table_points') or {}   # the public data (ADR-0011: hw/data, not the file)
    for p in tp.get('points') or []:
        if str(p['src']).startswith('panasonic'):
            src = 'pan'
        elif str(p['src']).startswith('keymark'):
            src = 'kmin' if p.get('min_load') or p.get('cycling') else 'kmod'
        elif str(p['src']).startswith('tested'):
            src = 'kmod'                              # a tested EN 14511 point (ADR-0010 amendment): fitted as a rated one
        else:
            continue
        pt = {'src': src, 'ta': float(p['outdoor_c']), 'tw': float(p['water_c']), 'q': float(p['heat_kw']),
              'p': float(p['elec_kw'])}
        if str(p['src']).startswith('tested'):
            pt['tested'], pt['part_load'] = True, bool(p.get('part_load'))
        if p.get('load_kw') is not None:
            pt['load'] = float(p['load_kw'])
        for k in ('climate', 'application'):          # a KEYMARK point's climate and application (keymark_exclusions)
            if isinstance(p.get(k), str):
                pt[k] = p[k]
        pts.append(pt)
    return [x for x in pts if x['ta'] <= tmax], lim


def fminmax(lim, ta):
    best = lim[0]
    for o, mn, mx in lim:
        if o <= ta:
            best = (o, mn, mx)
    return best[1], best[2]


def nelder_mead(f, x0, step, it, tol=1e-7, patience=60):
    n = len(x0)
    last, stall = None, 0
    simp = [x0[:]] + [[x0[j] + (step[j] if j == i else 0) for j in range(n)] for i in range(n)]
    vals = [f(x) for x in simp]
    for _ in range(it):
        o = sorted(range(n + 1), key=lambda i: vals[i])
        simp, vals = [simp[i] for i in o], [vals[i] for i in o]
        if last is not None and last - vals[0] < tol:
            stall += 1
            if stall >= patience and vals[-1] - vals[0] < 1e-6:
                break
        else:
            stall = 0
        last = vals[0]
        c = [sum(simp[i][j] for i in range(n)) / n for j in range(n)]
        r = [c[j] + (c[j] - simp[-1][j]) for j in range(n)]
        fr = f(r)
        if fr < vals[0]:
            e = [c[j] + 2 * (c[j] - simp[-1][j]) for j in range(n)]
            fe = f(e)
            simp[-1], vals[-1] = (e, fe) if fe < fr else (r, fr)
        elif fr < vals[-2]:
            simp[-1], vals[-1] = r, fr
        else:
            ct = [c[j] + 0.5 * (simp[-1][j] - c[j]) for j in range(n)]
            fc = f(ct)
            if fc < vals[-1]:
                simp[-1], vals[-1] = ct, fc
            else:
                simp = [simp[0]] + [[simp[0][j] + 0.5 * (s[j] - simp[0][j]) for j in range(n)] for s in simp[1:]]
                vals = [vals[0]] + [f(s) for s in simp[1:]]
    i = min(range(n + 1), key=lambda i: vals[i])
    return simp[i], vals[i]


