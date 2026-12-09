"""Data check of candidate public systems before a series is built: per unit, which feeds exist and how much usable
steady space heating there is, and some model-free sanity numbers (heat meter vs flow·ΔT, min/max load, starts,
defrosts, hot water). Aggregates only: no rows are written.

    python -m tools.modelbuild.probe <series> --units 375,644 --interval 300 --name X --offline
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as S
import time

from .. import oem_data as oem

CW = 4.18 / 60.0
FEEDS = ('heatpump_elec', 'heatpump_heat', 'heatpump_flowT', 'heatpump_returnT', 'heatpump_flowrate',
         'heatpump_outsideT', 'heatpump_dhw', 'wx_T')


def _pct(v, q):
    v = sorted(v)
    return round(v[min(len(v) - 1, int(q * len(v)))], 3) if v else None


def idle_loss(D: dict, ts: list, interval: int) -> dict:
    """Monobloc or refrigerant split: with the pump moving water and the compressor off (>= 15 min after a stop, no hot
    water), the metered heat against (mean water - outdoor air). In a monobloc the water runs through the outdoor
    unit and loses heat there (the J: ~12 W/K fitted), so the slope is clearly negative; in a split the water stays
    indoors (slope ~0). Independent of where the meter sits: its two sensors always bracket the heat pump."""
    xs, ys, last_on = [], [], None
    for t in ts:
        r = D[t]
        if (r.get('heatpump_elec') or 0) > 200:
            last_on = t
            continue
        fr, q, fT, rT = r.get('heatpump_flowrate'), r.get('heatpump_heat'), r.get('heatpump_flowT'), r.get('heatpump_returnT')
        air = r.get('wx_T') if r.get('wx_T') is not None else r.get('heatpump_outsideT')
        if None in (fr, q, fT, rT, air) or fr < 5 or (r.get('heatpump_elec') or 0) > 150 or (r.get('heatpump_dhw') or 0) > 0.01:
            continue
        if last_on is None or t - last_on < 900:
            continue
        xs.append(0.5 * (fT + rT) - air)
        ys.append(q)
    n = len(xs)
    out = {'idle_h': round(n * interval / 3600, 1)}
    if n < 24 or max(xs) - min(xs) < 6:
        out['verdict'] = 'not decidable (too little idle circulation)'
        return out
    mx, my = S.fmean(xs), S.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    bins = {}
    for x, y in zip(xs, ys):
        bins.setdefault(f'{int(x // 5) * 5}-{int(x // 5) * 5 + 5}K', []).append(y)
    out.update({'zero_share': round(sum(1 for y in ys if abs(y) < 1) / n, 2),   # a meter that does not integrate small ΔT reads 0
                'slope_w_per_k': round(b, 1), 'intercept_w': round(a, 1), 'mean_dT_k': round(mx, 1), 'mean_heat_w': round(my, 1),
                'heat_w_by_dT': {k: [round(S.median(v)), len(v)] for k, v in sorted(bins.items()) if len(v) >= 6},
                'verdict': 'monobloc (water through the outdoor unit)' if b <= -6 else
                           ('meter reads ~0 at small ΔT: not decidable' if sum(1 for y in ys if abs(y) < 1) > 0.5 * n
                            else 'refrigerant split? (no outdoor loss)') if abs(b) < 3 else 'unclear'})
    return out


def unit_probe(sid: int, cache: str, interval: int) -> dict:
    paths = oem.fetch(sid, cache, interval=interval, offline=True)
    D = oem.load(paths)
    n = len(D)
    res = {'months': len(paths), 'rows': n}
    if not n:
        return res
    res['feed_share'] = {f.replace('heatpump_', ''): round(sum(1 for r in D.values() if r.get(f) is not None) / n, 3) for f in FEEDS}
    ts = sorted(D)
    by_month = {}
    on_prev, starts, run_h, dhw_h, defrosts, neg_prev = False, 0, 0.0, 0.0, 0, False
    for t in ts:
        r = D[t]
        on = (r.get('heatpump_elec') or 0) > 200
        if on and not on_prev:
            starts += 1
        on_prev = on
        if on:
            run_h += interval / 3600
            if (r.get('heatpump_dhw') or 0) > 0.01:
                dhw_h += interval / 3600
        neg = (r.get('heatpump_heat') or 0) < -50
        if neg and not neg_prev:
            defrosts += 1
        neg_prev = neg
        mk = time.strftime('%Y-%m', time.gmtime(t))
        m = by_month.setdefault(mk, [0, 0.0, 0.0])
        m[0] += 1
        m[1] += max(0.0, r.get('heatpump_elec') or 0) * interval / 3.6e6
        m[2] += (r.get('heatpump_heat') or 0) * interval / 3.6e6
    days = (ts[-1] - ts[0]) / 86400 or 1
    res.update({'run_h': round(run_h), 'starts_per_run_h': round(starts / max(1, run_h), 2), 'dhw_share_run': round(dhw_h / max(1, run_h), 3),
                'defrost_episodes_per_run_h': round(defrosts / max(1, run_h), 3), 'span_days': round(days),
                'monthly_cop': {k: (round(v[2] / v[1], 2) if v[1] > 5 else None, round(v[1])) for k, v in sorted(by_month.items())}})
    try:
        res['idle_loss'] = idle_loss(D, ts, interval)
    except Exception as e:                                 # a diagnostic: never fail the probe for it
        res['idle_loss'] = {'error': repr(e)}
    st = oem.steady_rows(paths, CW, interval=interval)
    res['steady_rows'] = len(st)
    if st:
        res['steady_h'] = round(len(st) * interval / 3600)
        bands = {}
        for r in st:
            b = '<0' if r['out'] < 0 else '0-5' if r['out'] < 5 else '5-10' if r['out'] < 10 else '>=10'
            bands[b] = bands.get(b, 0) + 1
        res['steady_by_air'] = bands
        q = [r['q'] for r in st]
        pel = [r['pel'] for r in st]
        res['steady_heat_kw'] = {'p02': _pct(q, 0.02), 'p10': _pct(q, 0.10), 'p50': _pct(q, 0.5), 'p98': _pct(q, 0.98)}
        res['steady_elec_kw'] = {'p02': _pct(pel, 0.02), 'p50': _pct(pel, 0.5), 'p98': _pct(pel, 0.98)}
        res['steady_cop_p50'] = round(S.median(r['q'] / r['pel'] for r in st), 2)
        res['flowT_p50'] = round(S.median(r['flowT'] for r in st), 1)
        res['lpm_p50'] = round(S.median(r['lpm'] for r in st), 1)
        with_fr = [r for r in st if D[r['ts']].get('heatpump_flowrate') is not None and r['flowT'] - r['retT'] > 2]
        if with_fr:   # heat meter's heat vs its own flow·ΔT (both from the meter: consistency, not accuracy)
            res['heat_vs_flow_dT'] = round(S.median(r['q'] / (CW * D[r['ts']]['heatpump_flowrate'] * (r['flowT'] - r['retT'])) for r in with_fr), 3)
        mild = [r['q'] for r in st if r['out'] >= 7]
        if mild:
            res['min_heat_mild_p05'] = _pct(mild, 0.05)
        cold = [r['q'] for r in st if r['out'] < 0]
        if cold:
            res['max_heat_cold_p98'] = _pct(cold, 0.98)
        ox = [r['out'] - r['wxT'] for r in st if r.get('wxT') is not None and D[r['ts']].get('heatpump_outsideT') is not None]
        if ox:
            res['outside_sensor_minus_weather_p50'] = round(S.median(ox), 2)
    return res


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=300)
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    a, _ = ap.parse_known_args(argv)
    systems = {s['id']: s for s in oem.system_list(a.cache)}
    doc = {'what': 'data probe', 'interval': a.interval, 'units': {}}
    for u in (int(x) for x in a.units.split(',') if x):
        s = systems.get(u, {})
        meta = {k: s.get(k) for k in ('hp_model', 'hp_output', 'refrigerant', 'heat_meter', 'electric_meter', 'mid_metering', 'data_flag')}
        try:
            r = unit_probe(u, a.cache, a.interval)
        except Exception as e:
            r = {'error': repr(e)}
        doc['units'][str(u)] = {'meta': meta, **r}
        print(f'probe {u}: ' + json.dumps(doc['units'][str(u)]), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)


if __name__ == '__main__':
    main()
