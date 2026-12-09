"""Is a unit really different, or does it just run under other conditions? For each unit: the ratio measured / model
power for the same heat, flow temperature, flow and weather (the plan way round, with a series model the unit was not
fitted on), and how that ratio depends on each operating condition. A constant ratio = a unit (or meter) difference;
a ratio that moves with a condition the unit visits more = an operating-condition effect the model misses.
Also nearest-neighbour matching of the target unit's rows against each reference unit, adding one condition at a time.
Run through ml.py --diag607."""
import datetime as D
import json
import os
import statistics as S

from .. import oem_data as oem, physplan

COND = {   # condition: (row → value, bin edges)
    'load': (lambda r: r['q'] / r['size'], (0.35, 0.5, 0.75)),
    'dT': (lambda r: r['flowT'] - r['retT'], (2.5, 3.5, 4.5)),
    'lpm': (lambda r: r['lpm'], (9.0, 11.0, 13.0)),
    'air': (lambda r: r['out'], (0.0, 5.0, 10.0)),
    'flowT': (lambda r: r['flowT'], (30.0, 35.0, 40.0)),
    'run_min': (lambda r: r['run'], (60.0, 180.0, 480.0)),
    'rh': (lambda r: r['rh'], (75.0, 85.0, 92.0)),
    'hour': (lambda r: D.datetime.fromtimestamp(r['ts'], D.timezone.utc).hour, (6, 11, 17)),
}
MATCH = [('flowT', 1.0), ('out', 1.0), ('q', 0.25), ('dT', 0.5), ('lpm', 1.5), ('rh', 8.0), ('run', 120.0)]


def _lstsq(Z, y):
    """Least squares by the normal equations (a few columns; ridge 1e-9 against a constant column)."""
    n = len(Z[0])
    A = [[sum(z[i] * z[j] for z in Z) + (1e-9 if i == j else 0.0) for j in range(n)] for i in range(n)]
    b = [sum(z[i] * v for z, v in zip(Z, y)) for i in range(n)]
    for c in range(n):                                       # Gauss-Jordan with partial pivoting
        piv = max(range(c, n), key=lambda r: abs(A[r][c]))
        A[c], A[piv], b[c], b[piv] = A[piv], A[c], b[piv], b[c]
        for r in range(n):
            if r != c and A[c][c]:
                f = A[r][c] / A[c][c]
                A[r] = [x - f * y_ for x, y_ in zip(A[r], A[c])]; b[r] -= f * b[c]
    return [b[i] / A[i][i] if A[i][i] else 0.0 for i in range(n)]


def _bin(v, edges):
    for i, e in enumerate(edges):
        if v < e:
            return f'<{e}' if i == 0 else f'{edges[i - 1]}-{e}'
    return f'>={edges[-1]}'


def main(a, RF) -> None:
    from .. import core
    import math
    RF_, _F, HY, _T = core.load()
    with open(a.diag607) as f:
        doc = json.load(f)
    p = {**RF_.defaults(), **RF_.from_legacy(doc['params'])}
    if doc.get('newton'):                                   # the converged solver travels with the parameters
        p['_newton'] = True
    units = [int(u) for u in a.units.split(',')]
    target = int(a.ref or units[0])
    out = {'kind': 'diag607', 'target': target, 'params_from': a.diag607, 'units': {}}
    rows = {}
    for sid in units:
        st = [dict(r, out=r['wxT'], size=oem.SIZE_KW.get(sid, 7), dT=r['flowT'] - r['retT'])
              for r in oem.steady_rows(oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline), RF_.CW, interval=a.interval)
              if r.get('wxT') is not None]
        st = st[::max(1, len(st) // 6000)]
        for r in st:
            pm = physplan._power(RF_, HY, p, r['q'], r['flowT'], r['lpm'], r['out'], r['rh'])[0]
            r['ratio'] = r['pel'] / pm if pm else None
        st = [r for r in st if r['ratio']]
        rows[sid] = st
        lvl = S.median(r['ratio'] for r in st)
        u = {'n': len(st), 'level': round(lvl, 4), 'by': {}}
        for c, (fn, edges) in COND.items():
            b = {}
            for r in st:
                b.setdefault(_bin(fn(r), edges), []).append(r['ratio'] / lvl)
            u['by'][c] = {k: (round(S.median(v), 3), len(v)) for k, v in sorted(b.items()) if len(v) >= 30}
        # regression of ln(ratio) on standardized conditions: which ones move it, and by how much per 1 sd
        X = [[float(fn(r)) for fn, _ in COND.values()] for r in st]
        k_ = len(COND)
        mu = [S.fmean(x[i] for x in X) for i in range(k_)]
        sd = [S.pstdev([x[i] for x in X]) + 1e-9 for i in range(k_)]
        Z = [[1.0] + [(x[i] - mu[i]) / sd[i] for i in range(k_)] for x in X]
        y = [math.log(r['ratio']) for r in st]
        coef = _lstsq(Z, y)
        u['pct_per_sd'] = {c: round(100 * k, 2) for c, k in zip(COND, coef[1:])}
        u['cond_mean'] = {c: round(m, 2) for c, m in zip(COND, mu)}
        u['_reg'] = (mu, sd, coef)
        out['units'][str(sid)] = u
        print(f'unit {sid}: level {u["level"]}, n {len(st)}, %/sd {json.dumps(u["pct_per_sd"])}, means {json.dumps(u["cond_mean"])}', flush=True)
        print(f'unit {sid} by:', json.dumps(u['by']), flush=True)
    # the target's ratio predicted at each reference unit's mean conditions (its own regression): how much of the
    # gap the conditions explain
    mu_t, sd_t, cf_t = out['units'][str(target)]['_reg']
    for sid in units:
        m = out['units'][str(sid)]['cond_mean']
        z = [1.0] + [(m[c] - mu_t[i]) / sd_t[i] for i, c in enumerate(COND)]
        pred = math.exp(sum(a_ * b_ for a_, b_ in zip(cf_t, z)))
        out['units'][str(sid)]['target_ratio_at_these_conditions'] = round(pred, 4)
    for sid in units:
        out['units'][str(sid)].pop('_reg', None)
    print('target', target, 'ratio at each unit\'s mean conditions:',
          json.dumps({s: out['units'][str(s)]['target_ratio_at_these_conditions'] for s in units}), flush=True)
    # nearest-neighbour matching: target rows vs each reference unit, adding one condition at a time
    tgt = rows[target][::max(1, len(rows[target]) // 3000)]
    for sid in units:
        if sid == target:
            continue
        ref = rows[sid]
        idx = {}
        for r in ref:
            idx.setdefault((round(r['flowT']), round(r['out'])), []).append(r)
        steps = {}
        for k in range(3, len(MATCH) + 1):
            dims = MATCH[:k]
            rat = []
            for r in tgt:
                cand = [c for dx in (-1, 0, 1) for dy in (-1, 0, 1) for c in idx.get((round(r['flowT']) + dx, round(r['out']) + dy), [])]
                cand = [c for c in cand if all(abs(c[d] - r[d]) <= tol for d, tol in dims)]
                if len(cand) >= 3:
                    rat.append((r['q'] / r['pel']) / S.median(c['q'] / c['pel'] for c in cand))
            steps['+'.join(d for d, _ in dims)] = {'cop_ratio': round(S.median(rat), 4) if rat else None, 'matched_rows': len(rat)}
        out['units'][str(sid)]['nn_target_vs_this'] = steps
        print(f'nn {target} vs {sid}:', json.dumps(steps), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    print('saved', a.name)
