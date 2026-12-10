"""Validate a table-only fit (studies/simple_v9d.py parameters) on public OEM units: the electricity predicted from the
measured heat, as HeishaOpt's plan uses the model. No fitting on the OEM data: this is the Silver check of the support
levels (table fit + OEM-data validation).

Per unit (1-minute heatpumpmonitor.org data, the heating months, CC BY 4.0), in 5-minute rows:
  running     heat > 50 W or electricity > 200 W; predicted = simple_v9d.power(params, heat, air, flow temperature,
              humidity) + the pump (P_TO − P_SB); heat = the row's net metered heat (defrosts included, as the model's
              defrost loss is an average), at least 0.3 kW
  off         P_TO when the flow meter sees flow (≥ 3 l/min), else P_SB (KEYMARK 4130: 44 / 10 W)
  excluded    rows of hot water or cooling (and their whole 15-min window / day)
Air temperature: the unit's own outdoor sensor where published, else the weather archive (wx_T); humidity from the
weather archive (85 % without). Scores: 15-min windows (≥ 0.02 kWh) and days (≥ 250 of 288 rows): MAPE and total
energy bias, per unit and pooled; the energy bias of running rows by air band, heat band and water band; per month.
Aggregates only.

    python -m tools.modelbuild.studies.validate_oem J --units 159,548,607,731 --interval 60 --offline \
        --params tools/modelbuild/studies/simple_params/sv9p_J.json --model MDC07J3E5 --name J_validate
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics as S
import time
from collections import defaultdict

from .. import oem_data as oem
from . import simple_v9d as SV9

P_SB, P_TO, PUMP_LPM, ON_W = 0.010, 0.044, 3.0, 200.0
CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache')


def rows5(raw: dict) -> list[dict]:
    """1-minute samples → 5-minute rows (means; kW, °C, l/min); a row needs ≥ 4 of its 5 minutes."""
    by = defaultdict(list)
    for t, r in raw.items():
        by[int(t) // 300 * 300].append(r)
    out = []
    for t0 in sorted(by):
        rr = by[t0]
        if len(rr) < 4:
            continue
        def mean(k, scale=1.0):
            v = [r[k] for r in rr if r.get(k) is not None]
            return sum(v) / len(v) * scale if v else None
        x = {'ts': t0, 'elec': mean('heatpump_elec', 1e-3), 'heat': mean('heatpump_heat', 1e-3),
             'flow': mean('heatpump_flowT'), 'ret': mean('heatpump_returnT'), 'lpm': mean('heatpump_flowrate'),
             'air': mean('heatpump_outsideT'), 'wx': mean('wx_T'), 'rh': mean('wx_rh'),
             'excl': any((r.get('heatpump_dhw') or 0) > 0.01 or (r.get('heatpump_cooling') or 0) > 0.01 for r in rr)}
        x['air_unit'] = x['air'] is not None
        if x['air'] is None:
            x['air'] = x['wx']
        out.append(x)
    return out


def predict(par, rows, model):
    n_bad = 0
    for x in rows:
        if x['elec'] is None or x['heat'] is None or x['air'] is None:
            x['skip'] = True
            continue
        x['run'] = x['heat'] > 0.05 or x['elec'] * 1000 > ON_W
        if x['excl']:
            continue
        if x['run']:
            if x['flow'] is None:
                x['skip'] = True
                continue
            rh = x['rh'] if x['rh'] is not None else 85.0
            rh = rh / 100.0 if rh > 1.5 else rh
            try:
                p, f, te = SV9.power(par, max(0.3, x['heat']), x['air'], x['flow'], rh, 5.0, model=model)
            except (ValueError, ZeroDivisionError, OverflowError):
                p = None
            if p is None or not p > 0:
                n_bad += 1
                x['skip'] = True
                continue
            x['pred'], x['hz'] = p + (P_TO - P_SB), f
        else:
            x['pred'] = P_TO if (x['lpm'] or 0) >= PUMP_LPM else P_SB
    return n_bad


def windows(rows, key, min_rows):
    g = defaultdict(list)
    for x in rows:
        g[key(x['ts'])].append(x)
    out = []
    for k, rs in g.items():
        if len(rs) < min_rows or any(x.get('excl') or x.get('skip') for x in rs):
            continue
        out.append((sum(x['elec'] for x in rs) / 12, sum(x['pred'] for x in rs) / 12))
    return out


def score(out, thr):
    on = [o for o in out if o[0] >= thr]
    if not on:
        return None
    return {'n': len(on), 'mape': round(100 * S.mean(abs(p / m - 1) for m, p in on), 2),
            'bias': round(100 * (sum(p for _, p in out) / sum(m for m, _ in out) - 1), 2)}


def bands(rows, key, edges):
    run = [x for x in rows if x.get('run') and 'pred' in x and not x.get('excl') and x['elec'] > 0.05]
    res = {}
    for lo, hi in zip(edges, edges[1:]):
        b = [x for x in run if x.get(key) is not None and lo <= x[key] < hi]
        if len(b) >= 30:
            res[f'{lo:g}..{hi:g}'] = {'n': len(b), 'bias': round(100 * (sum(x['pred'] for x in b) / sum(x['elec'] for x in b) - 1), 1)}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--name', required=True)
    ap.add_argument('--offline', action='store_true')
    ap.add_argument('--params', required=True)
    ap.add_argument('--model', default='MDC07J3E5')
    a, _ = ap.parse_known_args()
    t0 = time.time()
    pdoc = json.load(open(a.params))
    par = pdoc['params']
    if isinstance(par.get('cv_range'), list):
        par['cv_range'] = tuple(par['cv_range'])
    q15 = lambda ts: ts // 900
    day = lambda ts: time.strftime('%Y-%m-%d', time.gmtime(ts))
    month = lambda ts: time.strftime('%Y-%m', time.gmtime(ts))
    doc = {'study': 'validate_oem', 'params_file': a.params, 'model': a.model, 'units': {}, 'pooled': {}}
    pooled = []
    for sid in [int(u) for u in a.units.split(',')]:
        paths = oem.fetch(sid, CACHE, interval=a.interval, offline=a.offline)
        rows = rows5(oem.load(paths))
        bad = predict(par, rows, a.model)
        ok = [x for x in rows if not x.get('skip')]
        offm = [x['elec'] for x in ok if not x.get('run') and not x['excl']]
        u = {'rows': len(rows), 'running': sum(1 for x in ok if x.get('run') and not x['excl']),
             'unsolved': bad, 'air_from_unit_pct': round(100 * sum(1 for x in rows if x.get('air_unit')) / max(1, len(rows)), 1),
             'off_median_w': round(1000 * S.median(offm)) if offm else None,
             'q15': score(windows(ok, q15, 3), 0.02), 'day': score(windows(ok, day, 250), 0.5),
             'by_air': bands(ok, 'air', [-15, -7, -2, 2, 5, 8, 12, 20]),
             'by_heat': bands(ok, 'heat', [0, 1.5, 2.5, 3.5, 5, 7, 12]),
             'by_water': bands(ok, 'flow', [20, 30, 35, 40, 45, 55]),
             'by_hz': bands(ok, 'hz', [0, 22, 30, 40, 55, 90]),
             'by_month': {m: score(windows([x for x in ok if month(x['ts']) == m], day, 250), 0.5)
                          for m in sorted({month(x['ts']) for x in ok})}}
        doc['units'][sid] = u
        pooled += [dict(x, sid=sid) for x in ok]
        print(sid, json.dumps({k: u[k] for k in ('rows', 'running', 'unsolved', 'air_from_unit_pct', 'off_median_w', 'q15', 'day')}), flush=True)
    kq = lambda ts: ts // 900
    g15 = []; gd = []
    for sid in doc['units']:
        rs = [x for x in pooled if x['sid'] == sid]
        g15 += windows(rs, kq, 3); gd += windows(rs, day, 250)
    doc['pooled'] = {'q15': score(g15, 0.02), 'day': score(gd, 0.5), 'by_air': bands(pooled, 'air', [-15, -7, -2, 2, 5, 8, 12, 20]),
                     'by_heat': bands(pooled, 'heat', [0, 1.5, 2.5, 3.5, 5, 7, 12]), 'by_water': bands(pooled, 'flow', [20, 30, 35, 40, 45, 55]),
                     'by_hz': bands(pooled, 'hz', [0, 22, 30, 40, 55, 90])}
    doc['seconds'] = round(time.time() - t0, 1)
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'), indent=1)
    lines = [f'# {a.name}: {a.params} on {a.model}, OEM units {a.units}', '',
             f"pooled: {json.dumps(doc['pooled'])}"] + [f'unit {k}: {json.dumps(v)}' for k, v in doc['units'].items()]
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
