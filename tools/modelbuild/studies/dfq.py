"""Does splitting the defrosts out of the model help? Three formulations on one unit, the shipped cycle model
(hardware/fitted_model.yaml) the same in all three, only the defrost handling differs:

  A  split, as now: level kA on the steady rows (oem_data.steady_rows: 15 min before / 10 after a defrost dropped)
     + defrost_plan: rate(J, air, RH) · L · HP_KWH per running hour (L: DefrostLevel on the train data)
  B  split, clean coil: level kB on the clean-coil steady rows only (≤ 25 min since a defrost, or no defrost in the
     next 120 min) + the same defrost term. HP_KWH is measured against the clean-coil COP (defrost_plan), so its ice
     penalty is counted once.
  C  lumped (C15 / C60): P = k · cycle · (1 + d · rate(J, air, RH)), k and d least squares on the train windows (15 / 60 min, running,
     defrost / icing / recovery minutes included)
  A0, B0: A and B without the defrost term (reference)

Scored on the test period on running windows (15 min and 1 h, compressor on throughout and 30 min before, net heat,
defrosts included): MAPE, energy bias, by air band; total kWh. Also the share of icing rows in the steady fit and the
ice penalty (measured / model by minutes to the next defrost). Aggregates only (data CC BY 4.0, heatpumpmonitor.org).

    python -m tools.modelbuild.studies.dfq J --units 159 --interval 60 --name X --offline [--train-from 2025-10-01]
"""
from __future__ import annotations
from .. import oem_pump as OP

import argparse
import bisect
import datetime as D
import json
import os
import random
import statistics as S
from multiprocessing import Pool

from .. import core, oem_data as oem
from ..ml_power import DEF_MIN_KWH, DEF_MIN_S

MODEL_CODE = 'MDC07J3E5'
_G: dict = {}


def _ts(s: str) -> float:
    return D.datetime.fromisoformat(s).replace(tzinfo=D.timezone.utc).timestamp()


def _power(args):
    """The plan's way round (unit_factors.power_for_heat, factor 1): kW electricity incl. the pump for heat q."""
    q, fT, lpm, air, rh = args
    RF, p, pump = _G['RF'], _G['p'], _G['pump']
    ret = fT - q / (RF.CW * max(0.5, lpm))
    try:
        hz = RF.hz_for_heat(p, q, ret, lpm, air, rh, hi=100.0)
        if hz is None:
            return None
        return RF.heating(p, hz, ret, lpm, air, rh, None).power_kw + pump(lpm)
    except (ValueError, OverflowError, ZeroDivisionError):
        return None


def defrost_episodes(R, ts):
    """Counted defrosts (negative heat ≥ DEF_MIN_S and ≥ DEF_MIN_KWH, heating): [(start, end)] (end exclusive)."""
    out, i = [], 0
    while i < len(ts):
        r = R[ts[i]]
        if (r.get('heatpump_heat') or 0) < 0 and (r.get('heatpump_cooling') or 0) <= 0.01:
            j, e = i, 0.0
            while j < len(ts) and (R[ts[j]].get('heatpump_heat') or 0) < 0 and (j == i or ts[j] - ts[j - 1] <= 120):
                e += -(R[ts[j]]['heatpump_heat']) * 60 / 3.6e6
                j += 1
            if (j - i) * 60 >= DEF_MIN_S and e >= DEF_MIN_KWH:
                out.append((ts[i], ts[j - 1] + 60))
            i = j
        else:
            i += 1
    return out


def windows(R, L, eps, heater, lo, hi):
    """Running windows of L minutes (aligned) in [lo, hi): compressor on in the window and the 30 min before (defrost
    minutes and 3 min after one count as on), no hot water / cooling within 10 min before, no heater, data complete."""
    starts = [a for a, _ in eps]
    in_def = set()
    for a, b in eps:
        in_def.update(range(int(a), int(b) + 180, 60))
    out = []
    t0 = int(lo) - int(lo) % (L * 60) + L * 60
    for w in range(t0, int(hi) - L * 60 + 1, L * 60):
        mins = [R.get(t) for t in range(w, w + L * 60, 60)]
        if any(m is None or m.get('heatpump_elec') is None or m.get('heatpump_heat') is None or m.get('wx_T') is None
               for m in mins):
            continue
        ok, miss = True, 0
        for t in range(w - 1800, w + L * 60, 60):
            m = R.get(t)
            if m is None or m.get('heatpump_elec') is None:
                miss += 1
                if miss > 2 or t >= w:
                    ok = False
                    break
                continue
            if (m.get('heatpump_dhw') or 0) > 0.01 or (m.get('heatpump_cooling') or 0) > 0.01 or t in heater:
                ok = False
                break
            if m['heatpump_elec'] <= 150 and t not in in_def:
                ok = False
                break
        if not ok:
            continue
        q = S.fmean(m['heatpump_heat'] for m in mins) / 1000
        pel = S.fmean(m['heatpump_elec'] for m in mins) / 1000
        if q < 0.3:
            continue
        pos = [m for m in mins if m['heatpump_heat'] > 300 and m.get('heatpump_flowT') is not None]
        if len(pos) < 0.5 * L:
            continue
        fT = S.fmean(m['heatpump_flowT'] for m in pos)
        fr = [m['heatpump_flowrate'] for m in pos if m.get('heatpump_flowrate') is not None and 3 < m['heatpump_flowrate'] < 60]
        if len(fr) >= 0.5 * len(pos):
            lpm = S.fmean(fr)
        else:
            dd = [m['heatpump_heat'] / 1000 / (4.18 / 60 * (m['heatpump_flowT'] - m['heatpump_returnT'])) for m in pos
                  if m.get('heatpump_returnT') is not None and m['heatpump_flowT'] - m['heatpump_returnT'] > 0.5]
            if len(dd) < 0.5 * len(pos):
                continue
            lpm = S.median(dd)
        i, j = bisect.bisect_left(starts, w), bisect.bisect_left(starts, w + L * 60)
        near = bisect.bisect_left(starts, w - 1800) < bisect.bisect_left(starts, w + L * 60 + 1800)
        out.append({'ts': w, 'pel': pel, 'q': q, 'flowT': fT, 'lpm': lpm,
                    'air': S.fmean(m['wx_T'] for m in mins), 'rh': S.fmean(m.get('wx_rh') or 85.0 for m in mins),
                    'ndef': j - i, 'near_def': near})
    return out


def _cells(rows, pred):
    """Per cell: n, MAPE (mean |e|, %), median |e|, energy bias (%), kWh measured / predicted."""
    cells = {'all': lambda r: True, 'air<5': lambda r: r['air'] < 5, '-2..2': lambda r: -2 <= r['air'] < 2,
             'air>=5': lambda r: r['air'] >= 5, 'with_defrost': lambda r: r['ndef'] > 0,
             'no_defrost_air<5': lambda r: r['ndef'] == 0 and r['air'] < 5}
    out = {}
    for name, f in cells.items():
        rr = [(r, p) for r, p in zip(rows, pred) if f(r)]
        if len(rr) < 5:
            out[name] = {'n': len(rr)}
            continue
        e = [100 * (p - r['pel']) / r['pel'] for r, p in rr]
        m, pp = sum(r['pel'] for r, _ in rr), sum(p for _, p in rr)
        out[name] = {'n': len(rr), 'mape': round(S.fmean(abs(x) for x in e), 2), 'medape': round(S.median(abs(x) for x in e), 2),
                     'bias_energy_pct': round(100 * (pp - m) / m, 2), 'bias_median_pct': round(S.median(e), 2),
                     'meas_kwh_x_h': round(m, 2), 'pred_kwh_x_h': round(pp, 2)}
    return out


def _lsq2(X, y):
    a11 = sum(x[0] * x[0] for x in X); a12 = sum(x[0] * x[1] for x in X); a22 = sum(x[1] * x[1] for x in X)
    b1 = sum(x[0] * v for x, v in zip(X, y)); b2 = sum(x[1] * v for x, v in zip(X, y))
    det = a11 * a22 - a12 * a12
    return (a22 * b1 - a12 * b2) / det, (a11 * b2 - a12 * b1) / det


MODEL_UNITS = {159, 548, 607, 731}      # units the shipped fitted model covers (J): model residuals; others cell-normalized COP only
UNTIL = ((0, 5), (5, 10), (10, 15), (15, 20), (20, 30), (30, 45), (45, 60), (60, 90), (90, 180), (180, None))
SINCE = ((0, 5), (5, 10), (10, 15), (15, 20), (20, 30), (30, 45), (45, 60), (60, None))
GROUPS = (('air<=5', lambda x: x <= 5), ('-2..2', lambda x: -2 <= x <= 2), ('air>=7', lambda x: x >= 7))
WINDOWS = ((15, 10), (20, 10), (20, 15), (30, 15), (30, 20), (45, 20), (60, 30))   # (min before, min after) candidates


def _heat_resid(args):
    """Measured heat / model heat at the measured electricity (frequency inferred) − 1."""
    row = args
    RF, p = _G['RF'], _G['p']
    try:
        hz = oem.infer_hz(RF, _G['HY'], p, row)
        if hz is None:
            return None
        return row['q'] / RF.heating(p, hz, row['retT'], row['lpm'], row['out'], row['rh'], None).heat_kw - 1
    except Exception:
        return None


def _q(v, f):
    v = sorted(v)
    return v[min(len(v) - 1, int(f * len(v)))]


def ice_profile(sid, R, ts, eps, heater, pool, a, with_model):
    """COP against minutes until the next defrost and since the last defrost or start (heating minutes, running)."""
    starts = [x for x, _ in eps]
    ends = [y for _, y in eps]
    dmin = set()
    for x, y in eps:
        dmin.update(range(int(x), int(y), 60))
    rows, seg0, last_on, last_dhw = [], None, None, -1e18
    for t in ts:
        r = R[t]
        el = r.get('heatpump_elec')
        if (r.get('heatpump_dhw') or 0) > 0.01 or (r.get('heatpump_cooling') or 0) > 0.01:
            last_dhw = t
        on = el is not None and (el > 200 or t in dmin)
        if on:
            if last_on is None or t - last_on > 180:
                seg0 = t
            last_on = t
        elif el is not None:
            seg0, last_on = None, None
        if not on or t in dmin or t in heater or t - last_dhw < 600 or seg0 is None:
            continue
        q, fT, rT, air = r.get('heatpump_heat'), r.get('heatpump_flowT'), r.get('heatpump_returnT'), r.get('wx_T')
        if None in (q, fT, rT, air) or q < 300 or fT - rT < 0.5:
            continue
        j = bisect.bisect_right(ends, t)
        last_end = ends[j - 1] if j > 0 else None
        kind, since = ('defrost', (t - last_end) / 60) if last_end is not None and last_end > seg0 else ('start', (t - seg0) / 60)
        k = bisect.bisect_left(starts, t)
        until = (starts[k] - t) / 60 if k < len(starts) and starts[k] - t <= 10800 else None
        fr = r.get('heatpump_flowrate')
        lpm = fr if fr is not None and 3 < fr < 60 else q / 1000 / (4.18 / 60 * (fT - rT))
        rows.append({'ts': t, 'q': q / 1000, 'pel': el / 1000, 'flowT': fT, 'retT': rT, 'out': air, 'air': air,
                     'rh': r.get('wx_rh') or 85.0, 'lpm': lpm, 'since': since, 'kind': kind, 'until': until})
    # cell-normalized COP: COP / median COP of the cell (air 1 K, flow temperature 2 K, heat 0.5 kW) over clean minutes
    cell = lambda x: (int(x['air'] // 1), int(x['flowT'] // 2), int(x['q'] // 0.5))
    ref = {}
    for x in rows:
        if x['since'] >= 15 and (x['until'] is None or x['until'] >= 60):
            ref.setdefault(cell(x), []).append(x['q'] / x['pel'])
    ref = {c: S.median(v) for c, v in ref.items() if len(v) >= 5}
    rnd = random.Random(1)
    out = {'n_minutes': len(rows), 'with_model': with_model, 'cells': len(ref)}

    def binned(sel, key, edges, extra=lambda x: True):
        res = {}
        for lo_, hi_ in edges:
            if hi_ is None and key == 'until':
                rr = [x for x in rows if sel(x['air']) and extra(x) and x['until'] is None]
                lab = 'none<=3h'
            else:
                rr = [x for x in rows if sel(x['air']) and extra(x) and x[key] is not None and lo_ <= x[key] < (hi_ or 1e9)]
                lab = f'{lo_}-{hi_ or "+"}'
            if len(rr) < 20:
                continue
            nc = [x['q'] / x['pel'] / ref[cell(x)] - 1 for x in rr if cell(x) in ref]
            d = {'n': len(rr), 'cop': round(S.median(x['q'] / x['pel'] for x in rr), 3),
                 'air': round(S.median(x['air'] for x in rr), 1), 'flowT': round(S.median(x['flowT'] for x in rr), 1),
                 'q_kw': round(S.median(x['q'] for x in rr), 2)}
            if len(nc) >= 20:
                d['cop_vs_cell_pct'] = [round(100 * _q(nc, f), 1) for f in (0.25, 0.5, 0.75)]
            if with_model:
                smp = rr if len(rr) <= a.profile_rows else rnd.sample(rr, a.profile_rows)
                pe = pool.map(_power, [(x['q'], x['flowT'], x['lpm'], x['air'], x['rh']) for x in smp], chunksize=10)
                e = [x['pel'] / v - 1 for x, v in zip(smp, pe) if v]
                h = [v for v in pool.map(_heat_resid, smp, chunksize=10) if v is not None]
                if len(e) >= 20:
                    d['elec_meas_over_model_pct'] = [round(100 * _q(e, f), 1) for f in (0.25, 0.5, 0.75)]
                if len(h) >= 20:
                    d['heat_meas_over_model_pct'] = [round(100 * _q(h, f), 1) for f in (0.25, 0.5, 0.75)]
            res[lab] = d
        return res
    for g, sel in GROUPS:
        out[g] = {'until_next_defrost': binned(sel, 'until', UNTIL, lambda x: x['since'] >= 10),
                  'since_defrost': binned(sel, 'since', SINCE, lambda x: x['kind'] == 'defrost'),
                  'since_start': binned(sel, 'since', SINCE, lambda x: x['kind'] == 'start')}
    # how much of the steady-like minutes (running >= 30 min) each exclusion window drops
    base = [x for x in rows if x['since'] >= 0 and not (x['kind'] == 'start' and x['since'] < 30)]
    for g, sel in GROUPS[:1] + (('all', lambda x: True),):
        bb = [x for x in base if sel(x['air'])]
        out.setdefault('window_drop_share', {})[g] = {
            f'{b}before/{c}after': round(sum(1 for x in bb if (x['until'] is not None and x['until'] < b)
                                             or (x['kind'] == 'defrost' and x['since'] < c)) / max(1, len(bb)), 3)
            for b, c in WINDOWS}
    return out


def profile_md(sid, P) -> str:
    out = [f"## unit {sid}: ice profile (minutes {P['n_minutes']}, model residuals: {P['with_model']})", '']
    for g, _ in GROUPS:
        for key in ('until_next_defrost', 'since_defrost', 'since_start'):
            out += [f'### {g}, {key}', '', '| bin | n | COP | air | flowT | q kW | COP vs cell % (p25/50/75) | elec meas/model % | heat meas/model % |',
                    '|---|---|---|---|---|---|---|---|---|']
            for lab, d in P[g][key].items():
                f = lambda k: '/'.join(map(str, d[k])) if k in d else '-'
                out.append(f"| {lab} | {d['n']} | {d['cop']} | {d['air']} | {d['flowT']} | {d['q_kw']} | {f('cop_vs_cell_pct')} | "
                           f"{f('elec_meas_over_model_pct')} | {f('heat_meas_over_model_pct')} |")
            out.append('')
    out += ['window drop share: ' + json.dumps(P.get('window_drop_share')), '']
    return '\n'.join(out)


def unit(sid, a, pool, DP):
    cut, tr0 = _ts(a.test_from), _ts(a.train_from)
    paths = oem.fetch(sid, a.cache, interval=60, offline=True)
    R = oem.load(paths)
    ts = sorted(R)
    res = {'samples': len(ts), 'first': D.datetime.utcfromtimestamp(ts[0]).date().isoformat(),
           'last': D.datetime.utcfromtimestamp(ts[-1]).date().isoformat(), 'train_from': a.train_from, 'test_from': a.test_from}
    from ..heaters import heater_minutes
    heater = set()
    for t in heater_minutes(R, ts):
        heater.update(range(int(t), int(t) + 660, 60))
    res['heater_minutes'] = len(heater)
    eps = defrost_episodes(R, ts)
    res['ice_profile'] = ice_profile(sid, R, ts, eps, heater, pool, a, sid in MODEL_UNITS)
    if a.profile_only:
        return res
    # the defrost level (DefrostLevel) on the train data: heating running minutes and counted defrosts
    lev = DP.DefrostLevel('J')
    for t in ts:
        if not tr0 <= t < cut:
            continue
        r = R[t]
        if (r.get('heatpump_elec') or 0) > 200 and r.get('wx_T') is not None and (r.get('heatpump_dhw') or 0) <= 0.01 \
                and (r.get('heatpump_cooling') or 0) <= 0.01:
            lev.run_minutes(1.0, r['wx_T'], r.get('wx_rh'))
    for s, _ in eps:
        if tr0 <= s < cut:
            lev.defrost()
    L = lev.level
    res['defrost_level'] = {'level': round(L, 3), 'counted': lev.counted, 'expected': round(lev.expected, 1),
                            'run_h': round(lev.hours, 1)}
    # steady rows (as the fit: stable, no heater, idle heat, backup heater filters; weather air)
    st = [r for r in oem.steady_rows(paths, 4.18 / 60, interval=60) if tr0 <= r['ts'] < cut and not r.get('dhw')]
    rnd = random.Random(0)
    if len(st) > a.steady_rows:
        st = rnd.sample(st, a.steady_rows)
    cyc = pool.map(_power, [(r['q'], r['flowT'], r['lpm'], r['wxT'], r['rh']) for r in st], chunksize=20)
    st = [dict(r, cyc=c) for r, c in zip(st, cyc) if c]
    clean = lambda r: (r['dfr_since'] is not None and r['dfr_since'] <= 25) or r['dfr_next'] is None or r['dfr_next'] > 120
    kA = sum(r['pel'] for r in st) / sum(r['cyc'] for r in st)
    stB = [r for r in st if clean(r)]
    kB = sum(r['pel'] for r in stB) / sum(r['cyc'] for r in stB)
    cold = [r for r in st if r['wxT'] < 5]
    share = lambda rows, f: round(sum(1 for r in rows if f(r)) / max(1, len(rows)), 3)
    res['steady'] = {'n': len(st), 'n_clean': len(stB), 'kA': round(kA, 4), 'kB': round(kB, 4),
                     'n_air<5': len(cold),
                     'icing_share': {f'next_defrost<={m}min': share(st, lambda r, m=m: r['dfr_next'] is not None and r['dfr_next'] <= m)
                                     for m in (60, 120, 240)},
                     'icing_share_air<5': {f'next_defrost<={m}min': share(cold, lambda r, m=m: r['dfr_next'] is not None and r['dfr_next'] <= m)
                                           for m in (60, 120, 240)},
                     'not_clean_share': share(st, lambda r: not clean(r)),
                     'not_clean_share_air<5': share(cold, lambda r: not clean(r))}
    # the ice penalty: measured / model (air < 5 °C) by minutes to the next defrost and since the last, relative to
    # the clean coil (10-25 min after a defrost)
    ref = [r['pel'] / r['cyc'] for r in cold if r['dfr_since'] is not None and r['dfr_since'] <= 25]
    r0 = S.median(ref) if len(ref) >= 20 else None
    def bins(key, edges):
        out = {}
        for lo_, hi_ in edges:
            rr = [r for r in cold if (r[key] is None and hi_ is None) or (r[key] is not None and lo_ <= r[key] < (hi_ or 1e9))]
            if len(rr) >= 20:
                out[f'{lo_}-{hi_ or "inf/none"}'] = {'n': len(rr), 'meas_over_model_rel': round(S.median(r['pel'] / r['cyc'] for r in rr) / r0, 4) if r0 else None,
                                                    'cop_median': round(S.median(r['q'] / r['pel'] for r in rr), 3),
                                                    'air_median': round(S.median(r['wxT'] for r in rr), 1)}
        return out
    res['ice_penalty_air<5'] = {'clean_ref_n': len(ref),
                                'by_next_defrost_min': bins('dfr_next', ((15, 30), (30, 60), (60, 120), (120, 240), (240, None))),
                                'by_since_defrost_min': bins('dfr_since', ((10, 25), (25, 45), (45, 90), (90, 180), (180, None)))}
    # windows: C fitted on train 15-min windows; all scored on test 15-min and 1-h windows
    rate = lambda r: DP.rate('J', r['air'], r['rh'])
    def pred_rows(rows):
        c = pool.map(_power, [(r['q'], r['flowT'], r['lpm'], r['air'], r['rh']) for r in rows], chunksize=10)
        return [dict(r, cyc=x) for r, x in zip(rows, c) if x]
    C = {}
    for Lw, nmax in ((15, a.train_windows), (60, a.train_windows // 3)):
        trw = windows(R, Lw, eps, heater, tr0, cut)
        n_all = len(trw)
        if len(trw) > nmax:
            trw = rnd.sample(trw, nmax)
        trw = pred_rows(trw)
        ka, kb = _lsq2([(r['cyc'], r['cyc'] * rate(r)) for r in trw], [r['pel'] for r in trw])
        C[Lw] = (ka, kb / ka)
        res[f'C{Lw}'] = {'k': round(ka, 4), 'd_per_defrost_per_h': round(kb / ka, 4), 'n_train': len(trw), 'n_train_all': n_all,
                         'k_no_defrost_term': round(sum(r['pel'] for r in trw) / sum(r['cyc'] for r in trw), 4)}
        if Lw == 15:
            trw15 = trw
    trw = trw15
    kC, dC = C[15]
    kC0 = res['C15']['k_no_defrost_term']
    res['C'] = res['C15']
    hp = DP.HP_KWH['J']
    variants = {
        'A': lambda r: kA * r['cyc'] + rate(r) * L * hp,
        'B': lambda r: kB * r['cyc'] + rate(r) * L * hp,
        'C15': lambda r: kC * r['cyc'] * (1 + dC * rate(r)),
        'C60': lambda r: C[60][0] * r['cyc'] * (1 + C[60][1] * rate(r)),
        'A0_no_defrost_term': lambda r: kA * r['cyc'],
        'B0_no_defrost_term': lambda r: kB * r['cyc'],
        'C0_one_factor_on_windows': lambda r: kC0 * r['cyc'],
    }
    res['train_score_15'] = {v: _cells(trw, [f(r) for r in trw])['all'] for v, f in variants.items()}
    for Lw in (15, 60):
        te = pred_rows(windows(R, Lw, eps, heater, cut, ts[-1] + 60))
        res[f'test_{Lw}'] = {v: _cells(te, [f(r) for r in te]) for v, f in variants.items()}
        res[f'test_{Lw}_n'] = len(te)
        res[f'test_{Lw}_defrosts'] = sum(r['ndef'] for r in te)
        res[f'test_{Lw}_air_median'] = round(S.median(r['air'] for r in te), 1) if te else None
        if Lw == 60:
            res['averaging_check_60'] = averaging_check(R, te, rnd, pool, a.avg_windows)
    return res


def averaging_check(R, te, rnd, pool, nmax):
    """The averaging (nonlinearity) loss: the cycle model on the 60-min averaged inputs (as scored above) against the
    mean of its 1-minute predictions over the same window's heating minutes (heat > 300 W; defrost minutes 0 here,
    their cost is the defrost term either way). Energy ratio averaged / integrated, by air band, on a sample."""
    rows = rnd.sample(te, min(nmax, len(te)))
    jobs, idx = [], []
    for k, r in enumerate(rows):
        for t in range(r['ts'], r['ts'] + 3600, 60):
            m = R[t]
            if m['heatpump_heat'] > 300 and m.get('heatpump_flowT') is not None:
                fr = m.get('heatpump_flowrate')
                lpm = fr if fr is not None and 3 < fr < 60 else r['lpm']
                jobs.append((m['heatpump_heat'] / 1000, m['heatpump_flowT'], lpm, m['wx_T'], m.get('wx_rh') or 85.0))
                idx.append(k)
    out = pool.map(_power, jobs, chunksize=50)
    integ, bad = [0.0] * len(rows), [0] * len(rows)
    for k, v in zip(idx, out):
        if v is None:
            bad[k] += 1
        else:
            integ[k] += v / 60.0
    keep = [k for k in range(len(rows)) if bad[k] <= 3]
    res = {}
    for name, f in (('all', lambda r: True), ('air<5', lambda r: r['air'] < 5), ('-2..2', lambda r: -2 <= r['air'] < 2),
                    ('air>=5', lambda r: r['air'] >= 5), ('with_defrost', lambda r: r['ndef'] > 0)):
        kk = [k for k in keep if f(rows[k])]
        if len(kk) >= 5:
            av, it = sum(rows[k]['cyc'] for k in kk), sum(integ[k] for k in kk)
            res[name] = {'n': len(kk), 'averaged_over_integrated_pct': round(100 * (av / it - 1), 2),
                         'meas_over_integrated_pct': round(100 * (sum(rows[k]['pel'] for k in kk) / it - 1), 2),
                         'meas_over_averaged_pct': round(100 * (sum(rows[k]['pel'] for k in kk) / av - 1), 2)}
    return res


def table(sid, r) -> str:
    out = [f"## unit {sid}: defrost handling A / B / C (test from {r['test_from']}, train {r['train_from']}..)", '',
           f"levels: kA {r['steady']['kA']}, kB {r['steady']['kB']}, defrost L {r['defrost_level']['level']}, "
           f"C15 k {r['C15']['k']} d {r['C15']['d_per_defrost_per_h']}, C60 k {r['C60']['k']} d {r['C60']['d_per_defrost_per_h']}; "
           f"averaging check 60 min: {json.dumps(r.get('averaging_check_60'))}", '']
    for Lw in (15, 60):
        out += [f"### {Lw}-min windows (n {r[f'test_{Lw}_n']}, defrosts {r[f'test_{Lw}_defrosts']})", '',
                '| variant | cell | n | MAPE % | energy bias % |', '|---|---|---|---|---|']
        for v, cells in r[f'test_{Lw}'].items():
            for c, x in cells.items():
                if 'mape' in x:
                    out.append(f"| {v} | {c} | {x['n']} | {x['mape']} | {x['bias_energy_pct']} |")
        out.append('')
    return '\n'.join(out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(os.path.dirname(__file__)), 'cache'))
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--test-from', default='2026-10-01')
    ap.add_argument('--train-from', default='2025-10-01')
    ap.add_argument('--steady-rows', type=int, default=6000)
    ap.add_argument('--train-windows', type=int, default=4000)
    ap.add_argument('--avg-windows', type=int, default=300)
    ap.add_argument('--profile-only', action='store_true')
    ap.add_argument('--profile-rows', type=int, default=250)
    a, _ = ap.parse_known_args(argv)
    oem.STABLE_K, oem.NO_HEATER, oem.IDLE_HEAT, oem.BACKUP_HEATER = 1.0, True, True, True
    RF = core.load()[0]
    HC = core.load_module('hardware_config')
    MH = core.load_module('measured_history')
    DP = core.load_module('defrost_plan')
    fm = HC.FittedModel()
    sid_s, spec = fm.for_model(MODEL_CODE)
    _G.update(RF=RF, p={**RF.defaults(), **spec['params'], '_newton': bool(spec.get('newton', True))}, pump=OP.pump_kw, HY=MH)
    doc = {'what': 'defrost handling: split (A), split clean-coil (B), lumped (C)', 'fitted_model': fm.header,
           'series': sid_s, 'model': MODEL_CODE, 'source': oem.ATTRIBUTION, 'units': {}}
    md = []
    with Pool(a.workers) as pool:
        for u in (int(x) for x in a.units.split(',') if x):
            try:
                doc['units'][str(u)] = r = unit(u, a, pool, DP)
                md.append(profile_md(u, r['ice_profile']))
                if not a.profile_only:
                    md.append(table(u, r))
            except Exception as e:
                import traceback
                traceback.print_exc()
                doc['units'][str(u)] = {'error': repr(e)}
            print(f'dfq {u}: ' + json.dumps(doc['units'][str(u)]), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)
    with open(os.path.join('models', a.name + '_units.md'), 'w') as f:
        f.write('\n\n'.join(md) + '\n')
    print('\n\n'.join(md))
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write('\n\n'.join(md) + '\n')


if __name__ == '__main__':
    main()
