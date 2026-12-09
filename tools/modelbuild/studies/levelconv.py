"""How a user's Unit heat factor behaves, simulated on public units with the integration's own rule
(custom_components/wp_optimizer/unit_factors.py, imported, not copied): each day one Daily value (the median over the
day's steady 5-minute periods of measured heat ÷ the fitted model's heat at the compressor speed), the factor the
median of the last 30 Daily values from 7 days on, within the guard. Steady 5-minute periods are built from the
1-minute data (no compressor frequency in the public data: it is inferred from the electricity with the model, as the
model build does; 'steady' = running all 5 minutes with the electricity within ±MAX_SPREAD of its mean), with the
series parameters fitted WITHOUT that unit where given (--loo unit:file,...). Reports, per unit: the first day the
factor is in use, its distance from the full-season factor, and the walk-forward error of the 5-minute power the plan's
way round (heat → power with the factor in use that day) and of the daily steady energy.

    python -m tools.modelbuild.studies.levelconv J --units 607,159,548,731 --interval 60 --name X --offline \
        --params tools/modelbuild/series_Y.json [--loo 607:tools/modelbuild/series_no607.json] --plan-from 2025-11-01 --plan-days 150
"""
from __future__ import annotations

import argparse
import datetime as D
import json
import os
import statistics as S
import time

from .. import core, oem_data as oem

WHY: dict = {}         # why 5-minute periods were dropped (counts per reason; reset per unit)
MAX_SPREAD = 0.15      # the 1-minute electricity may move ±15 % around the period mean (a frequency step is ~5-10 %)


MAX_SCORED = 3000      # 5-minute periods per unit scored the plan's way round (a frequency solve each)


def periods_5min(D_: dict, a: float, b: float, step_k: float, min_heat: float) -> list[dict]:
    """Steady 5-minute periods from 1-minute rows within [a, b)."""
    out, prev_flow = [], None
    t0 = int(a) - int(a) % 300
    for s in range(t0, int(b), 300):
        rr = [D_.get(s + 60 * k) for k in range(5)]
        if any(r is None for r in rr):
            prev_flow = None
            WHY['missing'] = WHY.get('missing', 0) + 1
            continue
        el = [r.get('heatpump_elec') for r in rr]
        if any(x is None or x < 200 for x in el):
            prev_flow = None
            WHY['elec<200'] = WHY.get('elec<200', 0) + 1
            continue
        m = S.mean(el)
        g = lambda k: [r.get(k) for r in rr]
        q, fT, rT = g('heatpump_heat'), g('heatpump_flowT'), g('heatpump_returnT')
        if any(x is None for x in q + fT + rT):
            prev_flow = None
            WHY['none_q_T'] = WHY.get('none_q_T', 0) + 1
            continue
        flow = S.mean(fT)
        pf, prev_flow = prev_flow, flow
        if max(el) > m * (1 + MAX_SPREAD) or min(el) < m * (1 - MAX_SPREAD) or min(q) < 0:
            WHY['spread_or_negq'] = WHY.get('spread_or_negq', 0) + 1
            continue
        if any((r.get('heatpump_dhw') or 0) > 0.01 for r in rr) or any((D_.get(s + k, {}).get('heatpump_heat') or 0) < 0
                                                                       for k in range(-900, 900, 60)):
            WHY['dhw_or_defrost'] = WHY.get('dhw_or_defrost', 0) + 1
            continue
        qm = S.mean(q) / 1000
        if pf is None or abs(flow - pf) > step_k or qm < min_heat:
            WHY['flowstep_or_lowheat'] = WHY.get('flowstep_or_lowheat', 0) + 1
            continue
        fr = [r.get('heatpump_flowrate') for r in rr]
        lpm = S.mean(fr) if all(x is not None for x in fr) else None
        if lpm is None or not 3 < lpm < 60:                  # no or implausible flow reading (159: none usable): from
            lpm = qm / (4.18 / 60 * max(0.5, flow - S.mean(rT)))   # the heat and ΔT, as oem.steady_rows
        air = [r.get('heatpump_outsideT') if r.get('heatpump_outsideT') is not None else r.get('wx_T') for r in rr]
        if any(x is None for x in air) or lpm < 5:
            WHY['air_or_lpm'] = WHY.get('air_or_lpm', 0) + 1
            continue
        WHY['kept'] = WHY.get('kept', 0) + 1
        out.append({'ts': s, 'q': qm, 'pel': m / 1000, 'flow': flow, 'lpm': lpm, 'out': S.mean(air),
                    'rh': rr[0].get('wx_rh') or 85.0})
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    ap.add_argument('--params', default='tools/modelbuild/series_Y.json')
    ap.add_argument('--loo', default='', help='unit:params file,... : this unit is scored with parameters fitted without it')
    ap.add_argument('--plan-from', default='2025-11-01')
    ap.add_argument('--plan-days', type=int, default=150)
    a, _ = ap.parse_known_args(argv)
    RF, FIT, HY, TAB = core.load()
    UF = core.load_module('unit_factors')                # the integration's rule
    C = {k: getattr(UF, k) for k in ('WINDOW_DAYS', 'MIN_DAYS', 'MIN_PERIODS_DAY', 'HEAT_GUARD', 'MAX_FLOW_STEP_K',
                                     'MIN_HEAT_KW', 'HZ_SEARCH_MAX')}
    base = RF.from_legacy(json.load(open(a.params))['params'])
    loo = {int(x.split(':')[0]): RF.from_legacy(json.load(open(x.split(':')[1]))['params']) for x in a.loo.split(',') if x}
    ta = D.datetime.fromisoformat(a.plan_from).replace(tzinfo=D.timezone.utc).timestamp()
    day_of = lambda ts: D.datetime.fromtimestamp(ts, D.timezone.utc).date().isoformat()
    doc = {'what': 'Unit heat factor, walk-forward (unit_factors.py rule)', 'constants': C, 'units': {}}
    for u in (int(x) for x in a.units.split(',') if x):
        t0 = time.time()
        p = {**RF.defaults(), **(loo.get(u) or base), '_newton': True}
        D_ = oem.load(oem.fetch(u, a.cache, interval=a.interval, offline=True))
        WHY.clear()
        per = periods_5min(D_, ta, ta + a.plan_days * 86400, C['MAX_FLOW_STEP_K'], C['MIN_HEAT_KW'])
        del D_
        hint = None
        for r in per:                                     # the frequency from the electricity, as the model build
            r['inlet'] = r['flow'] - r['q'] / (RF.CW * r['lpm'])
            hz = oem.infer_hz(RF, HY, p, dict(r, retT=r['inlet']), hint=hint)
            r['f'], hint = hz, hz if hz is not None else hint
        per = [r for r in per if r['f'] is not None]
        why = dict(WHY, hz_inferred=len(per))
        daily = UF.heat_daily(p, per, day_of, 'build')
        vals = [v[0] for v in daily.values() if v[0] is not None]
        if len(vals) < C['MIN_DAYS']:
            doc['units'][str(u)] = {'periods': len(per), 'days': len(vals), 'why': why}
            print(f'levelconv {u}: too few days ' + json.dumps(why), flush=True)
            continue
        final = S.median(vals)
        days = sorted(daily)
        factor_on = {d: UF.heat_factor(daily, d, 'build') for d in days}
        traj = [(d, f['value']) for d, f in factor_on.items() if f['in_use']]
        first = traj[0][0] if traj else None
        dev = [abs(v / final - 1) * 100 for _, v in traj]
        dev_daily = [abs(daily[d][0] / f - 1) * 100 for d, f in traj if daily[d][0] is not None]
        err5, errd = [], []
        scored = per[::max(1, len(per) // MAX_SCORED)]
        by_day: dict = {}
        for r in scored:                                  # the plan's way round with the factor in use that day
            f = factor_on.get(day_of(r['ts']), {})
            if not f.get('in_use'):
                continue
            m = UF.power_for_heat(p, r['q'], r['flow'], r['lpm'], r['out'], r['rh'], f['value'])
            if m:
                err5.append(100 * (m[0] - r['pel']) / r['pel'])
                acc = by_day.setdefault(day_of(r['ts']), [0.0, 0.0, 0])
                acc[0] += m[0]; acc[1] += r['pel']; acc[2] += 1
        errd = [100 * (v[0] - v[1]) / v[1] for v in by_day.values() if v[2] >= 12]
        q = lambda v, x: round(sorted(v)[int(x * (len(v) - 1))], 2) if v else None
        res = {'periods': len(per), 'days_with_value': len(vals), 'factor_full_season': round(final, 4),
               'first_day_in_use': first, 'factor_dev_from_season_pct': {'p50': q(dev, 0.5), 'p90': q(dev, 0.9)},
               'daily_value_vs_factor_pct': {'p50': q(dev_daily, 0.5), 'p90': q(dev_daily, 0.9)},
               'wf_5min_power': {'n': len(err5), 'abs_p50': q([abs(e) for e in err5], 0.5), 'bias_p50': q(err5, 0.5)},
               'wf_daily_steady_energy': {'n': len(errd), 'abs_p50': q([abs(e) for e in errd], 0.5),
                                          'abs_p90': q([abs(e) for e in errd], 0.9), 'bias_p50': q(errd, 0.5)},
               'params': 'loo' if u in loo else 'all', 'seconds': round(time.time() - t0), 'why': why}
        doc['units'][str(u)] = res
        print(f'levelconv {u}: ' + json.dumps(res), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)


if __name__ == '__main__':
    main()
