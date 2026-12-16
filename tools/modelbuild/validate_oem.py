"""Validate a table-only fit (cycle_model/model.py parameters) on public OEM units: the electricity predicted from the
measured heat, as HeishaOpt's plan uses the model. No fitting on the OEM data: this is the "OEM validated" check of
docs/supported-models.md (config/map_validation.yaml).

Per unit (1-minute heatpumpmonitor.org data, the heating months, CC BY 4.0), in 5-minute rows:
  running     heat > 50 W or electricity > 200 W; predicted = cycle_model.model.power(params, heat, air, flow temperature,
              humidity) (the Map electricity) + the pump and the Electronics (P_TO); heat = the row's net
              metered heat (defrosts included, as the model's defrost loss is an average), at least 0.3 kW
  off         P_TO when the flow meter sees flow (≥ 3 l/min), else P_SB (KEYMARK 4130: 44 / 10 W)
  excluded    rows of hot water or cooling (and their whole 15-min window / day)
Air temperature: the unit's own outdoor sensor where published, else the weather archive (wx_T); humidity from the
weather archive (85 % without). Scores: 15-min windows (≥ 0.02 kWh) and days (≥ 250 of 288 rows): MAPE and total
energy bias, per unit and pooled; the energy bias of running rows by air band, heat band and water band; per month.
Level factor (as the integration's unit factor): per unit and day, measured ÷ predicted electricity of the running
rows of the previous 7 days (hot water excluded), applied to that day's running rows; a day is scored with the factor
only when those 7 days hold ≥ 20 kWh of running electricity. Scores are given raw and with the factor.
Days: the space-heating rows of a day (hot-water and cooling rows dropped, not the whole day), ≥ 250 of 288 rows
present and ≥ 200 usable. Cycling rows (running for only part of the 5 minutes) are scored apart from steady ones.
Aggregates only.

    python -m tools.modelbuild.validate_oem J --units 159,548,607,731 --interval 60 --offline \
        --params tools/modelbuild/studies/params/sva19_kmA.json --model MDC07J3E5 --name J_validate
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics as S
import time
from collections import defaultdict

from . import oem_data as oem
from .cycle_model import model as SV9

P_SB, P_TO, PUMP_LPM, ON_W = 0.010, 0.044, 3.0, 200.0
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cache')


# plausible 1-minute samples (W, l/min); a sample outside is a glitch and is left out of its 5-minute mean
RAW_LIMITS = {'heatpump_heat': (-20000.0, 40000.0), 'heatpump_flowrate': (0.0, 100.0)}
HZ_OK = (0.0, 150.0)          # the solved compressor frequency of a row; outside → hz None (solver run-away)
LPM_MIN_RUN = 3.0             # a running row below this flow (l/min) has no usable flow reading → lpm None


def rows5(raw: dict) -> list[dict]:
    """1-minute samples → 5-minute rows (means; kW, °C, l/min); a row needs ≥ 4 of its 5 minutes. A start is a
    minute above ON_W after a minute at or below it (no gap > 2 min between them); its off time is the minutes since
    the compressor last ran (None if unknown)."""
    by = defaultdict(list)
    starts = defaultdict(list)
    prev_t, prev_on, last_on = None, None, None
    for t in sorted(raw):
        on = (raw[t].get('heatpump_elec') or 0) > ON_W
        if on and prev_on is False and prev_t is not None and t - prev_t <= 120:
            starts[int(t) // 300 * 300].append((t - last_on) / 60.0 if last_on is not None else None)
        if on:
            last_on = t
        prev_t, prev_on = t, on
    for t, r in raw.items():
        by[int(t) // 300 * 300].append(r)
    out = []
    for t0 in sorted(by):
        rr = by[t0]
        if len(rr) < 4:
            continue
        def mean(k, scale=1.0):
            lo, hi = RAW_LIMITS.get(k, (-math.inf, math.inf))
            v = [r[k] for r in rr if r.get(k) is not None and lo <= r[k] <= hi]
            return sum(v) / len(v) * scale if v else None
        x = {'ts': t0, 'elec': mean('heatpump_elec', 1e-3), 'heat': mean('heatpump_heat', 1e-3),
             'flow': mean('heatpump_flowT'), 'ret': mean('heatpump_returnT'), 'lpm': mean('heatpump_flowrate'),
             'air': mean('heatpump_outsideT'), 'wx': mean('wx_T'), 'rh': mean('wx_rh'),
             'starts': starts.get(t0, []),
             'n_dfr': sum(1 for r in rr if (r.get('heatpump_elec') or 0) > ON_W and (r.get('heatpump_heat') or 0) <= 100),
             'n': len(rr), 'n_on': sum(1 for r in rr if (r.get('heatpump_elec') or 0) > ON_W),
             'excl': any((r.get('heatpump_dhw') or 0) > 0.01 or (r.get('heatpump_cooling') or 0) > 0.01 for r in rr)}
        x['dt'] = x['flow'] - x['ret'] if x['flow'] is not None and x['ret'] is not None else None
        x['air_unit'] = x['air'] is not None
        if x['air'] is None:
            x['air'] = x['wx']
        out.append(x)
    return out


def raw_glitches(raw: dict) -> dict:
    """Per field: the number of 1-minute samples outside RAW_LIMITS (diagnostic)."""
    return {k: sum(1 for r in raw.values() if r.get(k) is not None and not lo <= r[k] <= hi)
            for k, (lo, hi) in RAW_LIMITS.items()}


def lpm_check(rows) -> dict:
    """Flow-rate sanity per unit: a unit whose running median is below LPM_MIN_RUN but above 0.3 reports m³/h →
    × 1000/60; afterwards a running row below LPM_MIN_RUN gets lpm None. Off rows keep their value (pump detection)."""
    run = sorted(x['lpm'] for x in rows if x['lpm'] is not None and (x['heat'] or 0) > 0.5)
    med = run[len(run) // 2] if run else None
    d = {'running_median_lpm': round(med, 2) if med is not None else None, 'scale': 1.0,
         'running_below_min_pct': round(100 * sum(1 for v in run if v < LPM_MIN_RUN) / len(run), 1) if run else None}
    if med is not None and 0.3 < med < LPM_MIN_RUN:
        d['scale'] = 1000.0 / 60.0
        for x in rows:
            if x['lpm'] is not None:
                x['lpm'] *= d['scale']
    n = 0
    for x in rows:
        if x['lpm'] is not None and (x['heat'] or 0) > 0.05 and x['lpm'] < LPM_MIN_RUN:
            x['lpm'] = None
            n += 1
    d['running_rows_lpm_dropped'] = n
    return d


def recirc_fit(rows):
    """The unit's own outdoor sensor against the weather while running steady (fully running in this row and the one
    before, no defrost, no hot water, heat > 0.5 kW): sensor − weather = m + c·weather − k·Q_evap (Q_evap = heat −
    electricity, kW). k (K per kW of evaporator heat): the cold exhaust air drawn back into the intake. Least squares."""
    prev, pts = None, []
    for x in rows:
        ok = (x['n_on'] >= x['n'] and x['n_dfr'] == 0 and not x['excl'] and x['air_unit'] and x['wx'] is not None
              and x['heat'] is not None and x['elec'] is not None and x['heat'] > 0.5 and x['elec'] > 0.1)
        if ok and prev:
            pts.append((x['wx'], x['heat'] - x['elec'], x['air'] - x['wx']))
        prev = ok
    if len(pts) < 200:
        return None
    A = [[0.0] * 3 for _ in range(3)]; g = [0.0] * 3
    for w, qe, d in pts:
        v = (1.0, w, -qe)
        for i in range(3):
            g[i] += v[i] * d
            for j in range(3):
                A[i][j] += v[i] * v[j]
    M = [A[i][:] + [g[i]] for i in range(3)]
    for c in range(3):
        piv = max(range(c, 3), key=lambda r: abs(M[r][c])); M[c], M[piv] = M[piv], M[c]
        f = M[c][c]; M[c] = [v / f for v in M[c]]
        for r in range(3):
            if r != c:
                h = M[r][c]; M[r] = [a - h * b for a, b in zip(M[r], M[c])]
    m, cw, k = (M[i][3] for i in range(3))
    qes = sorted(q for _, q, _ in pts)
    return {'n': len(pts), 'm': round(m, 3), 'c': round(cw, 4), 'k_per_kw': round(k, 3),
            'qevap_p10_50_90': [round(qes[int(q * (len(qes) - 1))], 2) for q in (0.1, 0.5, 0.9)],
            'drop_at_median_k': round(k * qes[len(qes) // 2], 2),
            'r_share_at_rated_air': round(k * 1.21 * 43.3 / 60, 3)}


def set_air(rows, mode):
    """x['air'] for the model: 'hp' the unit's sensor (weather when missing), 'wx' the weather, 'wxrec' the weather
    minus the unit's recirculation k·Q_evap (running rows; recirc_fit)."""
    info = recirc_fit(rows) if mode == 'wxrec' else None
    for x in rows:
        if mode in ('wx', 'wxrec') and x['wx'] is not None:
            x['air'] = x['wx']
            if info and x['heat'] is not None and x['elec'] is not None and x['n_on'] > 0:
                x['air'] = x['wx'] - max(0.0, info['k_per_kw']) * max(0.0, x['heat'] - x['elec'])
    return info


START_OPTS = {                     # start-cost options (fixed values, never fitted on these data)
    'S0': 'steady at the 5-min mean heat (no start cost)',
    'S1': 'duty: the running minutes at heat ÷ duty, the off minutes at P_SB/P_TO',
    'S2': 'S1 + each start costs 1 min of the running power',
    'S3': 'S1 + each start costs 2 min of the running power',
    'S4': 'S1 + each start costs 4 min of the running power',
    'S5': 'S1 + each start costs A·(1 − e^(−t_off/τ)), A = 0.10 kWh, τ = 60 min (thermal mass cool-down)',
    'S6': 'EN 14825 below the minimum heat: P = P_min·(Cc·CR + 1 − Cc), CR = q / q_min, Cc = 0.9',
}


ANCHOR = None


def predict(par, rows, model):
    """x['preds'][option] (kW, 5-min mean) for every usable row."""
    from .cycle_model import cycle as v9
    lim = v9.read_model(model)[1]
    n_bad = 0
    for x in rows:
        if x['elec'] is None or x['heat'] is None or x['air'] is None:
            x['skip'] = True
            continue
        x['run'] = x['heat'] > 0.05 or x['elec'] * 1000 > ON_W
        if x['excl']:
            continue
        p_off = P_TO if (x['lpm'] or 0) >= PUMP_LPM else P_SB
        if not x['run']:
            x['preds'] = {k: p_off for k in START_OPTS}
            continue
        if x['flow'] is None:
            x['skip'] = True
            continue
        rh = x['rh'] if x['rh'] is not None else 85.0
        rh = rh / 100.0 if rh > 1.5 else rh
        pw = lambda q, **k: SV9.power(par, q, x['air'], x['flow'], rh, 5.0, model=model, tret=x['ret'], **k)
        try:
            p0, f0, _ = pw(max(0.3, x['heat']))
            duty = min(1.0, max(x['n_on'], 1) / x['n']) if x['n_on'] < x['n'] else 1.0
            if duty < 1.0:
                p1, _, _ = pw(max(0.3, x['heat'] / duty))
            else:
                p1 = p0
        except (ValueError, ZeroDivisionError, OverflowError):
            p0 = None
        if p0 is not None and ANCHOR is not None:     # the table anchor (anchor.py): electricity × exp(δ)
            p0 *= ANCHOR(model, x['air'], x['flow'], max(0.3, x['heat']))
            if duty < 1.0:
                p1 *= ANCHOR(model, x['air'], x['flow'], max(0.3, x['heat'] / duty))
            else:
                p1 = p0
        if p0 is None or not p0 > 0 or not p1 > 0:
            n_bad += 1
            x['skip'] = True
            continue
        pump = P_TO                                  # the pump (P_TO - P_SB) and the Electronics (P_SB): the model
                                                     # gives the Map electricity only (ADR-0010)
        s0 = p0 + pump
        s1 = duty * (p1 + pump) + (1 - duty) * p_off
        st = x['starts']
        per_row_h = x['n'] / 60.0
        extra = lambda kwh: kwh / per_row_h
        e_tau = lambda m: len(st) * (p1 + pump) * m / 60.0
        e_cool = sum(0.10 * (1 - math.exp(-(t if t is not None else 600.0) / 60.0)) for t in st)
        s6 = s0
        if x['heat'] < 3.5:
            try:
                mn, _ = v9.fminmax(lim, x['air'])
                pmin, qmin, _ = pw(max(0.5, x['heat']), f_fixed=mn)
                if qmin and x['heat'] < qmin:
                    cr = max(0.0, x['heat']) / qmin
                    s6 = (pmin + pump) * (0.9 * cr + 0.1) + p_off * (1 - cr) * 0.0
            except (ValueError, ZeroDivisionError, OverflowError):
                pass
        x['preds'] = {'S0': s0, 'S1': s1, 'S2': s1 + extra(e_tau(1)), 'S3': s1 + extra(e_tau(2)),
                      'S4': s1 + extra(e_tau(4)), 'S5': s1 + extra(e_cool), 'S6': s6}
        x['hz'] = f0
    return n_bad


def classify(rows):
    """x['steady'] = 1: the compressor ran every minute of this row and the 5 rows before (30 min, no gaps), without a
    defrost minute (running, heat ≤ 0.1 kW) or hot-water/cooling minute in this row and the 2 rows before.
    x['lowcls'] for running rows with heat < 1.5 kW: 1 defrost in the row, 2 a start in the row or the row before,
    3 hot water/cooling in the 3 rows before, 4 cycling (not every minute on), 5 other."""
    by = {x['ts']: x for x in rows}
    for x in rows:
        prev = [by.get(x['ts'] - 300 * k) for k in range(1, 6)]
        full = lambda r: r is not None and r['n_on'] >= r['n'] and r['n'] >= 4
        x['steady'] = 1 if (x.get('run') and full(x) and all(full(r) for r in prev)
                            and not any(r['n_dfr'] or r['excl'] for r in [x] + prev[:2])) else 0
        x['lowcls'] = None
        if x.get('run') and not x['excl'] and x['heat'] is not None and x['heat'] < 1.5:
            p1 = prev[0]
            x['lowcls'] = (1 if x['n_dfr'] else 2 if x['starts'] or (p1 and p1['starts']) else
                           3 if any(r and r['excl'] for r in prev[:3]) else 4 if x['n_on'] < x['n'] else 5)


def level_factor(rows, days=7, min_kwh=20.0):
    """x['fac'] on every row: measured ÷ predicted running electricity of the previous `days` days (None if less
    than min_kwh measured there)."""
    dkey = lambda ts: ts // 86400
    m, p = defaultdict(float), defaultdict(float)
    for x in rows:
        if x.get('run') and 'pred' in x and not x.get('excl') and not x.get('skip'):
            m[dkey(x['ts'])] += x['elec'] / 12
            p[dkey(x['ts'])] += x['pred'] / 12
    fac = {}
    for d in {dkey(x['ts']) for x in rows}:
        mm = sum(m.get(d - i, 0.0) for i in range(1, days + 1))
        pp = sum(p.get(d - i, 0.0) for i in range(1, days + 1))
        fac[d] = mm / pp if mm >= min_kwh and pp > 0 else None
    for x in rows:
        x['fac'] = fac.get(dkey(x['ts']))


def pred_of(x, use_fac):
    if not use_fac:
        return x['pred']
    if x.get('fac') is None:
        return None
    return x['pred'] * x['fac'] if x.get('run') else x['pred']


DAY_MIN_ROWS = 200


def windows(rows, key, min_rows, use_fac=False, day=False):
    g = defaultdict(list)
    for x in rows:
        g[key(x['ts'])].append(x)
    out = []
    for k, rs in g.items():
        if len(rs) < min_rows:
            continue
        if day:                                  # a day: its space-heating rows (hot water / cooling rows dropped)
            rs = [x for x in rs if not x.get('excl') and not x.get('skip')]
            if len(rs) < DAY_MIN_ROWS:
                continue
        elif any(x.get('excl') or x.get('skip') for x in rs):
            continue
        pr = [pred_of(x, use_fac) for x in rs]
        if any(v is None for v in pr):
            continue
        out.append((sum(x['elec'] for x in rs) / 12, sum(pr) / 12))
    return out


def score(out, thr):
    on = [o for o in out if o[0] >= thr]
    if not on:
        return None
    return {'n': len(on), 'mape': round(100 * S.mean(abs(p / m - 1) for m, p in on), 2),
            'bias': round(100 * (sum(p for _, p in out) / sum(m for m, _ in out) - 1), 2)}


def bands(rows, key, edges, use_fac=False):
    run = [x for x in rows if x.get('run') and 'pred' in x and not x.get('excl') and x['elec'] > 0.05
           and (not use_fac or x.get('fac') is not None)]
    pv = lambda x: pred_of(x, use_fac)
    res = {}
    for lo, hi in zip(edges, edges[1:]):
        b = [x for x in run if x.get(key) is not None and lo <= x[key] < hi]
        if len(b) >= 30:
            res[f'{lo:g}..{hi:g}'] = {'n': len(b), 'bias': round(100 * (sum(pv(x) for x in b) / sum(x['elec'] for x in b) - 1), 1)}
    return res


AIR4, FLOW3 = [-40, -7, 2, 7, 40], [0, 35, 45, 90]   # outdoor ≤ −7 / −7..2 / 2..7 / > 7 °C; outlet ≤ 35 / 35..45 / > 45 °C


HZ5 = [0, 22, 30, 40, 55, 90]
HZ25 = [0, 25, 150]            # the low-Hz band (< 25 Hz) against the rest (owner, 13 Dec)


def cross(rows, use_fac=False) -> dict:
    """Bias per (Hz band x outlet band) cell: {'<hz>|<flow>': {n, bias, energy_pct}} (cells of >= 30 rows; energy_pct:
    the cell's share of the measured electricity of all scored running rows). DHW and cooling slots are never scored
    (excl), so every cell is space heating."""
    run = [x for x in rows if x.get('run') and 'pred' in x and not x.get('excl') and x['elec'] > 0.05
           and (not use_fac or x.get('fac') is not None)]
    tot = sum(x['elec'] for x in run) or 1.0
    pv = lambda x: pred_of(x, use_fac)
    out = {}
    for h0, h1 in zip(HZ5, HZ5[1:]):
        for f0, f1 in zip(FLOW3, FLOW3[1:]):
            b = [x for x in run if x.get('hz') is not None and h0 <= x['hz'] < h1
                 and x.get('flow') is not None and f0 <= x['flow'] < f1]
            if len(b) >= 30:
                e = sum(x['elec'] for x in b)
                out[f'{h0:g}..{h1:g}|{f0:g}..{f1:g}'] = {'n': len(b), 'bias': round(100 * (sum(pv(x) for x in b) / e - 1), 1),
                                                       'energy_pct': round(100 * e / tot, 1)}
    return out


TREND_VARS = (('lpm', 10.0), ('dt', 10.0), ('flow', 10.0), ('air', 10.0), ('heat', 10.0), ('hz', 10.0))
# plausible sample ranges; a sample outside (sensor glitch, e.g. Hz -193558) is left out of the window mean
TREND_LIMITS = {'lpm': (0, 100), 'dt': (-20, 30), 'flow': (0, 90), 'air': (-40, 50), 'heat': (-20, 40), 'hz': (0, 150)}


def q15_rows(rows, use_fac):
    """15-min windows per unit of scored running rows: {sid, y = ln(pred / measured electricity), w = measured kWh-ish,
    the six variables (means), steady (all rows steady)}."""
    g = defaultdict(list)
    for x in rows:
        if x.get('run') and 'pred' in x and not x.get('excl') and x['elec'] > 0.05 and (not use_fac or x.get('fac') is not None):
            g[(x['sid'], x['ts'] // 900)].append(x)
    out = []
    for (sid, _k), rs in g.items():
        if len(rs) < 3:
            continue
        e, pv = sum(x['elec'] for x in rs), sum(pred_of(x, use_fac) for x in rs)
        if e <= 0 or pv <= 0:
            continue
        r = {'sid': sid, 'y': math.log(pv / e), 'w': e, 'steady': all(x.get('steady') for x in rs)}
        for v, _s in TREND_VARS:
            lo, hi = TREND_LIMITS[v]
            vals = [x[v] for x in rs if x.get(v) is not None and lo <= x[v] <= hi]
            r[v] = sum(vals) / len(vals) if vals else None
        out.append(r)
    return out


def _wslope(xs, ys, ws):
    sw = sum(ws)
    mx, my = sum(w * x for x, w in zip(xs, ws)) / sw, sum(w * y for y, w in zip(ys, ws)) / sw
    sxx = sum(w * (x - mx) ** 2 for x, w in zip(xs, ws))
    return sum(w * (x - mx) * (y - my) for x, y, w in zip(xs, ys, ws)) / sxx if sxx > 0 else None


def _demean(rs, keys):
    """Per unit, weighted: the values minus the unit's mean (unit fixed effects)."""
    by = defaultdict(list)
    for r in rs:
        by[r['sid']].append(r)
    out = []
    for us in by.values():
        sw = sum(r['w'] for r in us)
        m = {k: sum(r['w'] * r[k] for r in us) / sw for k in keys}
        out += [dict(r, **{k: r[k] - m[k] for k in keys}) for r in us]
    return out


def _wls(X, y, w):
    """Weighted least squares (no intercept: the data are demeaned) by the normal equations, pure Python."""
    k = len(X[0])
    A = [[sum(wi * xi[a] * xi[b] for xi, wi in zip(X, w)) for b in range(k)] for a in range(k)]
    c = [sum(wi * xi[a] * yi for xi, yi, wi in zip(X, y, w)) for a in range(k)]
    for i in range(k):                                   # Gauss-Jordan with partial pivoting
        p = max(range(i, k), key=lambda r: abs(A[r][i]))
        A[i], A[p], c[i], c[p] = A[p], A[i], c[p], c[i]
        if abs(A[i][i]) < 1e-12:
            return [0.0] * k
        for r in range(k):
            if r != i:
                f = A[r][i] / A[i][i]
                A[r] = [a - f * b for a, b in zip(A[r], A[i])]
                c[r] -= f * c[i]
    return [c[i] / A[i][i] for i in range(k)]


def _pctl(v, q):
    v = sorted(v)
    return v[int(q * (len(v) - 1))]


def trends(rows, use_fac=False, boot=200) -> dict:
    """Is there a trend in the electricity bias along each variable? Per variable: bins (6 quantiles of the 15-min
    windows: n, energy share, bias %), the weighted slope of ln(pred/measured) in % per 10 units, its unit-block
    bootstrap 90 % interval (units resampled, so one unit cannot carry it) and the within-unit slope (unit fixed
    effects). Joint: weighted least squares of ln(pred/measured) on the six standardised variables with unit fixed
    effects (all windows and the steady ones): % per standard deviation and per 10 units. DHW / cooling slots are not
    scored (excl): every window is space heating."""
    import random as _r
    rs = q15_rows(rows, use_fac)
    sids = sorted({r['sid'] for r in rs})
    tot = sum(r['w'] for r in rs) or 1.0
    out = {'windows': len(rs), 'units': sids, 'vars': {}}
    rng = _r.Random(7)
    for v, per in TREND_VARS:
        vr = [r for r in rs if r[v] is not None]
        if len(vr) < 60:
            continue
        xs = sorted(r[v] for r in vr)
        edges = [xs[int(q * (len(xs) - 1))] for q in (0, 1 / 6, 2 / 6, 3 / 6, 4 / 6, 5 / 6, 1)]
        bins = []
        for i, (lo, hi) in enumerate(zip(edges, edges[1:])):
            b = [r for r in vr if lo <= r[v] < hi or (i == 5 and r[v] == hi)]
            if b:
                e = sum(r['w'] for r in b)
                pv = sum(r['w'] * math.exp(r['y']) for r in b)
                bins.append({'range': [round(lo, 2), round(hi, 2)], 'n': len(b), 'energy_pct': round(100 * e / tot, 1),
                             'bias': round(100 * (pv / e - 1), 1)})
        sl = _wslope([r[v] for r in vr], [r['y'] for r in vr], [r['w'] for r in vr])
        bs = []
        by = defaultdict(list)
        for r in vr:
            by[r['sid']].append(r)
        for _ in range(boot if len(by) > 1 else 0):
            pick = [rng.choice(list(by)) for _ in by]
            sample = [r for u in pick for r in by[u]]
            b_ = _wslope([r[v] for r in sample], [r['y'] for r in sample], [r['w'] for r in sample])
            if b_ is not None:
                bs.append(b_)
        bs.sort()
        dm = _demean(vr, (v, 'y'))
        wu = _wslope([r[v] for r in dm], [r['y'] for r in dm], [r['w'] for r in dm])
        pct = lambda b: None if b is None else round(100 * b * per, 2)
        per_unit = {}
        for u, us in by.items():
            if len(us) >= 60:
                per_unit[u] = pct(_wslope([r[v] for r in us], [r['y'] for r in us], [r['w'] for r in us]))
        out['vars'][v] = {'bins': bins, 'slope_pct_per_10': pct(sl),
                          'boot90': [pct(bs[int(0.05 * (len(bs) - 1))]), pct(bs[int(0.95 * (len(bs) - 1))])] if bs else None,
                          'within_unit_pct_per_10': pct(wu), 'per_unit_pct_per_10': per_unit}
    keys = [v for v, _ in TREND_VARS]
    for name, sub in (('joint_all', rs), ('joint_steady', [r for r in rs if r['steady']])):
        sub = [r for r in sub if all(r[k] is not None for k in keys)]
        if len(sub) < 100:
            continue
        sd = {}
        for k in keys:
            sw = sum(r['w'] for r in sub)
            m = sum(r['w'] * r[k] for r in sub) / sw
            sd[k] = math.sqrt(sum(r['w'] * (r[k] - m) ** 2 for r in sub) / sw) or 1.0
        dm = _demean(sub, keys + ['y'])
        X = [[r[k] / sd[k] for k in keys] for r in dm]
        y = [r['y'] for r in dm]
        w = [r['w'] for r in dm]
        beta = _wls(X, y, w)
        bb = []                                  # unit-block bootstrap of the joint coefficients (50 draws: pure Python)
        by = defaultdict(list)
        for i, r in enumerate(dm):
            by[r['sid']].append(i)
        for _ in range(min(boot, 50) if len(by) > 1 else 0):
            idx = [i for u in [rng.choice(list(by)) for _ in by] for i in by[u]]
            bb.append(_wls([X[i] for i in idx], [y[i] for i in idx], [w[i] for i in idx]))
        out[name] = {'n': len(sub), 'sd': {k: round(sd[k], 2) for k in keys}, 'coef': {
            k: {'pct_per_sd': round(100 * beta[j], 2), 'pct_per_10': round(100 * beta[j] * 10 / sd[k], 2),
                'boot90_per_sd': [round(100 * _pctl([b[j] for b in bb], 0.05), 2), round(100 * _pctl([b[j] for b in bb], 0.95), 2)]
                if bb else None}
            for j, k in enumerate(keys)}}
    return out


def coarse_bands(rows) -> dict:
    """Bias by outdoor and by outlet (flow) temperature in coarse bands, raw and with the unit factor (owner, 13 Dec:
    where a fit's error sits over the lift)."""
    return {'by_air4': bands(rows, 'air', AIR4), 'by_air4_fac': bands(rows, 'air', AIR4, True),
            'by_flow3': bands(rows, 'flow', FLOW3), 'by_flow3_fac': bands(rows, 'flow', FLOW3, True)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--name', required=True)
    ap.add_argument('--offline', action='store_true')
    ap.add_argument('--params', required=True)
    ap.add_argument('--model', default='MDC07J3E5')
    ap.add_argument('--unit-models', default='', help='sid:MODEL,...: the Model per unit (several Models in one job)')
    ap.add_argument('--trends', action='store_true', help='bias trends along flow, dT, outlet, outdoor, heat and Hz')
    ap.add_argument('--start-opts', default=','.join(START_OPTS))
    ap.add_argument('--air', default='hp', choices=['hp', 'wx', 'wxrec'])
    ap.add_argument('--anchor', default='', help='FILE:KEY: an anchor study output (anchor.py) and its variant')
    ap.add_argument('--full-slots', action='store_true',
                    help='score only 5-min slots fully running or fully off (partial slots: their own count, energy share and bias)')
    a, _ = ap.parse_known_args()
    t0 = time.time()
    global ANCHOR
    if a.anchor:
        from .cycle_model import anchor as AN
        fn, key = a.anchor.rsplit(':', 1)
        ANCHOR = AN.Field(json.load(open(fn))['anchors'][key])
    pdoc = json.load(open(a.params))
    SV9.apply_series(SV9.series_of([a.model]))     # the Model's Series: refrigerant, displacement, rps per Hz, fan curve
    par = pdoc['params']
    if isinstance(par.get('cv_range'), list):
        par['cv_range'] = tuple(par['cv_range'])
    q15 = lambda ts: ts // 900
    day = lambda ts: time.strftime('%Y-%m-%d', time.gmtime(ts))
    doc = {'study': 'validate_oem', 'params_file': a.params, 'anchor': a.anchor, 'model': a.model, 'air': a.air, 'recirc': {},
           'full_slots': a.full_slots}
    global DAY_MIN_ROWS
    if a.full_slots:
        DAY_MIN_ROWS = 150      # a day keeps its full slots: at least 150 of 288 (12.5 h)
    doc['start_options'] = START_OPTS
    units = {}
    for sid in [int(u) for u in a.units.split(',')]:
        paths = oem.fetch(sid, CACHE, interval=a.interval, offline=a.offline)
        raw = oem.load(paths)
        rows = rows5(raw)
        doc.setdefault('sanity', {})[sid] = {'raw_glitches': raw_glitches(raw), 'lpm': lpm_check(rows)}
        del raw
        doc['recirc'][sid] = recirc_fit(rows)          # always reported (diagnostic)
        set_air(rows, a.air)
        um = dict(kv.split(':') for kv in filter(None, a.unit_models.split(',')))
        mdl = um.get(str(sid), a.model)
        if mdl != a.model:
            SV9.apply_series(SV9.series_of([mdl]))
        bad = predict(par, rows, mdl)
        hz_out = [x for x in rows if x.get('hz') is not None and not HZ_OK[0] <= x['hz'] <= HZ_OK[1]]
        for x in hz_out:
            x['hz'] = None
        doc['sanity'][sid]['hz_out'] = {'rows': len(hz_out), 'heat_kw': sorted(round(x['heat'], 2) for x in hz_out)[:10],
                                        'air': sorted(round(x['air'], 1) for x in hz_out)[:10]}
        for x in rows:
            x['state'] = 1 if x.get('run') and x['n_on'] >= x['n'] else 0 if x.get('run') else None
        classify(rows)
        if a.full_slots:     # a slot with both running and off minutes: not a steady point; kept aside, not scored
            for x in rows:
                if 'preds' in x and not x['excl'] and 0 < x['n_on'] < x['n']:
                    x['partial'] = True
                    x['excl'] = True
        units[sid] = ([x for x in rows if not x.get('skip') and (x.get('excl') or 'preds' in x)], bad, len(rows))
    for opt in [o for o in START_OPTS if o in a.start_opts.split(',')]:
        pooled, g15, gd, g15f, gdf = [], [], [], [], []
        res = {'units': {}}
        for sid, (ok, bad, n) in units.items():
            for x in ok:
                if 'preds' in x:
                    x['pred'] = x['preds'][opt]
            level_factor(ok)
            facs = sorted(x['fac'] for x in ok if x.get('fac') is not None)
            u = {'q15': score(windows(ok, q15, 3), 0.02), 'day': score(windows(ok, day, 250, day=True), 0.5),
                 'q15_fac': score(windows(ok, q15, 3, True), 0.02), 'day_fac': score(windows(ok, day, 250, True, True), 0.5),
                 'factor_p10_50_90': [round(facs[int(q * (len(facs) - 1))], 3) for q in (0.1, 0.5, 0.9)] if facs else None,
                 'by_state_fac': bands(ok, 'state', [0, 1, 2], True),
                 **coarse_bands(ok)}
            if opt == 'S0':
                offm = [x['elec'] for x in ok if not x.get('run') and not x['excl']]
                u.update({'rows': n, 'running': sum(1 for x in ok if x.get('run') and not x['excl']), 'unsolved': bad,
                          'off_median_w': round(1000 * S.median(offm)) if offm else None,
                          'starts_per_day': round(sum(len(x['starts']) for x in ok) / max(1, len({day(x['ts']) for x in ok})), 1)})
            if a.full_slots:
                pa = [x for x in ok if x.get('partial') and 'pred' in x]
                tot = sum(x['elec'] for x in ok if 'pred' in x and (not x['excl'] or x.get('partial')))
                u['partial'] = {'rows': len(pa), 'energy_share_pct': round(100 * sum(x['elec'] for x in pa) / max(1e-9, tot), 1),
                                'bias_raw': round(100 * (sum(x['pred'] for x in pa) / max(1e-9, sum(x['elec'] for x in pa)) - 1), 1) if pa else None,
                                'per_day_kwh': round(sum(x['elec'] for x in pa) / 12 / max(1, len({day(x['ts']) for x in ok})), 2)}
            res['units'][sid] = u
            g15 += windows(ok, q15, 3); gd += windows(ok, day, 250, day=True)
            g15f += windows(ok, q15, 3, True); gdf += windows(ok, day, 250, True, True)
            pooled += [dict(x, sid=sid) for x in ok]
        res['pooled'] = {'q15': score(g15, 0.02), 'day': score(gd, 0.5), 'q15_fac': score(g15f, 0.02), 'day_fac': score(gdf, 0.5),
                         'by_state_fac': bands(pooled, 'state', [0, 1, 2], True),
                         'by_heat_fac': bands(pooled, 'heat', [0, 1.5, 2.5, 3.5, 5, 7, 12], True),
                         'by_air_fac': bands(pooled, 'air', [-15, -7, -2, 2, 5, 8, 12, 20], True),
                         'by_hz_fac': bands(pooled, 'hz', [0, 22, 30, 40, 55, 90], True),
                         'by_heat': bands(pooled, 'heat', [0, 1.5, 2.5, 3.5, 5, 7, 12]),
                         'by_hz': bands(pooled, 'hz', [0, 22, 30, 40, 55, 90]), **coarse_bands(pooled),
                         'by_hz25': bands(pooled, 'hz', HZ25), 'by_hz25_fac': bands(pooled, 'hz', HZ25, True),
                         'hz_x_flow': cross(pooled), 'hz_x_flow_fac': cross(pooled, True)}
        if a.trends:
            res['trends'] = {'raw': trends(pooled), 'fac': trends(pooled, True)}
        st = [x for x in pooled if x.get('steady')]
        res['steady'] = {'rows': len(st), 'share_pct': round(100 * len(st) / max(1, sum(1 for x in pooled if x.get('run') and not x['excl'])), 1),
                         'by_heat_fac': bands(st, 'heat', [0, 1.5, 2.5, 3.5, 5, 7, 12], True),
                         'by_hz_fac': bands(st, 'hz', [0, 22, 30, 40, 55, 90], True),
                         'by_air_fac': bands(st, 'air', [-15, -7, -2, 2, 5, 8, 12, 20], True),
                         'by_heat': bands(st, 'heat', [0, 1.5, 2.5, 3.5, 5, 7, 12]),
                         'by_hz': bands(st, 'hz', [0, 22, 30, 40, 55, 90]),
                         'by_hz25': bands(st, 'hz', HZ25), 'by_hz25_fac': bands(st, 'hz', HZ25, True),
                         'hz_x_flow': cross(st), 'hz_x_flow_fac': cross(st, True)}
        hi = [x for x in pooled if x.get('run') and not x['excl'] and x['heat'] is not None and x['heat'] >= 7]
        dts, lpms = [0, 2, 3, 4, 5, 6, 8, 15], [0, 8, 10, 12, 14, 16, 20, 40]
        res['by_dt_fac'] = bands(pooled, 'dt', dts, True)
        res['by_lpm_fac'] = bands(pooled, 'lpm', lpms, True)
        res['steady']['by_dt_fac'] = bands(st, 'dt', dts, True)
        res['steady']['by_lpm_fac'] = bands(st, 'lpm', lpms, True)
        res['steady']['by_dt'] = bands(st, 'dt', dts)
        for sid in res['units']:
            su = [x for x in st if x['sid'] == sid]
            d_ = sorted(x['dt'] for x in su if x.get('dt') is not None)
            res['units'][sid]['steady_dt_p10_50_90'] = [round(d_[int(q * (len(d_) - 1))], 2) for q in (0.1, 0.5, 0.9)] if d_ else None
            res['units'][sid]['steady_by_dt_fac'] = bands(su, 'dt', dts, True)
        # within heat bands, so ΔT is not just a proxy for load
        res['steady']['by_dt_fac_heat2.5-5'] = bands([x for x in st if 2.5 <= x['heat'] < 5], 'dt', dts, True)
        res['high_heat_rows'] = {'rows': len(hi), 'steady': sum(1 for x in hi if x.get('steady')),
                                 'not_steady': sum(1 for x in hi if not x.get('steady'))}
        res['low_heat_classes_fac'] = bands(pooled, 'lowcls', [1, 2, 3, 4, 5, 6], True)
        doc[opt] = res
        print(opt, json.dumps({k: res['pooled'][k] for k in ('q15', 'day', 'q15_fac', 'day_fac')}), flush=True)
    doc['seconds'] = round(time.time() - t0, 1)
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'), indent=1)
    lines = [f'# {a.name}: {a.params} on {a.model}, OEM units {a.units}', '']
    for opt in [o for o in START_OPTS if o in doc]:
        lines += [f"{opt} ({START_OPTS[opt]}): pooled {json.dumps(doc[opt]['pooled'])}"] + \
                 [f"  unit {k}: {json.dumps(v)}" for k, v in doc[opt]['units'].items()]
    lines += [f"sanity unit {k}: {json.dumps(v)}" for k, v in doc.get('sanity', {}).items()]
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
