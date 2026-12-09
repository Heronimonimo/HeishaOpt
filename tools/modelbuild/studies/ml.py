"""A data-driven comparison for the physics model: LightGBM on the same public 1-minute rows and the same inputs
(measured electricity, return temperature, flow, outdoor temperature and humidity; never the flow temperature, which
with the flow gives the heat directly). Trained before --test-from, scored from it, with the same metrics as
stage2's validation. Also a learning curve: the first N heating days of the training period.

python -m tools.modelbuild.ml J --units 607 --interval 60 --offline --test-from 2025-07-01 --name J_ml_607"""
import argparse
import datetime as D
import json
import os
import statistics as S
import time

from .. import core, oem_data as oem

FEATS = ('pel', 'retT', 'lpm', 'out', 'rh', 'wind', 'wxT')   # wxT: the weather station's air (the unit's own sensor is 'out')


def _lstsq3(rows):
    """Least squares y ~ 1 + a + b for rows (y, a, b): (coef a, coef b)."""
    import numpy as np
    A = np.array([[1.0, a, b] for _, a, b in rows]); y = np.array([r[0] for r in rows])
    c = np.linalg.lstsq(A, y, rcond=None)[0]
    return round(float(c[1]), 3), round(float(c[2]), 3)


def metrics(rows, pred):
    e = [100 * (r['q'] - q) / r['q'] for r, q in zip(rows, pred)]
    pb = {}
    for r, x in zip(rows, e):
        pb.setdefault('<0.6kW' if r['pel'] < 0.6 else '0.6-1.2kW' if r['pel'] < 1.2 else '>1.2kW', []).append(x)
    return {'n': len(e), 'bias_pct': round(S.median(e), 2), 'mean_pct': round(S.fmean(e), 2),
            'abs_pct': round(S.median(abs(x) for x in e), 2),
            'rmse_kw': round((S.fmean((r['q'] - q) ** 2 for r, q in zip(rows, pred))) ** 0.5, 4),
            'pct_per_kW_and_K_return': _lstsq3([(x, r['pel'], r['retT']) for r, x in zip(rows, e)]),
            'pct_per_kW_and_invdT': _lstsq3([(x, r['pel'], 1 / max(0.5, r['flowT'] - r['retT'])) for r, x in zip(rows, e)]),
            'by_power': {k: round(S.median(v), 2) for k, v in sorted(pb.items())}}


def train(tr, target, seed):
    """LightGBM (native API, no scikit-learn): returns a predictor with .predict(X) and .importance()."""
    import lightgbm as lgb
    import numpy as np
    X = np.array([[r[f] for f in FEATS] for r in tr]); y = np.array([target(r) for r in tr])
    params = dict(objective='regression', learning_rate=0.03, num_leaves=31, min_data_in_leaf=50,
                  bagging_fraction=0.8, bagging_freq=1, seed=seed, verbose=-1)
    return lgb.train(params, lgb.Dataset(X, y), num_boost_round=600)


def _physics(RF, HY, a):
    if not a.physics:
        return None
    with open(a.physics) as f:
        doc = json.load(f)
    pp = {**RF.defaults(), **RF.from_legacy(doc['params'])}
    if doc.get('newton'):                                   # the converged solver travels with the parameters
        pp['_newton'] = True
    def phys(rr):
        res, hint = [], None
        for r in rr:
            hz = oem.infer_hz(RF, HY, pp, r, hint=hint); hint = hz if hz is not None else hint
            res.append(None if hz is None else RF.heating(pp, hz, r['retT'], r['lpm'], r['out'], r['rh'], None).heat_kw
                       + pp.get('delta_t_sensor_offset_k', 0.0) * r['lpm'] * RF.CW)
        return res
    return phys


def transfer(a, RF, HY, out):
    """Train LightGBM on the --train-units, score it (and the physics) on each other unit."""
    import numpy as np
    load = lambda sid: oem.steady_rows(oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline), RF.CW, interval=a.interval)
    trn = [int(u) for u in a.train_units.split(',')]
    tr = [r for sid in trn for r in load(sid)]
    phys = _physics(RF, HY, a)
    models = {k: train(tr, tgt, a.seed) for k, tgt in (('heat', lambda r: r['q']), ('cop', lambda r: r['q'] / r['pel']))}
    print(f'trained on {trn}: {len(tr)} rows', flush=True)
    out['transfer'] = {'train_units': trn, 'units': {}}
    for sid in (int(u) for u in a.units.split(',')):
        if sid in trn:
            continue
        te = load(sid)
        te = te[::max(1, len(te) // 20000)]                 # at most ~20000 rows per unit
        X = np.array([[r[f] for f in FEATS] for r in te])
        res = {'heat': metrics(te, list(models['heat'].predict(X))),
               'cop': metrics(te, [y * r['pel'] for r, y in zip(te, models['cop'].predict(X))])}
        if phys:
            pr = phys(te)
            keep = [i for i, v in enumerate(pr) if v is not None]
            sub = [te[i] for i in keep]
            res['physics'] = metrics(sub, [pr[i] for i in keep])
            res['heat_same_rows'] = metrics(sub, [list(models['heat'].predict(X[keep]))[j] for j in range(len(keep))])
        res['ranges'] = {f: [round(min(r[f] for r in te), 2), round(max(r[f] for r in te), 2)] for f in FEATS}
        out['transfer']['units'][str(sid)] = res
        print(f'unit {sid}:', json.dumps({k: (v if k == 'ranges' else {x: v[x] for x in ('n', 'bias_pct', 'abs_pct', 'by_power')}) for k, v in res.items()}), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    print('saved', a.name)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--offline', action='store_true')
    ap.add_argument('--test-from', default='2025-07-01')
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--name', required=True)
    ap.add_argument('--air', default='sensor', choices=('sensor', 'weather'))
    ap.add_argument('--train-units', default='', help='transfer test: train on these units (all their rows), score on '
                    'every other unit of --units (each in full), next to the physics of --physics')
    ap.add_argument('--power', action='store_true', help='the plan model: power from heat, flow temperature, flow and '
                    'the weather archive (ml_power.py)')
    ap.add_argument('--stable', type=float, default=None, help='as stage2 --stable')
    ap.add_argument('--min-air', type=float, default=None, help='°C: steady rows only at or above this Open-Meteo air')
    ap.add_argument('--diag', action='store_true', help='model-free diagnostics per unit (diag.py)')
    ap.add_argument('--plan-only', default='', help='params file: only the plan-mode evaluation (physplan) of --units, '
                    'from --plan-from for --plan-days; the level factor kf:u<id> from the file when present')
    ap.add_argument('--plan-from', default='2026-11-01')
    ap.add_argument('--plan-days', type=int, default=30)
    ap.add_argument('--q15', default='', help='params file: the 15-minute plan-step evaluation with start (off time) and '
                    'defrost costs (q15.py); uses --plan-from / --plan-days')
    ap.add_argument('--maxhz', default='', help='params file: the maximum frequency per outdoor temperature from the '
                    'manual tables and the OEM upper envelope (maxhz.py)')
    ap.add_argument('--hzscan', default='', help='params file: which single parameter matches both power and the '
                    '19-20 Hz minimum (hzscan.py)')
    ap.add_argument('--diag607', default='', help='params file: is --ref really different or only run differently? '
                    '(diag607.py: measured / model power by condition, regression, nearest-neighbour matching)')
    ap.add_argument('--confound', action='store_true', help='with --diag: microclimate offsets and the matched COP ratio '
                    'with ΔT matched / air corrected / per month / night only')
    ap.add_argument('--minload', default='', help='with --diag: also the minimum-load comparison, with this params file '
                    '(the model heat at 20 Hz next to the observed minimum)')
    ap.add_argument('--ref', default='', help='with --diag: the reference unit for the matched-bin COP ratios')
    ap.add_argument('--cross', action='store_true', help='with --pool: no time split: all history of the other units → '
                    'all history of the held-out unit (A and B are then in-sample)')
    ap.add_argument('--test-days', type=int, default=30, help='with --pool: the test window from --test-from (days)')
    ap.add_argument('--pool', action='store_true', help='with --power: pooled over --units, scored on the month from '
                    '--test-from (A pooled, B + unit id, C leave one unit out, as is and with a local scale factor)')
    ap.add_argument('--physics', default='', help='models/<file>.json (a stage 2 result): also a hybrid, LightGBM on the '
                    'physics residual, and the physics alone on the same test rows')
    a, _ = ap.parse_known_args(argv)                         # the workflow passes stage2's options too
    oem.STABLE_K = a.stable
    oem.MIN_AIR = a.min_air
    import numpy as np
    RF, _FIT, HY, _TAB = core.load()
    cut = D.datetime.fromisoformat(a.test_from).replace(tzinfo=D.timezone.utc).timestamp()
    if a.q15:
        from . import q15
        return q15.main(a, RF)
    if a.maxhz:
        from . import maxhz
        return maxhz.main(a, RF)
    if a.plan_only:
        import json as _j
        from .. import core as _c, physplan
        RF_, _F, HY, _T = _c.load()
        with open(a.plan_only) as f:
            doc = _j.load(f)
        p = {**RF_.defaults(), **RF_.from_legacy(doc['params'])}
        if doc.get('newton'):                                   # the converged solver travels with the parameters
            p['_newton'] = True
        out = {}
        for u in a.units.split(','):
            lv = doc.get('levels', {})
            kfu = lv.get(f'unit_heat_factor:u{u}') or ((1.0 / lv[f'kf:u{u}']) if lv.get(f'kf:u{u}') else None)
            r = physplan.evaluate(RF_, HY, p, int(u), a, kfu)
            out[u] = r
            print(f'plan {u} (kf {kfu}, 0 s): {_j.dumps(r)}', flush=True)
        import os as _o
        _o.makedirs('models', exist_ok=True)
        with open(_o.path.join('models', a.name + '.json'), 'w') as f:
            _j.dump(out, f, indent=1)
        return
    if a.hzscan:
        from . import hzscan
        return hzscan.main(a, RF)
    if a.diag607:
        from . import diag607
        return diag607.main(a, RF)
    if a.diag:
        from . import diag
        return diag.main(a, RF)
    if a.power:
        from .. import ml_power
        return (ml_power.pooled if a.pool else ml_power.main)(a, RF)
    out = {'series': a.series, 'kind': 'lightgbm', 'features': FEATS, 'test_from': a.test_from, 'units': {}}
    if a.train_units:
        return transfer(a, RF, HY, out)
    for sid in (int(u) for u in a.units.split(',')):
        rows = oem.steady_rows(oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline), RF.CW, interval=a.interval)
        if a.air == 'weather':                               # the weather archive's air instead of the unit's sensor
            rows = [dict(r, out=r['wxT']) for r in rows if r.get('wxT') is not None]
        tr = [r for r in rows if r['ts'] < cut]; te = [r for r in rows if r['ts'] >= cut]
        days = sorted({int(r['ts'] // 86400) for r in tr})
        print(f'unit {sid}: train {len(tr)} rows ({len(days)} heating days), test {len(te)} rows', flush=True)
        res = {}
        Xte = np.array([[r[f] for f in FEATS] for r in te])
        if a.physics:                                        # the physics prediction at the measured electricity
            with open(a.physics) as f:
                doc = json.load(f)
            pp = {**RF.defaults(), **RF.from_legacy(doc['params'])}
            if doc.get('newton'):                                   # the converged solver travels with the parameters
                pp['_newton'] = True
            def phys(rr):
                out, hint = [], None
                for r in rr:
                    hz = oem.infer_hz(RF, HY, pp, r, hint=hint); hint = hz if hz is not None else hint
                    out.append(None if hz is None else RF.heating(pp, hz, r['retT'], r['lpm'], r['out'], r['rh'], None).heat_kw
                               + pp.get('delta_t_sensor_offset_k', 0.0) * r['lpm'] * RF.CW)
                return out
            t0 = time.time()
            ptr, pte = phys(tr), phys(te)
            for r, v in zip(tr, ptr): r['phys'] = v
            for r, v in zip(te, pte): r['phys'] = v
            tr = [r for r in tr if r['phys'] is not None]; te = [r for r in te if r['phys'] is not None]
            Xte = np.array([[r[f] for f in FEATS] for r in te])
            res['physics'] = {**metrics(te, [r['phys'] for r in te]), 'seconds': round(time.time() - t0, 1)}
            print('physics', json.dumps(res['physics']), flush=True)
            days = sorted({int(r['ts'] // 86400) for r in tr})
        for nd in (7, 14, 30, None):                         # learning curve: the first N heating days of the training period
            sub = tr if nd is None else [r for r in tr if int(r['ts'] // 86400) in set(days[:nd])]
            if len(sub) < 200:
                continue
            kinds = [('heat', lambda r: r['q'], lambda r, y: y),
                     ('cop', lambda r: r['q'] / r['pel'], lambda r, y: y * r['pel'])]
            if a.physics:                                    # hybrid: the physics + a learnt correction of its residual
                kinds.append(('hybrid', lambda r: r['q'] - r['phys'], lambda r, y: r['phys'] + y))
            for tname, tgt, back in kinds:
                t0 = time.time()
                m = train(sub, tgt, a.seed)
                pred = [back(r, y) for r, y in zip(te, m.predict(Xte))]
                k = f"{'all' if nd is None else str(nd) + 'd'}-{tname}"
                res[k] = {**metrics(te, pred), 'train_rows': len(sub), 'seconds': round(time.time() - t0, 1),
                          'importance': dict(zip(FEATS, map(int, m.feature_importance(importance_type='gain'))))}
                print(k, json.dumps(res[k]), flush=True)
        out['units'][str(sid)] = res
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    print('saved', a.name)


if __name__ == '__main__':
    main()
