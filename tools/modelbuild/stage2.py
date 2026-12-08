"""Stage 2: refine the series model on public monitoring data with class-2 heat meters (heatpumpmonitor.org, CC BY 4.0).
No compressor frequency in that data: per row it is inferred from the measured electricity with the current model, then
the model is fitted on the heat at that frequency; the two alternate (outer iterations). Pooled over the series' units
(the series model) and, with --per-unit, per unit (the unit-to-unit spread).

    python -m tools.modelbuild.stage2 J --cache tools/modelbuild/cache [--per-unit] [--rows 400] [--outer 3]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics as S
import time
from concurrent.futures import ProcessPoolExecutor

from . import core, oem
from .series import SERIES

FREE = {'eta': (0.6, 0.98), 'es': (0.0, 0.6), 'e1': (-0.3, 0.3), 'kl': (0.0, 0.5), 'uac': (0.3, 3.0), 'uaw': (2.0, 20.0),
        'ksh': (0.0, 0.02), 'k4w': (0.0, 0.02)}


UNIT_OF: dict[float, str] = {}       # row ts (made unique per unit) → 'u<id>': the fit's per-period factor, keyed by unit


def rows_for(RF, HY, p, raw, n, seed=3, unit=None, idx=0):
    """Fit rows with the frequency inferred under p; a stratified sample of n (by outdoor temperature)."""
    out, hint = [], None
    for r in raw:
        hz = oem.infer_hz(RF, HY, p, r, hint=hint)
        hint = hz if hz is not None else hint
        if hz is None:
            continue
        ts = r['ts'] + idx * 1e-3                       # unique across units (same clock times)
        if unit is not None:
            UNIT_OF[ts] = unit
        out.append({'ts': ts, 'f': hz, 'pel': r['pel'], 'q': r['q'], 'flow': r['flowT'], 'inlet': r['retT'],
                    'out': r['out'], 'rh': r['rh'], 'lpm': r['lpm'], 'run': r['run'],
                    'qs_t': 0.05, 'qs_f': 0.01 * r['lpm']})       # class-2 meter: matched pair, ultrasonic flow
    return out


def _tilt(e):
    """Least squares of the heat error (%) on the inferred Hz and the return temperature: (% per Hz, % per K)."""
    if len(e) < 30:
        return None, None
    X = [(1.0, h, t) for _, h, t in e]; y = [x[0] for x in e]
    A = [[sum(a[i] * a[j] for a in X) for j in range(3)] for i in range(3)]; b = [sum(a[i] * v for a, v in zip(X, y)) for i in range(3)]
    M = [A[i] + [b[i]] for i in range(3)]
    for i in range(3):
        pv = max(range(i, 3), key=lambda k: abs(M[k][i])); M[i], M[pv] = M[pv], M[i]
        if abs(M[i][i]) < 1e-12:
            return None, None
        for k in range(3):
            if k != i:
                fc = M[k][i] / M[i][i]; M[k] = [u - fc * v for u, v in zip(M[k], M[i])]
    c = [M[i][3] / M[i][i] for i in range(3)]
    return round(c[1], 3), round(c[2], 3)


def fit_set(args):
    """One fit (pooled or one unit): outer iterations of infer-Hz → fit."""
    name, raws, start, n_rows, outer, iters, unit_gain, unit_ids, extra, seed, val_raws = args
    val_raws = val_raws or raws
    RF, FIT, HY, TAB = core.load()
    free = {**FREE, **extra}
    RF.Q_SIGMA_MEAS = True
    if unit_gain:                                            # one heat gain per unit: installation / meter differences
        FIT.period = lambda ts: UNIT_OF.get(ts, 'u?')
        FIT.KF_FREE, FIT.KF_PIN_LAST, FIT.KF_PRIOR_SD, FIT.KF_RANGE = True, False, 0.10, (0.7, 1.3)
    p = dict(start)
    for k, v in RF.PARAMS.items():
        if k not in free:
            FIT.UNPIN[k] = (p.get(k, v[0]), p.get(k, v[0]))
    FIT.UNPIN.update(free)
    FIT.SPEC_BANDS_ON = False
    per = max(50, n_rows // max(1, len(raws)))
    cost = None
    for o in range(outer):
        rows = []
        for i, raw in enumerate(raws):
            stride = max(1, len(raw) // (3 * per))
            rr = rows_for(RF, HY, p, raw[(seed * 7919) % stride::stride], per, unit=f'u{unit_ids[i]}' if unit_gain else None, idx=i)
            rows += FIT.sample_rows(rr, per, seed=3 + seed) if len(rr) > per else rr
        p, cost = FIT.fit(rows, {k: v for k, v in p.items() if not k.startswith('kf:')} | ({k: v for k, v in p.items() if k.startswith('kf:')} if unit_gain else {}), iters=iters)
    # validation on all rows (inferred Hz under the final p): heat error by inferred Hz and return temperature
    stats = {}
    for i, raw in enumerate(val_raws):
        kf = p.get(f'kf:u{unit_ids[i]}', 1.0) if unit_gain else 1.0
        e, hint = [], None
        for r in raw[::max(1, len(raw) // 5000)]:
            hz = oem.infer_hz(RF, HY, p, r, hint=hint)
            hint = hz if hz is not None else hint
            if hz is None:
                continue
            q = RF.heating(p, hz, r['retT'], r['lpm'] * kf, r['out'], r['rh'], None).heat_kw / kf   # the meter reads true ÷ kf
            e.append((100 * (r['q'] - q) / r['q'], hz, r['retT']))
        tilt = _tilt(e)
        stats[str(unit_ids[i])] = {'gain': round(kf, 4), 'n': len(e), 'pct_per_Hz': tilt[0], 'pct_per_K_return': tilt[1], 'bias_pct': round(S.median(x[0] for x in e), 2) if e else None,
                             'abs_pct': round(S.median(abs(x[0]) for x in e), 2) if e else None,
                             'lt25Hz_pct': round(S.median([x[0] for x in e if x[1] < 25] or [math.nan]), 2),
                             'ge35Hz_pct': round(S.median([x[0] for x in e if x[1] >= 35] or [math.nan]), 2)}
    return name, {k: (round(v, 6) if isinstance(v, float) else v) for k, v in p.items() if not k.startswith('kf:')}, cost, stats


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    ap.add_argument('--per-unit', action='store_true')
    ap.add_argument('--rows', type=int, default=600)
    ap.add_argument('--outer', type=int, default=3)
    ap.add_argument('--iters', type=int, default=12)
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 2)
    ap.add_argument('--units', default='')
    ap.add_argument('--interval', type=int, default=300, help='data resolution in seconds (300 or 60)')
    ap.add_argument('--offline', action='store_true', help='use only cached data (no downloads)')
    ap.add_argument('--unit-gain', action='store_true', help='pooled fit with one heat gain per unit (prior 1 ± 0.10)')
    ap.add_argument('--extra', default='', help='extra free parameters: k=lo:hi,... (e.g. kinv2=0:0.15,dps=0:10)')
    ap.add_argument('--seed', type=int, default=0, help='row-sampling seed (and, with --days, the window)')
    ap.add_argument('--days', type=float, default=0, help='fit on one contiguous window of this many days per unit '
                    '(placed by --seed); validation stays on all data: how much data a unit needs')
    ap.add_argument('--name', default='', help='output models/<name>.json (default <series>_stage2)')
    a = ap.parse_args(argv)
    RF, FIT, HY, TAB = core.load()
    ser = SERIES[a.series]
    st1 = core.load_model(f'{a.series}_stage1')
    start = {**RF.defaults(), **st1['params']}
    units = [int(u) for u in a.units.split(',')] if a.units else sorted(ser['oem'])
    raws = {}
    for sid in units:
        t_dl = time.time()
        paths = oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline)
        if not paths:
            raise SystemExit(f'no data for unit {sid} at {a.interval} s' + (' in the cache' if a.offline else ''))
        raws[sid] = oem.steady_rows(paths, RF.CW, interval=a.interval)
        print(f'  data {a.interval} s ready in {time.time() - t_dl:.0f} s', flush=True)
        print(f'unit {sid} ({ser["oem"].get(sid)}): {len(raws[sid])} steady rows', flush=True)
    fitraws = {}
    for sid in units:
        r = raws[sid]
        if a.days and r:
            import random
            t0_, t1_ = r[0]['ts'], r[-1]['ts']
            w0 = random.Random(a.seed * 1000 + sid).uniform(t0_, max(t0_, t1_ - a.days * 86400))
            r = [x for x in r if w0 <= x['ts'] < w0 + a.days * 86400]
            print(f'unit {sid}: window of {a.days:g} days from {time.strftime("%Y-%m-%d", time.gmtime(w0))}: {len(r)} steady rows', flush=True)
        fitraws[sid] = r
    jobs = [('pooled', [fitraws[s] for s in units], start, a.rows, a.outer, a.iters, a.unit_gain and len(units) > 1, units)]
    if a.per_unit:
        jobs += [(str(s), [fitraws[s]], start, max(200, a.rows // 2), a.outer, a.iters, False, [s]) for s in units]
    extra = {kv.split('=')[0]: tuple(float(x) for x in kv.split('=')[1].split(':')) for kv in a.extra.split(',') if kv}
    jobs = [j + (extra, a.seed, [raws[int(u)] for u in j[7]] if a.days else None) for j in jobs]
    t0 = time.time()
    res = None
    if a.workers > 1 and len(jobs) > 1:
        try:
            with ProcessPoolExecutor(max_workers=min(a.workers, len(jobs))) as ex:
                res = list(ex.map(fit_set, jobs))
        except (PermissionError, OSError) as e:              # e.g. a container without semaphores: run them one by one
            print('parallel run not available here:', e, '- sequential', flush=True)
    if res is None:
        res = [fit_set(j) for j in jobs]
    out = {name: {'params': p, 'cost': c, 'validation': st} for name, p, c, st in res}
    import platform
    doc = {'seed': a.seed, 'days': a.days, 'rows': a.rows, 'unit_gain': bool(a.unit_gain), 'series': a.series, 'stage': 2, 'interval_s': a.interval, 'python': platform.python_implementation() + ' ' + platform.python_version(), 'built': time.strftime('%Y-%m-%d %H:%M'), 'fit_seconds': round(time.time() - t0),
           'params': out['pooled']['params'], 'free_in_stage': sorted({**FREE, **extra}), 'fan_rated': ser['fan_rated'],
           'freq_steps': ser['freq_steps'], 'units': {str(s): ser['oem'].get(s) for s in units},
           'validation_pooled': out['pooled']['validation'],
           'per_unit': {k: v for k, v in out.items() if k != 'pooled'},
           'sources': st1['sources'] + [f"{oem.ATTRIBUTION}; systems {', '.join(map(str, units))}; winters from Nov 2024; "
                                        '5-minute averages, steady space-heating rows, compressor frequency inferred from the '
                                        'electricity with the model']}
    print(f"fit time {doc['fit_seconds']} s on {doc['python']}", flush=True)
    print('saved', core.save_model(a.name or f'{a.series}_stage2', doc))
    for k, v in out.items():
        print(k, {q: v['params'].get(q) for q in sorted({**FREE, **extra})}, v['validation'])


if __name__ == '__main__':
    main()
