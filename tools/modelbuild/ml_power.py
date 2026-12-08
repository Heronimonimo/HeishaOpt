"""LightGBM for the plan: electric power from (heat, flow temperature, flow rate, weather), the link between the house /
water-loop model and the cost. The air is the weather archive (Open-Meteo), as in planning on forecasts.

Two targets:
  steady  1-minute steady space-heating rows (oem.steady_rows): the power of the running cycle;
  hourly  1-hour means over all minutes (defrost, start-up and on/off cycling included; hours with hot water or
          cooling, or < 90 % of the hour covered, left out): the power a plan step really costs.
Trained on --train-units before --test-from; scored in-sample, on the hold-out after --test-from, and on every other
unit of --units (all its rows). Run through ml.py --power."""
import datetime as D
import json
import os
import statistics as S

from . import oem

FEATS = ('q', 'flowT', 'lpm', 'out', 'rh', 'wind')


def hourly_rows(paths, interval: int = 60, cw: float = 4.18 / 60) -> list[dict]:
    raw = oem.load(paths)
    hours: dict[int, list] = {}
    for t, r in raw.items():
        hours.setdefault(t // 3600 * 3600, []).append(r)
    out = []
    for h, rr in sorted(hours.items()):
        if len(rr) < 0.9 * 3600 / interval:                # ≥ 90 % of the hour covered
            continue
        if any((r.get('heatpump_dhw') or 0) > 0.01 or (r.get('heatpump_cooling') or 0) > 0.01 for r in rr):
            continue
        P = [r.get('heatpump_elec') for r in rr]; Q = [r.get('heatpump_heat') for r in rr]
        if any(x is None for x in P + Q):
            continue
        run = [r for r in rr if (r.get('heatpump_elec') or 0) > 200 and r.get('heatpump_flowT') is not None]
        wx = [r for r in rr if r.get('wx_T') is not None]
        if not run or not wx:
            continue
        q = S.fmean(Q) / 1000
        if q < 0.2:
            continue
        lp = [r['heatpump_flowrate'] for r in run if r.get('heatpump_flowrate') is not None and 3 < r['heatpump_flowrate'] < 60]
        if not lp:                                           # no flow sensor: the flow from heat / ΔT while running
            lp = [r['heatpump_heat'] / 1000 / (cw * (r['heatpump_flowT'] - r['heatpump_returnT'])) for r in run
                  if r.get('heatpump_returnT') is not None and (r.get('heatpump_heat') or 0) > 300
                  and r['heatpump_flowT'] - r['heatpump_returnT'] > 0.5]
        out.append({'ts': h, 'pel': S.fmean(P) / 1000, 'q': q,
                    'flowT': S.fmean(r['heatpump_flowT'] for r in run),           # the flow temperature while running
                    'lpm': S.fmean(lp) if lp else float('nan'),
                    'out': S.fmean(r['wx_T'] for r in wx), 'rh': S.fmean(r.get('wx_rh') or 85.0 for r in wx),
                    'wind': S.fmean(r.get('wx_wind') if r.get('wx_wind') is not None else 3.0 for r in wx),
                    'duty': len(run) / len(rr)})
    return out


def metrics(rows, pred):
    e = [100 * (p - r['pel']) / r['pel'] for r, p in zip(rows, pred)]        # + : the model predicts more power
    bins = {}
    for r, x in zip(rows, e):
        bins.setdefault('<1.5kW' if r['q'] < 1.5 else '1.5-3kW' if r['q'] < 3 else '>3kW', []).append(x)
    tot = sum(r['pel'] for r in rows)
    return {'n': len(e), 'bias_pct': round(S.median(e), 2), 'abs_pct': round(S.median(abs(x) for x in e), 2),
            'energy_pct': round(100 * (sum(pred) - tot) / tot, 2),               # the error on the summed energy
            'rmse_kw': round(S.fmean((p - r['pel']) ** 2 for r, p in zip(rows, pred)) ** 0.5, 4),
            'by_heat': {k: round(S.median(v), 2) for k, v in sorted(bins.items())}}


def main(a, RF) -> None:
    import lightgbm as lgb
    import numpy as np
    cut = D.datetime.fromisoformat(a.test_from).replace(tzinfo=D.timezone.utc).timestamp()
    trn = [int(u) for u in (a.train_units or '607').split(',')]
    units = [int(u) for u in a.units.split(',')]
    out = {'kind': 'lightgbm-power', 'features': FEATS, 'air': 'weather', 'train_units': trn, 'test_from': a.test_from,
           'targets': {}}

    def rows_of(sid, kind):
        paths = oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline)
        if kind == 'hourly':
            return [r for r in hourly_rows(paths, a.interval, RF.CW) if r['lpm'] == r['lpm']]
        return [dict(r, out=r['wxT']) for r in oem.steady_rows(paths, RF.CW, interval=a.interval) if r.get('wxT') is not None]

    X = lambda rr: np.array([[r[f] for f in FEATS] for r in rr])
    for kind in ('steady', 'hourly'):
        data = {sid: rows_of(sid, kind) for sid in units}
        tr = [r for sid in trn for r in data[sid] if r['ts'] < cut]
        params = dict(objective='regression', learning_rate=0.03, num_leaves=31,
                      min_data_in_leaf=50 if kind == 'steady' else 20, bagging_fraction=0.8, bagging_freq=1,
                      seed=a.seed, verbose=-1)
        m = lgb.train(params, lgb.Dataset(X(tr), np.array([r['pel'] for r in tr])), num_boost_round=600)
        res = {'train_rows': len(tr), 'importance': dict(zip(FEATS, map(int, m.feature_importance(importance_type='gain')))),
               'units': {}}
        print(f'{kind}: trained on {trn}, {len(tr)} rows before {a.test_from}', flush=True)
        for sid in units:
            rr = data[sid]
            parts = ({'in_sample': [r for r in rr if r['ts'] < cut], 'hold_out': [r for r in rr if r['ts'] >= cut]}
                     if sid in trn else {'all': rr})
            res['units'][str(sid)] = {}
            for pname, sub in parts.items():
                if len(sub) < 50:
                    continue
                if kind == 'steady':
                    sub = sub[::max(1, len(sub) // 30000)]
                mt = metrics(sub, list(m.predict(X(sub))))
                mt['ranges'] = {f: [round(min(r[f] for r in sub), 1), round(max(r[f] for r in sub), 1)] for f in FEATS}
                res['units'][str(sid)][pname] = mt
                print(f'{kind} unit {sid} {pname}:', json.dumps({k: v for k, v in mt.items() if k != 'ranges'}), flush=True)
        out['targets'][kind] = res
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    print('saved', a.name)
