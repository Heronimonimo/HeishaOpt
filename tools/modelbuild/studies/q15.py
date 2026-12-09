"""The plan's own step: 15-minute periods built from the 1-minute OEM data. The steady physics (fitted on steady
rows) gives the power of the running minutes; on top, fitted on the first CAL_DAYS and scored on the rest:
  standby      kW per off minute
  start cost   kWh per start = A · (1 − e^(−t_off/τ)), in the period of the start (A1) and the next one (A2);
               t_off = how long the compressor was off before the start; τ from a grid
  defrost      kWh per defrost (>= 2 min, >= 0.05 kWh of negative heat), in its period
Also the defrost rate per running period by outdoor temperature, humidity and running time since the last defrost.
Run through ml.py --q15 <params file>."""
import datetime as D
import json
import math
import os
import statistics as S

from .. import ml_power, oem_data as oem, physplan

SLOT = 900
CAL_DAYS = 14
TAUS = (5.0, 10.0, 20.0, 40.0, 80.0, 160.0, 320.0)   # minutes
ON_W = 200


def slots(paths, interval=60, cw=4.18 / 60):
    raw = oem.load(paths)
    ts = sorted(raw)
    on = {t: (raw[t].get('heatpump_elec') or 0) > ON_W for t in ts}
    # starts with their off time, and clean defrost episodes (start minute, kWh back)
    starts, last_on, prev = {}, None, False
    for t in ts:
        if on[t] and not prev and last_on is not None:
            starts[t] = (t - last_on) / 60.0
        if on[t]:
            last_on = t
        prev = on[t]
    defs, i = {}, 0
    while i < len(ts):
        if (raw[ts[i]].get('heatpump_heat') or 0) < 0:
            j = i
            while j < len(ts) and (raw[ts[j]].get('heatpump_heat') or 0) < 0 and ts[j] - ts[i] < 1800:
                j += 1
            e = -sum(raw[ts[k]].get('heatpump_heat') or 0 for k in range(i, j)) * interval / 3.6e6
            if (j - i) * interval >= ml_power.DEF_MIN_S and e >= ml_power.DEF_MIN_KWH:
                defs[ts[i]] = (e, (j - i) * interval / 60.0, set(ts[i:j]))
            i = j
        else:
            i += 1
    dmin_all = set().union(*[d[2] for d in defs.values()]) if defs else set()
    by = {}
    for t in ts:
        by.setdefault(t // SLOT * SLOT, []).append(t)
    out, last_def, run_since_def = [], None, 0.0
    prev_start = None
    for s0 in sorted(by):
        tt = by[s0]
        rr = [raw[t] for t in tt]
        if len(rr) < 0.9 * SLOT / interval:
            prev_start = None
            continue
        if any((r.get('heatpump_dhw') or 0) > 0.01 or (r.get('heatpump_cooling') or 0) > 0.01 for r in rr):
            prev_start = None; run_since_def = 0.0
            continue
        if any(r.get('heatpump_elec') is None or r.get('heatpump_heat') is None for r in rr):
            prev_start = None
            continue
        run = [t for t in tt if on[t] and t not in dmin_all and raw[t].get('heatpump_flowT') is not None]
        n_on = sum(1 for t in tt if on[t])
        wx = [raw[t] for t in tt if raw[t].get('wx_T') is not None]
        if not wx:
            prev_start = None
            continue
        st = [starts[t] for t in tt if t in starts]
        dd = [defs[t] for t in tt if t in defs]
        q_run = S.fmean(raw[t]['heatpump_heat'] for t in run) / 1000 if run else 0.0
        lp = [raw[t]['heatpump_flowrate'] for t in run if raw[t].get('heatpump_flowrate') is not None and 3 < raw[t]['heatpump_flowrate'] < 60]
        if not lp:
            lp = [raw[t]['heatpump_heat'] / 1000 / (cw * (raw[t]['heatpump_flowT'] - raw[t]['heatpump_returnT'])) for t in run
                  if raw[t].get('heatpump_returnT') is not None and (raw[t].get('heatpump_heat') or 0) > 300
                  and raw[t]['heatpump_flowT'] - raw[t]['heatpump_returnT'] > 0.5]
        if run and not lp:
            prev_start = None
            continue
        row = {'ts': s0, 'pel_kwh': sum(r['heatpump_elec'] for r in rr) * interval / 3.6e6,
               'q_kwh': sum(r['heatpump_heat'] for r in rr) * interval / 3.6e6,
               'run_min': len(run) * interval / 60, 'on_min': n_on * interval / 60, 'off_min': (len(tt) - n_on) * interval / 60,
               'q_run': q_run, 'flowT': S.fmean(raw[t]['heatpump_flowT'] for t in run) if run else None,
               'lpm': S.fmean(lp) if lp else None, 'out': S.fmean(r['wx_T'] for r in wx),
               'rh': S.fmean(r.get('wx_rh') or 85.0 for r in wx),
               'starts': st, 'prev_starts': prev_start or [], 'defrosts': len(dd), 'def_kwh_back': sum(d[0] for d in dd),
               'run_since_def': run_since_def}
        out.append(row)
        prev_start = st
        if dd:
            run_since_def = 0.0
        run_since_def += row['on_min']
    return out


def _g(toff, tau):
    return 1.0 - math.exp(-toff / tau)


def _lsq(X, y):
    """Least squares, few columns (normal equations, Gauss-Jordan); coefficients clipped at >= 0 by refitting."""
    n = len(X[0]); act = list(range(n))
    while True:
        A = [[sum(x[i] * x[j] for x in X) for j in act] for i in act]
        b = [sum(x[i] * v for x, v in zip(X, y)) for i in act]
        m = len(act)
        for c in range(m):
            piv = max(range(c, m), key=lambda r: abs(A[r][c]))
            A[c], A[piv], b[c], b[piv] = A[piv], A[c], b[piv], b[c]
            if abs(A[c][c]) < 1e-12:
                continue
            for r in range(m):
                if r != c:
                    f = A[r][c] / A[c][c]
                    A[r] = [u - f * w for u, w in zip(A[r], A[c])]; b[r] -= f * b[c]
        sol = [b[i] / A[i][i] if abs(A[i][i]) > 1e-12 else 0.0 for i in range(m)]
        neg = [act[i] for i, v in enumerate(sol) if v < 0]
        if not neg:
            full = [0.0] * n
            for i, v in zip(act, sol):
                full[i] = v
            return full
        act = [i for i in act if i not in neg]
        if not act:
            return [0.0] * n


def _score(rows, pred):
    e = [p - r['pel_kwh'] for r, p in zip(rows, pred)]
    tot = sum(r['pel_kwh'] for r in rows)
    rel = [100 * x / r['pel_kwh'] for r, x in zip(rows, e) if r['pel_kwh'] > 0.05]
    return {'n': len(rows), 'mae_wh': round(1000 * S.fmean(abs(x) for x in e), 1), 'bias_wh': round(1000 * S.fmean(e), 1),
            'abs_pct': round(S.median(abs(x) for x in rel), 2) if rel else None, 'energy_pct': round(100 * sum(e) / tot, 2) if tot else None}


def evaluate(RF, HY, p, sid, a):
    cut = D.datetime.fromisoformat(a.plan_from).replace(tzinfo=D.timezone.utc).timestamp()
    end = cut + a.plan_days * 86400
    rows = [r for r in slots(oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline), a.interval, RF.CW) if cut <= r['ts'] < end]
    for r in rows:                                           # the steady physics for the running minutes
        r['p_run'] = 0.0
        if r['run_min'] > 0 and r['q_run'] > 0.2:
            pw = physplan._power(RF, HY, p, r['q_run'], r['flowT'], r['lpm'], r['out'], r['rh'])[0]
            if pw is None:
                r['p_run'] = None
            else:
                r['p_run'] = pw * r['run_min'] / 60.0         # kWh
    rows = [r for r in rows if r['p_run'] is not None]
    d0 = min(int(r['ts'] // 86400) for r in rows)
    cal = [r for r in rows if int(r['ts'] // 86400) < d0 + CAL_DAYS]
    tst = [r for r in rows if int(r['ts'] // 86400) >= d0 + CAL_DAYS]
    clean = [r['pel_kwh'] / r['p_run'] for r in cal if r['run_min'] >= 14 and not r['starts'] and not r['prev_starts'] and not r['defrosts'] and r['p_run'] > 0]
    km = S.median(clean) if len(clean) >= 20 else 1.0
    res = {'n_slots': len(rows), 'n_cal': len(cal), 'n_test': len(tst), 'level': round(km, 4)}
    feats = {
        'standby': lambda r, tau: [r['off_min'] / 60.0],
        'start_const': lambda r, tau: [r['off_min'] / 60.0, len(r['starts']), len(r['prev_starts'])],
        'start_toff': lambda r, tau: [r['off_min'] / 60.0, sum(_g(t, tau) for t in r['starts']), sum(_g(t, tau) for t in r['prev_starts'])],
        'start_toff_defrost': lambda r, tau: [r['off_min'] / 60.0, sum(_g(t, tau) for t in r['starts']), sum(_g(t, tau) for t in r['prev_starts']), r['defrosts']],
    }
    names = {'standby': ['standby_kw'], 'start_const': ['standby_kw', 'kwh_start', 'kwh_start_next'],
             'start_toff': ['standby_kw', 'A1_kwh', 'A2_kwh'], 'start_toff_defrost': ['standby_kw', 'A1_kwh', 'A2_kwh', 'kwh_defrost']}
    parts = {'all': lambda r: True, 'steady': lambda r: r['run_min'] >= 14 and not r['starts'] and not r['prev_starts'] and not r['defrosts'],
             'start': lambda r: bool(r['starts']), 'after_start': lambda r: bool(r['prev_starts']) and not r['starts'],
             'defrost': lambda r: r['defrosts'] > 0, 'off': lambda r: r['on_min'] == 0}
    res['physics_only'] = {k: _score([r for r in tst if f(r)], [km * r['p_run'] for r in tst if f(r)]) for k, f in parts.items() if any(f(r) for r in tst)}
    for name, fx in feats.items():
        best = None
        for tau in (TAUS if 'toff' in name else (1.0,)):
            X = [fx(r, tau) for r in cal]; y = [r['pel_kwh'] - km * r['p_run'] for r in cal]
            c = _lsq(X, y)
            sse = sum((v - sum(ci * xi for ci, xi in zip(c, x))) ** 2 for x, v in zip(X, y))
            if best is None or sse < best[0]:
                best = (sse, tau, c)
        _, tau, c = best
        pred = lambda r: km * r['p_run'] + sum(ci * xi for ci, xi in zip(c, fx(r, tau)))
        res[name] = {'coef': {n_: round(v, 4) for n_, v in zip(names[name], c)} | ({'tau_min': tau} if 'toff' in name else {}),
                     'score': {k: _score([r for r in tst if f(r)], [pred(r) for r in tst if f(r)]) for k, f in parts.items() if any(f(r) for r in tst)}}
    # starts: the off time distribution; defrost rate per running period
    toffs = sorted(t for r in rows for t in r['starts'])
    if toffs:
        res['start_off_min'] = {'n': len(toffs), 'p10': round(toffs[len(toffs) // 10], 1), 'p50': round(toffs[len(toffs) // 2], 1), 'p90': round(toffs[int(0.9 * len(toffs))], 1)}
    rate = {}
    for r in rows:
        if r['on_min'] < 5:
            continue
        k = ('<0' if r['out'] < 0 else '0-3' if r['out'] < 3 else '3-6' if r['out'] < 6 else '>=6',
             'rh<85' if r['rh'] < 85 else 'rh>=85', 'run<35' if r['run_since_def'] < 35 else 'run35-90' if r['run_since_def'] < 90 else 'run>=90')
        x = rate.setdefault('|'.join(k), [0, 0, 0.0])
        x[0] += 1; x[1] += r['defrosts']; x[2] += r['def_kwh_back']
    res['defrost_rate_per_run_slot'] = {k: {'slots': v[0], 'p_defrost': round(v[1] / v[0], 3), 'kwh_back': round(v[2] / v[1], 3) if v[1] else None}
                                        for k, v in sorted(rate.items()) if v[0] >= 20}
    return res


def main(a, RF_unused=None):
    from .. import core
    RF, _F, HY, _T = core.load()
    with open(a.q15) as f:
        doc = json.load(f)
    p = {**RF.defaults(), **RF.from_legacy(doc['params'])}
    if doc.get('newton'):                                   # the converged solver travels with the parameters
        p['_newton'] = True
    out = {}
    for u in a.units.split(','):
        out[u] = evaluate(RF, HY, p, int(u), a)
        print(f'q15 {u}: {json.dumps(out[u])}', flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    print('saved', a.name)
