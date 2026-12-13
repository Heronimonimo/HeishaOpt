"""The Simple model's cycle (v9): a closed-form R32 cycle fitted on one Model's table points only.

The empirical "heat per Hz" and "fraction of Carnot" of the simple model (v5/v7, ADR-0007) replaced by the refrigerant:
  evaporator   coil surface ts from moist air:  g·(h_air(Ta, RH) − h_sat(ts)) = Qe;  Te = ts − 2 − b·x·split
  condenser    Tc = Tw + 3 + b·x·(1 − split);  x = Q / Qnom;  liquid subcooled 3 K, suction superheated 5 K
  compressor   ṁ = V · Hz · hzs · ρ_v(Te) · η_vol(r),  η_vol = 1 − cv·(r^(1/1.15) − 1),  r = p(Tc) / p(Te)
               w = Δh_isentropic / η_is(r),  η_is = e0 − e1·(ln r − ln 3)²;  5 % of w lost to ambient
  heat         Q = ṁ · (h_suction + 0.95·w − h_liquid)          electricity  P = ṁ·w + fan(Hz) + 10 W controls
  defrost      P /= (1 − min(0.5, d · frost per kg air · 1000))
Fitted: cv, e0, e1, g, d (5). Fixed: b (per job), split 0.5, displacement V and hzs from the Series file, and the
compressor datasheet point of the Series file (compressor_datasheet; J: 9KD240 at evaporating 7, condensing 55,
suction 15, liquid 55 °C, 57.5 rps: 6845 W cooling, 2489 W input) as an anchor. Table points: the Model file's table_points (Panasonic + KEYMARK; min_load points at the
Model's min_hz). Output: models/<name>.json (parameters, scores) and models/<name>_units.md.
"""
import argparse
import json
import functools
import math
import os
import random
import re

import time

from .. import core

RF = core.load_module('refrigerant')
PH = core.load_module('models.physics')        # the physical constants and moist-air formulas (physics.yaml)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SC, SH, CPV = 3.0, 5.0, 1.1
# The Series' hardware (use_series): displacement V (m³), revolutions per second per HeishaMon Hz HZS (the default
# where hzs is not fitted), the compressor datasheet anchor DS (None: the Series has none), the refrigerant and the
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
    displacement, rps per Hz (1.0 when the file has none: then fit hzs), the compressor datasheet point (None when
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
    RF.use_fluid(hw['fluid'])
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


# ------------------------------------------------------------------------ moist air (same as the simple model)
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
def cycle(par, te, tc):
    """Per Hz: (heat kW/Hz, compressor electricity kW/Hz) at evaporating te and condensing tc (°C)."""
    pe, pc = RF.psat(te), RF.psat(tc)
    r = pc / pe
    etav = max(0.2, 1 - par['cv'] * (r ** (1 / 1.15) - 1))
    tsuc = te + SH
    rho = RF.rho_v(te) * PH.kelvin(te) / PH.kelvin(tsuc)
    hs = RF.h_v(te) + CPV * SH
    dh_is = RF.h_ps(pc, RF.s_v(te) + CPV * math.log(PH.kelvin(tsuc) / PH.kelvin(te))) - hs
    etai = max(0.2, par['e0'] - par['e1'] * (math.log(r) - math.log(3.0)) ** 2)
    w = dh_is / etai
    m = V * HZS * rho * etav                        # kg/s per Hz
    return m * (hs + 0.95 * w - RF.h_l(tc - SC)), m * w


def power(par, q, ta, tw, rh, qnom, f_fixed=None):
    """(electricity kW, frequency Hz, Te °C) at heat q; f_fixed: the frequency is given (min-load points) and the
    returned value is the heat there instead (electricity, heat, Te)."""
    x = q / qnom
    b, sp = par['b'], par.get('split', 0.5)
    tc = tw + 3 + b * x * (1 - sp)
    qe = q * 0.75
    for _ in range(3):
        ts = surface_temp(ta, rh, qe, par['g'])
        te = ts - 2 - b * x * sp
        qhz, phz = cycle(par, te, tc)
        f = f_fixed if f_fixed else q / qhz
        qq = f * qhz
        qe = max(0.05, qq - f * phz * 0.95)
    p = f * phz / (1 - min(0.5, par['d'] * frost_rate(ta, rh, ts) * 1000)) + p_fan(f) + 0.010
    return (p, f, te) if not f_fixed else (p, qq, te)


def datasheet(par):
    """(cooling capacity kW, input kW) of the compressor at the datasheet point with this η_vol/η_is."""
    pe, pc = RF.psat(DS['te']), RF.psat(DS['tc'])
    r = pc / pe
    etav = max(0.2, 1 - par['cv'] * (r ** (1 / 1.15) - 1))
    ts = DS['te'] + DS['sh']
    rho = RF.rho_v(DS['te']) * PH.kelvin(DS['te']) / PH.kelvin(ts)
    hs = RF.h_v(DS['te']) + CPV * DS['sh']
    dh_is = RF.h_ps(pc, RF.s_v(DS['te']) + CPV * math.log(PH.kelvin(ts) / PH.kelvin(DS['te']))) - hs
    etai = max(0.2, par['e0'] - par['e1'] * (math.log(r) - math.log(3.0)) ** 2)
    m = V * DS['rps'] * rho * etav
    return m * (hs - RF.h_l(DS['tl'])), m * dh_is / etai


# ------------------------------------------------------------------------ table points from the Model file
def read_model(code, tmax=15.0):
    txt = open(os.path.join(ROOT, 'tools/modelbuild/hw/hardware/models', f'{code}.yaml')).read()
    lim = []
    fl = txt.split('frequency_limits:')[1]
    for m in re.finditer(r'outdoor_c: ([-\d.]+)[^\n]*\n?\s*min_hz: ([\d.]+)[^\n]*\n?\s*max_hz: ([\d.]+)', fl):
        lim.append(tuple(float(v) for v in m.groups()))
    if not lim:   # inline form
        for m in re.finditer(r'outdoor_c: ([-\d.]+), min_hz: ([\d.]+), max_hz: ([\d.]+)', fl):
            lim.append(tuple(float(v) for v in m.groups()))
    lim.sort()
    pts = []
    for p in re.split(r'\n    - src: ', txt.split('table_points:')[1])[1:]:
        g = lambda k: float(re.search(rf'\n\s+{k}: ([-\d.]+)', p).group(1))
        if p.startswith('"panasonic'):
            src = 'pan'
        elif p.startswith('"keymark'):
            src = 'kmin' if re.search(r'(cycling|min_load): true', p) else 'kmod'
        else:
            continue
        pt = {'src': src, 'ta': g('outdoor_c'), 'tw': g('water_c'), 'q': g('heat_kw'), 'p': g('elec_kw')}
        ml = re.search(r'\n\s+load_kw: ([-\d.]+)', p)
        if ml:
            pt['load'] = float(ml.group(1))
        pts.append(pt)
    return [x for x in pts if x['ta'] <= tmax], lim


def fminmax(lim, ta):
    best = lim[0]
    for o, mn, mx in lim:
        if o <= ta:
            best = (o, mn, mx)
    return best[1], best[2]


NAMES = ('cv', 'e0', 'e1', 'g', 'd')


def unpack(th, b, split):
    cv, e0, e1, g, d = th
    return {'cv': min(0.3, abs(cv)), 'e0': min(0.95, abs(e0)), 'e1': abs(e1), 'g': min(1.2, max(0.25, abs(g))),
            'd': abs(d), 'b': b, 'split': split}


def residuals(par, pts, lim, qnom):
    out = []
    for x in pts:
        rh = x.setdefault('rh', rh_test(x['ta']))
        mn, mx = fminmax(lim, x['ta'])
        try:
            if x['src'] == 'kmin':
                p, qq, te = power(par, x['q'], x['ta'], x['tw'], rh, qnom, f_fixed=mn)
                out.append((x, p, mn, qq))
            else:
                p, f, te = power(par, x['q'], x['ta'], x['tw'], rh, qnom)
                out.append((x, p, f, None))
        except (ValueError, ZeroDivisionError, OverflowError):
            out.append((x, None, None, None))
    return out


def cost(th, pts, lim, qnom, b, split, w_ds):
    par = unpack(th, b, split)
    s = 0.0
    for x, p, f, qq in residuals(par, pts, lim, qnom):
        if p is None or p <= 0:
            s += 25.0
            continue
        s += math.log(p / x['p']) ** 2
        mn, mx = fminmax(lim, x['ta'])
        if qq is not None:
            s += math.log(max(qq, 1e-3) / x['q']) ** 2
        else:
            if f < mn * 0.97:
                s += (math.log(mn / f) * 3) ** 2
            if f > mx * 1.03:
                s += (math.log(f / mx) * 3) ** 2
    qd, pd = datasheet(par)
    s += w_ds * (math.log(qd / DS['q']) ** 2 + math.log(pd / DS['p']) ** 2)
    return s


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


def summarize(par, pts, lim, qnom):
    res = residuals(par, pts, lim, qnom)
    groups, bad = {}, 0
    for x, p, f, qq in res:
        if p is None:
            bad += 1
            continue
        e = 100 * (p / x['p'] - 1)
        band = 'air<=-7' if x['ta'] <= -7 else 'air-7..2' if x['ta'] <= 2 else 'air>2'
        for k in ('all', x['src'], band):
            groups.setdefault(k, []).append(e)
    summ = {k: {'n': len(v), 'mape': round(sum(map(abs, v)) / len(v), 2), 'bias': round(sum(v) / len(v), 2)}
            for k, v in groups.items()}
    kmin = [100 * (qq / x['q'] - 1) for x, p, f, qq in res if qq is not None and p is not None]
    hz = {s: sorted(round(f, 1) for x, p, f, qq in res if x['src'] == s and qq is None and f) for s in ('pan', 'kmod')}
    qd, pd = datasheet(par)
    return {'scores': summ, 'unsolved': bad,
            'min_load_heat': {'mape': round(sum(map(abs, kmin)) / max(1, len(kmin)), 2),
                              'bias': round(sum(kmin) / max(1, len(kmin)), 2)},
            'solved_hz': {s: [v[0], v[len(v) // 2], v[-1]] if v else [] for s, v in hz.items()},
            'datasheet': {'q_model': round(qd, 3), 'q': DS['q'], 'p_model': round(pd, 3), 'p': DS['p']},
            'points': [{'src': x['src'], 'ta': x['ta'], 'tw': x['tw'], 'q': x['q'], 'p': x['p'],
                        'p_model': round(p, 4) if p else None, 'hz_model': round(f, 2) if f else None}
                       for x, p, f, qq in res]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--name', required=True)
    ap.add_argument('--model', default='MDC05J3E5')
    ap.add_argument('--qnom', type=float, default=5.0)
    ap.add_argument('--b', type=float, default=3.0)
    ap.add_argument('--split', type=float, default=0.5)
    ap.add_argument('--w-datasheet', type=float, default=1.0)
    ap.add_argument('--iter', type=int, default=3000)
    ap.add_argument('--starts', type=int, default=3)
    a, _ = ap.parse_known_args()
    t0 = time.time()
    use_series(series_of([a.model]))
    pts, lim = read_model(a.model)
    random.seed(1)
    best = None
    for k in range(a.starts):
        x0 = [0.05 + random.uniform(-0.02, 0.03), 0.70 + random.uniform(-0.08, 0.08), 0.05 + random.uniform(0, 0.1),
              0.5 + random.uniform(-0.15, 0.2), 0.15 + random.uniform(-0.05, 0.1)]
        f = lambda t: cost(t, pts, lim, a.qnom, a.b, a.split, a.w_datasheet)
        th, c = nelder_mead(f, x0, [0.02, 0.05, 0.05, 0.15, 0.05], a.iter)
        th, c = nelder_mead(f, th, [0.005, 0.01, 0.01, 0.05, 0.02], a.iter // 2)
        print(f'start {k}: cost {c:.4f} ' + ' '.join(f'{n}={v:.4g}' for n, v in zip(NAMES, unpack(th, a.b, a.split).values())), flush=True)
        if best is None or c < best[1]:
            best = (th, c)
    par = unpack(best[0], a.b, a.split)
    doc = {'study': 'simple_v9', 'seconds': round(time.time() - t0, 1), 'model': a.model, 'qnom': a.qnom, 'b': a.b, 'split': a.split,
           'w_datasheet': a.w_datasheet, 'n_points': len(pts), 'cost': round(best[1], 5), 'params': par,
           **summarize(par, pts, lim, a.qnom)}
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'), indent=1)
    s = doc['scores']
    lines = [f"# {a.name}: simple v9 ({SERIES} cycle) on {a.model} table points", '',
             "params: " + ', '.join(f'{k}={v:.4g}' for k, v in par.items()),
             f"table electricity MAPE/bias: all {s['all']['mape']}/{s['all']['bias']:+} %  " +
             '  '.join(f"{k} {v['n']}/{v['mape']}/{v['bias']:+}" for k, v in sorted(s.items()) if k != 'all'),
             f"min-load heat at min Hz: {doc['min_load_heat']}", f"solved Hz: {doc['solved_hz']}",
             f"datasheet: {doc['datasheet']}", f"unsolved points: {doc['unsolved']}", f"fit time: {doc['seconds']} s"]
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
