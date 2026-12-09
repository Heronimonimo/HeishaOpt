"""How a user's local calibration behaves, simulated on public units: the integration's series shadow
(custom_components/wp_optimizer/series_live.py) calibrates ONE power level from the recorder's steady 5-minute periods
of the last ~10 days, daily. Here the same rule runs day by day over each unit's own history (5-minute periods built
from the 1-minute data; no compressor frequency in the public data, so 'steady' = running all 5 minutes with the
electricity within ±MAX_SPREAD of its mean), with the series parameters fitted WITHOUT that unit where given
(--loo unit:file,...). Reports, per unit: the day the first level is available, the level's distance from the unit's
full-season level by day and by number of steady periods, and the walk-forward error of the 5-minute power and of the
daily steady energy.

    python -m tools.modelbuild.levelconv J --units 607,159,548,731 --interval 60 --name X --offline \
        --params tools/modelbuild/series_Y.json [--loo 607:tools/modelbuild/series_no607.json] --plan-from 2025-11-01 --plan-days 150
"""
from __future__ import annotations

import argparse
import ast
import datetime as D
import json
import os
import statistics as S
import time

from .. import core, oem_data as oem

WHY: dict = {}         # why 5-minute periods were dropped (counts per reason; reset per unit)
MAX_SPREAD = 0.15      # the 1-minute electricity may move ±15 % around the period mean (a frequency step is ~5-10 %)


def live_constants() -> dict:
    """MIN_ROWS, PRIOR_N, MAX_ROWS, MAX_FLOW_STEP_K, HZ_SEARCH_MAX, MIN_HEAT_KW from series_live.py (one source)."""
    src = open(os.path.join(core.PKG_DIR, 'series_live.py')).read()
    out = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant):
            out[node.targets[0].id] = node.value.value
    return out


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
    ap.add_argument('--window-days', type=float, default=10.0, help="the recorder's 5-minute statistics kept (days)")
    a, _ = ap.parse_known_args(argv)
    RF, FIT, HY, TAB = core.load()
    C = live_constants()
    hz_max = C.get('HZ_SEARCH_MAX', 100.0)
    base = RF.from_legacy(json.load(open(a.params))['params'])
    loo = {int(x.split(':')[0]): RF.from_legacy(json.load(open(x.split(':')[1]))['params']) for x in a.loo.split(',') if x}
    ta = D.datetime.fromisoformat(a.plan_from).replace(tzinfo=D.timezone.utc).timestamp()
    tb = ta + a.plan_days * 86400
    doc = {'what': 'local level calibration, walk-forward (series_live rule)', 'constants': C, 'units': {}}
    for u in (int(x) for x in a.units.split(',') if x):
        t0 = time.time()
        p = {**RF.defaults(), **(loo.get(u) or base), '_newton': True}
        D_ = oem.load(oem.fetch(u, a.cache, interval=a.interval, offline=True))
        WHY.clear()
        per = periods_5min(D_, ta, tb, C.get('MAX_FLOW_STEP_K', 1.0), C.get('MIN_HEAT_KW', 0.3))
        del D_
        for r in per:                                     # model power at level 1 (the level only scales it)
            ret = r['flow'] - r['q'] / (RF.CW * r['lpm'])
            try:
                hz = RF.hz_for_heat(p, r['q'], ret, r['lpm'], r['out'], r['rh'], hi=hz_max)
                r['m'] = RF.heating(p, hz, ret, r['lpm'], r['out'], r['rh'], None).power_kw + HY.pump_kw(r['lpm']) if hz else None
            except (ValueError, OverflowError, ZeroDivisionError):
                r['m'] = None
        n_all = len(per)
        per = [r for r in per if r.get('m')]
        why = dict(WHY, kept=n_all, model_solved=len(per))
        if len(per) < C['MIN_ROWS']:
            doc['units'][str(u)] = {'periods': len(per), 'why': why}
            print(f'levelconv {u}: too few periods ' + json.dumps(why), flush=True)
            continue
        final = S.median(r['pel'] / r['m'] for r in per)
        days = sorted({int((r['ts'] - ta) // 86400) for r in per})
        traj, err5, errd, first_day, by_n = [], [], [], None, {}
        cum = 0
        for d in range(int(a.plan_days)):
            ds = ta + d * 86400
            win = [r for r in per if ds - a.window_days * 86400 <= r['ts'] < ds]
            sample = win[::max(1, len(win) // C['MAX_ROWS'])]
            n = len(sample)
            today = [r for r in per if ds <= r['ts'] < ds + 86400]
            if n >= C['MIN_ROWS']:
                med = S.median(r['pel'] / r['m'] for r in sample)
                lev = (n * med + C['PRIOR_N']) / (n + C['PRIOR_N'])
                if first_day is None:
                    first_day = d
                traj.append((d, n, round(lev / final - 1, 4)))
                for r in today:
                    err5.append(100 * (lev * r['m'] - r['pel']) / r['pel'])
                if len(today) >= 12:
                    errd.append(100 * (lev * sum(r['m'] for r in today) - sum(r['pel'] for r in today)) / sum(r['pel'] for r in today))
            cum += len(today)
        # the level's distance from the full-season value against the number of steady periods behind it (from the start)
        per_sorted = sorted(per, key=lambda r: r['ts'])
        for k in (30, 60, 120, 240, 480, 960):
            if len(per_sorted) >= k:
                sm = per_sorted[:k]
                lev = (k * S.median(r['pel'] / r['m'] for r in sm) + C['PRIOR_N']) / (k + C['PRIOR_N'])
                by_n[k] = round(100 * (lev / final - 1), 2)
        dev = [abs(x[2]) * 100 for x in traj]
        res = {'periods': len(per), 'steady_h': round(len(per) / 12), 'heating_days': len(days),
               'level_full_season': round(final, 4), 'first_level_day': first_day,
               'level_dev_pct': {'p50': round(S.median(dev), 2), 'p90': round(sorted(dev)[int(0.9 * len(dev))], 2), 'max': round(max(dev), 2)} if dev else None,
               'level_dev_first_levels_pct': [round(x[2] * 100, 2) for x in traj[:10]],
               'level_dev_by_periods_from_start_pct': by_n,
               'wf_5min': {'n': len(err5), 'abs_p50': round(S.median(abs(e) for e in err5), 2), 'bias_p50': round(S.median(err5), 2)} if err5 else None,
               'wf_daily_steady_energy': {'n': len(errd), 'abs_p50': round(S.median(abs(e) for e in errd), 2),
                                          'abs_p90': round(sorted(abs(e) for e in errd)[int(0.9 * len(errd))], 2),
                                          'bias_p50': round(S.median(errd), 2)} if errd else None,
               'params': 'loo' if u in loo else 'all', 'seconds': round(time.time() - t0)}
        res['why'] = why
        doc['units'][str(u)] = res
        print(f'levelconv {u}: ' + json.dumps(res), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)


if __name__ == '__main__':
    main()
