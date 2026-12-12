"""The Simple model's fan curve (v9c): v9b with one shared fan curve over the frequency instead of a fan scale per Model.

The 05/07/09 J run the same fan control: the higher rated fan speed of the bigger Models (520 / 560 / 670 rpm) comes
from their rating at a higher compressor frequency (≈ 33 / 47 / 60 Hz for 5 / 7 / 9 kW), not from another fan. The
three rated points give one curve rpm(f) (linear between them, extrapolated with the end slopes); the air flow is
∝ rpm (39.8 / 43.3 / 53.2 m³/min: 0.077 m³/min per rpm), the coil's effective air flow g(f) = g·(rpm(f)/520)^fan_exp
(effectiveness falls with more air: exponent 0.75; 1.0 as the proportional variant) and the fan power
20 W·(rpm(f)/520)³ (cap 90 W).

v9b:

v9 (simple/cycle.py) missed a speed effect: at 57.5 rps the compressor datasheet has 9 % less capacity and 12 %
more input than v9 gives, and the owner's data the same direction (heat per Hz falls, electricity per Hz rises with Hz).
v9b adds the two physical speed losses, both ∝ speed²:
  η_vol = 1 − cv·(r^(1/1.15) − 1) − kv·(f/50)²        suction/valve pressure losses grow with the gas velocity²
  η_is  = e0 − e1·(ln r − ln 3)² − ks·(f/50)²         flow and friction losses grow with speed²
The datasheet point (9KD240XCA21 at 57.5 rps: capacity and input) is the anchor that sees the speed (the tables give no
frequency), weighted --w-datasheet.

Series model: the WH-MDC05/07/09J3E5 are one machine (one service manual PAPAMY2003034CE: the same 9KD240 compressor,
coil, plate exchanger and refrigerant charge; they differ in frequency limits and in the fan speed Panasonic sets
per Model: the air flow scale AIR below), so every parameter is shared and the
points of the listed Models are fitted together; the load scale x = Q / --xref kW (the shared hardware). Per-Model
fits (--models with one Model) run side by side. Output: models/<name>.json and models/<name>_units.md.
"""
import argparse
import json
import math
import os
import random
import time

from . import cycle as v9

RF, SC, SH, CPV = v9.RF, v9.SC, v9.SH, v9.CPV          # V, HZS, DS: the Series' (v9.use_series)
# rated heating air flow per Model (service manual PAPAMY2003034CE specification tables): 39.8 / 43.3 / 53.2 m³/min at
# 520 / 560 / 670 rpm; the coil air flow g and the fan power scale with it (fan power ~ speed³)
AIR = {'MDC05J3E5': 39.8, 'MDC07J3E5': 43.3, 'MDC09J3E5': 53.2}   # v9b only (reference)
FAN_PTS = [(33.0, 520.0), (47.0, 560.0), (60.0, 670.0)]          # (≈ rated Hz, rated rpm) of 5J / 7J / 9J
FAN_EXP = [0.75]
J_FAN_PTS = list(FAN_PTS)                                       # the default curve (a Series file's fan_curve overrides)


def use_fan_curve(pts) -> None:
    """The fan curve of the Series being fitted ([(Hz, rpm), (Hz, rpm), (Hz, rpm)]); None: the default (J) curve."""
    FAN_PTS[:] = list(pts) if pts else J_FAN_PTS


def rpm(f):
    (f0, r0), (f1, r1), (f2, r2) = FAN_PTS
    if f <= f1:
        return max(300.0, r0 + (r1 - r0) / (f1 - f0) * (f - f0))
    return min(900.0, r1 + (r2 - r1) / (f2 - f1) * (f - f1))


def p_fan(f):
    return min(0.090, 0.020 * (rpm(f) / 520.0) ** 3)
NAMES = ('cv', 'e0', 'e1', 'g', 'd', 'kv', 'ks')


def _state(par, te, tc, f):
    pe, pc = RF.psat(te), RF.psat(tc)
    r = pc / pe
    s2 = (f / 50.0) ** 2
    etav = max(0.15, 1 - par['cv'] * (r ** (1 / 1.15) - 1) - par['kv'] * s2)
    etai = max(0.2, par['e0'] - par['e1'] * (math.log(r) - math.log(3.0)) ** 2 - par['ks'] * s2)
    return pc, etav, etai


def cycle(par, te, tc, f):
    """Per Hz at frequency f: (heat kW/Hz, compressor electricity kW/Hz)."""
    pc, etav, etai = _state(par, te, tc, f)
    tsuc = te + SH
    rho = RF.rho_v(te) * v9.PH.kelvin(te) / v9.PH.kelvin(tsuc)
    hs = RF.h_v(te) + CPV * SH
    dh_is = RF.h_ps(pc, RF.s_v(te) + CPV * math.log(v9.PH.kelvin(tsuc) / v9.PH.kelvin(te))) - hs
    w = dh_is / etai
    m = v9.V * v9.HZS * rho * etav
    return m * (hs + 0.95 * w - RF.h_l(tc - SC)), m * w


def power(par, q, ta, tw, rh, xref=5.0, f_fixed=None, gs=1.0):
    """(electricity kW, frequency Hz, Te °C) at heat q; with f_fixed: (electricity, heat at f_fixed, Te)."""
    x = q / xref
    b, sp = par['b'], par.get('split', 0.5)
    tc = tw + 3 + b * x * (1 - sp)
    qe, f = q * 0.75, f_fixed or q / 0.15
    for _ in range(4):
        ts = v9.surface_temp(ta, rh, qe, par['g'] * (rpm(f) / 520.0) ** FAN_EXP[0])
        te = ts - 2 - b * x * sp
        qhz, phz = cycle(par, te, tc, f)
        f = f_fixed or q / qhz
        qq = f * qhz
        qe = max(0.05, qq - f * phz * 0.95)
    p = f * phz / (1 - min(0.5, par['d'] * v9.frost_rate(ta, rh, ts) * 1000)) + p_fan(f) + 0.010
    return (p, f, te) if not f_fixed else (p, qq, te)


def datasheet(par):
    f = v9.DS['rps'] / v9.HZS
    pc, etav, etai = _state(par, v9.DS['te'], v9.DS['tc'], f)
    ts = v9.DS['te'] + v9.DS['sh']
    rho = RF.rho_v(v9.DS['te']) * v9.PH.kelvin(v9.DS['te']) / v9.PH.kelvin(ts)
    hs = RF.h_v(v9.DS['te']) + CPV * v9.DS['sh']
    dh_is = RF.h_ps(pc, RF.s_v(v9.DS['te']) + CPV * math.log(v9.PH.kelvin(ts) / v9.PH.kelvin(v9.DS['te']))) - hs
    m = v9.V * v9.DS['rps'] * rho * etav
    return m * (hs - RF.h_l(v9.DS['tl'])), m * dh_is / etai


def unpack(th, b, split):
    cv, e0, e1, g, d, kv, ks = th
    return {'cv': min(0.3, abs(cv)), 'e0': min(0.95, abs(e0)), 'e1': abs(e1), 'g': min(1.2, max(0.25, abs(g))),
            'd': abs(d), 'kv': min(0.5, abs(kv)), 'ks': min(0.5, abs(ks)), 'b': b, 'split': split}


def load_points(models):
    pts = []
    for m in models:
        p, lim = v9.read_model(m)
        for x in p:
            x['model'], x['lim'] = m, lim
            x['rh'] = v9.rh_test(x['ta'])
            x['gs'] = AIR.get(m, 39.8) / 39.8
        pts += p
    return pts


def residuals(par, pts, xref):
    out = []
    for x in pts:
        mn, mx = v9.fminmax(x['lim'], x['ta'])
        try:
            if x['src'] == 'kmin':
                p, qq, te = power(par, x['q'], x['ta'], x['tw'], x['rh'], xref, f_fixed=mn, gs=x['gs'])
                out.append((x, p, mn, qq))
            else:
                p, f, te = power(par, x['q'], x['ta'], x['tw'], x['rh'], xref, gs=x['gs'])
                out.append((x, p, f, None))
        except (ValueError, ZeroDivisionError, OverflowError):
            out.append((x, None, None, None))
    return out


def cost(th, pts, xref, b, split, w_ds):
    par = unpack(th, b, split)
    s = 0.0
    for x, p, f, qq in residuals(par, pts, xref):
        if p is None or p <= 0:
            s += 25.0
            continue
        s += math.log(p / x['p']) ** 2
        mn, mx = v9.fminmax(x['lim'], x['ta'])
        if qq is not None:
            s += math.log(max(qq, 1e-3) / x['q']) ** 2
        else:
            if f < mn * 0.97:
                s += (math.log(mn / f) * 3) ** 2
            if f > mx * 1.03:
                s += (math.log(f / mx) * 3) ** 2
    try:
        qd, pd = datasheet(par)
        s += w_ds * (math.log(qd / v9.DS['q']) ** 2 + math.log(pd / v9.DS['p']) ** 2)
    except (ValueError, ZeroDivisionError):
        s += 25.0
    return s


def _grp(es):
    return {'n': len(es), 'mape': round(sum(map(abs, es)) / len(es), 2), 'bias': round(sum(es) / len(es), 2)} if es else {}


def summarize(par, pts, xref):
    res = residuals(par, pts, xref)
    groups, bad, kmin = {}, 0, {}
    for x, p, f, qq in res:
        if p is None:
            bad += 1
            continue
        e = 100 * (p / x['p'] - 1)
        band = 'air<=-7' if x['ta'] <= -7 else 'air-7..2' if x['ta'] <= 2 else 'air>2'
        for k in ('all', x['src'], band, x['model'], f"{x['model']}:{x['src']}"):
            groups.setdefault(k, []).append(e)
        if qq is not None:
            kmin.setdefault(x['model'], []).append(100 * (qq / x['q'] - 1))
            kmin.setdefault('all', []).append(100 * (qq / x['q'] - 1))
    qd, pd = datasheet(par)
    hz = {}
    for x, p, f, qq in res:
        if f and qq is None:
            hz.setdefault(f"{x['model']}:{x['src']}", []).append(round(f, 1))
    return {'scores': {k: _grp(v) for k, v in groups.items()}, 'unsolved': bad,
            'min_load_heat': {k: _grp(v) for k, v in kmin.items()},
            'solved_hz': {k: [min(v), sorted(v)[len(v) // 2], max(v)] for k, v in hz.items()},
            'datasheet': {'q_model': round(qd, 3), 'q': v9.DS['q'], 'p_model': round(pd, 3), 'p': v9.DS['p']},
            'points': [{'model': x['model'], 'src': x['src'], 'ta': x['ta'], 'tw': x['tw'], 'q': x['q'], 'p': x['p'],
                        'p_model': round(p, 4) if p else None, 'hz_model': round(f, 2) if f else None}
                       for x, p, f, qq in res]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--name', required=True)
    ap.add_argument('--models', default='MDC05J3E5,MDC07J3E5,MDC09J3E5')
    ap.add_argument('--xref', type=float, default=5.0)
    ap.add_argument('--b', type=float, default=3.0)
    ap.add_argument('--split', type=float, default=0.5)
    ap.add_argument('--w-datasheet', type=float, default=5.0)
    ap.add_argument('--iter', type=int, default=4000)
    ap.add_argument('--starts', type=int, default=3)
    ap.add_argument('--fan-exp', type=float, default=0.75)
    a, _ = ap.parse_known_args()
    FAN_EXP[0] = a.fan_exp
    t0 = time.time()
    models = a.models.split(',')
    v9.use_series(v9.series_of(models))
    pts = load_points(models)
    random.seed(1)
    best = None
    for k in range(a.starts):
        x0 = [0.04 + random.uniform(-0.02, 0.03), 0.80 + random.uniform(-0.06, 0.06), 0.3 + random.uniform(-0.1, 0.1),
              0.45 + random.uniform(-0.1, 0.15), 0.2 + random.uniform(-0.05, 0.05),
              0.05 + random.uniform(0, 0.05), 0.05 + random.uniform(0, 0.05)]
        f = lambda t: cost(t, pts, a.xref, a.b, a.split, a.w_datasheet)
        th, c = v9.nelder_mead(f, x0, [0.02, 0.05, 0.1, 0.15, 0.05, 0.05, 0.05], a.iter)
        th, c = v9.nelder_mead(f, th, [0.005, 0.01, 0.02, 0.05, 0.02, 0.01, 0.01], a.iter // 2)
        print(f'start {k}: cost {c:.4f} ' + ' '.join(f'{n}={v:.4g}' for n, v in unpack(th, a.b, a.split).items()),
              flush=True)
        if best is None or c < best[1]:
            best = (th, c)
    par = unpack(best[0], a.b, a.split)
    doc = {'study': 'simple_v9c', 'fan_exp': a.fan_exp, 'seconds': round(time.time() - t0, 1), 'models': models, 'xref': a.xref, 'b': a.b,
           'split': a.split, 'w_datasheet': a.w_datasheet, 'n_points': len(pts), 'cost': round(best[1], 5),
           'params': par, **summarize(par, pts, a.xref)}
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'), indent=1)
    s = doc['scores']
    lines = [f"# {a.name}: simple v9c (R32 cycle + speed losses + shared fan curve) on {', '.join(models)} table points", '',
             'params: ' + ', '.join(f'{k}={v:.4g}' for k, v in par.items()),
             'table electricity n/MAPE/bias: ' + '  '.join(f"{k} {v['n']}/{v['mape']}/{v['bias']:+}"
                                                           for k, v in sorted(s.items()) if v),
             f"min-load heat at min Hz: {doc['min_load_heat']}", f"solved Hz: {doc['solved_hz']}",
             f"datasheet: {doc['datasheet']}", f"unsolved points: {doc['unsolved']}", f"fit time: {doc['seconds']} s"]
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
