"""LightGBM for the plan: electric power from (heat, flow temperature, flow rate, weather), the link between the house /
water-loop model and the cost. The air is the weather archive (Open-Meteo), as in planning on forecasts.

Two targets:
  steady  1-minute steady space-heating rows (oem.steady_rows): the power of the running cycle;
  hourly  1-hour means over all minutes (start-up and on/off cycling included); hours with hot water, cooling, any
          negative heat (defrost / cooling, also in the 10 min before), or < 90 % covered left out. The defrost cost
          is a separate term of the plan model.
Trained on --train-units before --test-from; scored in-sample, on the hold-out after --test-from, and on every other
unit of --units (all its rows). Run through ml.py --power."""
import datetime as D
import json
import os
import statistics as S

from . import oem_data as oem
from . import core

CW = core.load_module('models.physics').CW   # kW per (l/min · K) (physics.yaml)

FEATS = ('q', 'flowT', 'lpm', 'out', 'rh', 'wind')


DEF_MIN_S = 120          # a defrost lasts at least 2 minutes ...
DEF_MIN_KWH = 0.05       # ... and takes at least 0.05 kWh back from the water


def hourly_rows(paths, interval: int = 60, cw: float = CW, keep_defrost: bool = False) -> list[dict]:
    """Hourly sums for the plan. keep_defrost: keep the hours with negative heat (defrosts; cooling hours stay out
    through the cooling flag); the heat is then the net heat, and 'defrosts' counts the negative-heat episodes."""
    raw = oem.load(paths)
    neg = [t for t, r in raw.items() if (r.get('heatpump_heat') or 0) < 0]    # defrost or cooling minutes
    bad = {h for t in neg for h in (t // 3600 * 3600, (t + 600) // 3600 * 3600)}   # their hour and, if within the last 10 min, the next
    hours: dict[int, list] = {}
    for t, r in raw.items():
        hours.setdefault(t // 3600 * 3600, []).append(r)
    out = []
    for h, rr in sorted(hours.items()):
        if h in bad and not keep_defrost:                    # no negative heat (defrost / cooling) in or just before the hour
            continue
        if len(rr) < 0.9 * 3600 / interval:                # ≥ 90 % of the hour covered
            continue
        if any((r.get('heatpump_dhw') or 0) > 0.01 or (r.get('heatpump_cooling') or 0) > 0.01 for r in rr):
            continue
        P = [r.get('heatpump_elec') for r in rr]; Q = [r.get('heatpump_heat') for r in rr]
        if any(x is None for x in P + Q):
            continue
        run = [r for r in rr if (r.get('heatpump_elec') or 0) > 200 and r.get('heatpump_flowT') is not None]
        on = [(r.get('heatpump_elec') or 0) > 200 for r in rr]
        starts = sum(1 for i in range(1, len(on)) if on[i] and not on[i - 1])
        ng = [(r.get('heatpump_heat') or 0) < 0 for r in rr]
        # a defrost: a negative-heat episode of >= DEF_MIN_S that takes back >= DEF_MIN_KWH (short blips are not counted)
        defrosts, q_neg, dmin, i = 0, 0.0, 0.0, 0
        while i < len(ng):
            if ng[i]:
                j = i
                while j < len(ng) and ng[j]:
                    j += 1
                e = -sum(rr[k].get('heatpump_heat') or 0 for k in range(i, j)) * interval / 3.6e6
                if (j - i) * interval >= DEF_MIN_S and e >= DEF_MIN_KWH:
                    defrosts += 1; q_neg += e; dmin += (j - i) * interval / 60
                i = j
            else:
                i += 1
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
                    'duty': len(run) / len(rr), 'starts': starts, 'defrosts': defrosts, 'q_neg_kwh': q_neg,
                    'defrost_min': dmin, 'near_defrost': h in bad})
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


def pooled(a, RF) -> None:
    """Pooled power models over all --units, trained before --test-from (default 2026-11-01), scored on the month from
    it (November 2026), per unit:
      A  pooled, the unit unknown to the model;
      B  pooled with the unit as a categorical feature (the unit was seen in training);
      C  leave one unit out (a new user's unit): as is, and with one local power scale factor (energy ratio) fitted on
         the unit's first 7 test days and scored on the rest of the month."""
    import lightgbm as lgb
    import numpy as np
    cut = D.datetime.fromisoformat(a.test_from).replace(tzinfo=D.timezone.utc).timestamp()
    end = cut + getattr(a, 'test_days', 30) * 86400
    units = [int(u) for u in a.units.split(',')]
    out = {'kind': 'lightgbm-power-pooled', 'features': FEATS, 'air': 'weather', 'units': units, 'test_from': a.test_from,
           'targets': {}}

    def rows_of(sid, kind):
        paths = oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline)
        if kind == 'hourly':
            return [r for r in hourly_rows(paths, a.interval, RF.CW) if r['lpm'] == r['lpm']]
        return [dict(r, out=r['wxT']) for r in oem.steady_rows(paths, RF.CW, interval=a.interval) if r.get('wxT') is not None]

    def fit(tr, kind, with_unit):
        X = np.array([[r[f] for f in FEATS] + ([float(r['unit'])] if with_unit else []) for r in tr])
        params = dict(objective='regression', learning_rate=0.03, num_leaves=31,
                      min_data_in_leaf=50 if kind == 'steady' else 20, bagging_fraction=0.8, bagging_freq=1,
                      seed=a.seed, verbose=-1)
        ds = lgb.Dataset(X, np.array([r['pel'] for r in tr]),
                         categorical_feature=[len(FEATS)] if with_unit else 'auto')
        m = lgb.train(params, ds, num_boost_round=600)
        return lambda rr: list(m.predict(np.array([[r[f] for f in FEATS] + ([float(r['unit'])] if with_unit else []) for r in rr])))

    for kind in ('steady', 'hourly'):
        data = {}
        for sid in units:
            rr = [dict(r, unit=sid) for r in rows_of(sid, kind)]
            if kind == 'steady' and getattr(a, 'cross', False):
                rr = rr[::max(1, len(rr) // 60000)]             # all history, ≤ 60000 rows per unit (both roles)
            elif kind == 'steady':                           # keep the pooled training balanced and fast: ≤ 40000 rows per unit
                tr_ = [r for r in rr if r['ts'] < cut]; te_ = [r for r in rr if cut <= r['ts'] < end]
                rr = tr_[::max(1, len(tr_) // 40000)] + te_
            data[sid] = rr
        if getattr(a, 'cross', False):                       # all history of the others → all history of the held-out unit
            train_all = [r for sid in units for r in data[sid]]
            test = {sid: list(data[sid]) for sid in units}
        else:
            train_all = [r for sid in units for r in data[sid] if r['ts'] < cut]
            test = {sid: [r for r in data[sid] if cut <= r['ts'] < end] for sid in units}
        res = {'train_rows': {str(s): sum(1 for r in data[s] if r['ts'] < cut) for s in units}, 'units': {}}
        print(f'{kind}: train rows per unit', res['train_rows'], '| test rows', {s: len(v) for s, v in test.items()}, flush=True)
        pa, pb = fit(train_all, kind, False), fit(train_all, kind, True)
        for sid in units:
            te = test[sid]
            if len(te) < 30:
                continue
            u = {'A_pooled': metrics(te, pa(te)), 'B_pooled_unit_id': metrics(te, pb(te))}
            others = [r for r in train_all if r['unit'] != sid]
            pc = fit(others, kind, False)
            u['C_leave_out'] = metrics(te, pc(te))
            d0 = min(int(r['ts'] // 86400) for r in te)
            cal = [r for r in te if int(r['ts'] // 86400) < d0 + 7]; rest = [r for r in te if int(r['ts'] // 86400) >= d0 + 7]
            if len(cal) >= 10 and len(rest) >= 10:
                k = sum(r['pel'] for r in cal) / sum(pc(cal))
                u['C_leave_out_scaled'] = dict(metrics(rest, [k * x for x in pc(rest)]), scale=round(k, 3))
                u['C_leave_out_same_rows'] = metrics(rest, pc(rest))
            pt = pc(te)
            r_ = [i for i, r in enumerate(te) if int(r['ts'] // 86400) >= d0 + 14]
            for nd in (7, 14):                               # robust local factor: the median ratio on the first nd days
                c_ = [i for i, r in enumerate(te) if int(r['ts'] // 86400) < d0 + nd]
                if len(c_) >= 10 and len(r_) >= 10:
                    km = S.median(te[i]['pel'] / pt[i] for i in c_ if pt[i] > 0)
                    u[f'C_median_{nd}d'] = dict(metrics([te[i] for i in r_], [km * pt[i] for i in r_]), scale=round(km, 3))
            if len(r_) >= 10:
                u['C_leave_out_last16d'] = metrics([te[i] for i in r_], [pt[i] for i in r_])
            res['units'][str(sid)] = u
            print(f'{kind} unit {sid}:', json.dumps({k: {x: v[x] for x in ('n', 'bias_pct', 'abs_pct', 'energy_pct', 'by_heat')}
                                                     | ({'scale': v['scale']} if 'scale' in v else {}) for k, v in u.items()}), flush=True)
        out['targets'][kind] = res
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    print('saved', a.name)
