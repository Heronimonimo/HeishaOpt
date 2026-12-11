"""Baseline: the ADR-0005 prototype (studies/adr5.py) fitted on table points only, for every Series with tables.

Per Series (ADR-0005 decision 13, Bronze): the clean coil (compressor_efficiency, efficiency_ratio_slope,
efficiency_speed_curvature, coil_ua_kw_per_k, plate_hex_water_ua_kw_per_k) fitted on the Series' own table points only
(the Model files' table_points, ADR-0006: Panasonic full load + HP KEYMARK declared points, those at the unit's lowest
setting (min_load) included as steady points;
every 3rd point per Model and source held out), each point one simulated frost cycle (decision 7); icing, the defrost
event and the recovery transferred from a related Series fitted on its own public live units (driver a: frost mass
from moisture), physically scaled (adr5.bronze). No live data of the Series itself: the start parameters are a
leave-the-Series-out joint fit (J: start_noJ.json; T-CAP J, L, M: start_onlyJ.json) or, for the table-only Series, the
shipped fitted model.

Trigger variants: 'manual' = the Series' own service-manual rule on the modelled coil temperature (where its hardware
file has one; otherwise a clock at the related Series' measured defrost rate, decision 13); 'clock' = the clock at the
measured rate of the Series' family (defrost_plan.RATE) for every Series: the defrosts where they are observed, i.e.
the effect of the known blocker (the J rule fires ~2x late on live data).

Scores: (1) held-out table points per Series: electricity at the point's heat and COP, MAPE / bias, Panasonic and
KEYMARK separately, by air band; (2) for J, T-CAP J, L and M: the public units' hourly electricity given heat and heat
given electricity (test from --test-from), MAPE / energy bias for all / -2..+2 / >=5 C, Bronze-baseline with local
heat and frost factors learned from 3 weeks against today's Silver (the shipped fitted model RC2 + defrost_plan with
the unit's factors from the same 3 weeks, and from a whole year). Aggregates only in the output (heatpumpmonitor.org
data CC BY 4.0; no KEYMARK raw values).

    python -m tools.modelbuild.studies.baseline J --group J --name BL-J --units 159,548,607,731,644,648,405
"""
from __future__ import annotations
from .. import oem_pump as OP

import argparse
import copy
import json
import math
import os
import random
import statistics as S
import time
from multiprocessing import Pool

from .. import core, oem_data as oem, registry
from . import adr5 as A

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# electricity-deviation time constants bounded at 45 min (ADR5J: they ran to the 120-min bound)
A.SERIES_P['tau_ps'] = (30.0, 10.0, 45.0)
A.SERIES_P['tau_pd'] = (15.0, 5.0, 45.0)
FREE = ('compressor_efficiency', 'efficiency_ratio_slope', 'efficiency_speed_curvature', 'coil_ua_kw_per_k',
        'plate_hex_water_ua_kw_per_k')
GROUPS = {
    'J': {'series': ['J'], 'donor': 'L', 'donor_units': [644, 648, 405], 'start': 'start_noJ.json',
          'score': [159, 548, 607, 731]},
    'TC': {'series': ['TC'], 'donor': 'J', 'donor_units': [159, 548, 607], 'start': 'start_onlyJ.json',
           'score': [229, 241, 354, 440, 682]},
    'L': {'series': ['L'], 'donor': 'J', 'donor_units': [159, 548, 607], 'start': 'start_onlyJ.json',
          'score': [405, 644, 648, 429, 672, 936]},
    'M': {'series': ['M'], 'donor': 'L', 'donor_units': [644, 648, 405], 'start': 'start_onlyJ.json',
          'score': [441, 605, 1461]},
    'Jfam': {'series': ['H', 'H5', 'HS', 'HS5', 'HS12', 'JS', 'JS5', 'K'], 'donor': 'J', 'donor_units': [159, 548, 607],
             'start': None, 'score': []},
    'TCfam': {'series': ['TC16', 'TCH', 'TCH16', 'TCHS', 'TCHS16', 'TCK'], 'donor': 'TC',
              'donor_units': [229, 354, 440, 682], 'start': None, 'score': []},
}
DONOR_UNITS = {'J': [159, 548, 607], 'L': [644, 648, 405], 'TC': [229, 354, 440, 682]}
DONOR_OF = {'J': 'L', 'TC': 'J', 'L': 'J', 'M': 'L', **{k: 'J' for k in GROUPS['Jfam']['series']},
            **{k: 'TC' for k in GROUPS['TCfam']['series']}}
START_OF = {'J': 'start_noJ.json', 'TC': 'start_onlyJ.json', 'L': 'start_onlyJ.json', 'M': 'start_onlyJ.json'}
GROUPS['unified'] = {'series': ['J', 'TC', 'L', 'M'] + GROUPS['Jfam']['series'] + GROUPS['TCfam']['series'],
                     'donor': None, 'donor_units': [], 'start': None, 'score': []}
SHARED = FREE[:3]      # unified: the compressor map per refrigerant (as joint_fit --hw-group); the sizes per Series
BANDS = (('air<=-7', lambda p: p['out'] <= -7), ('air-7..2', lambda p: -7 < p['out'] < 2),
         ('air2..7', lambda p: 2 <= p['out'] < 7), ('air>=7', lambda p: p['out'] >= 7),
         ('water<=35', lambda p: p['water'] <= 35), ('water>35', lambda p: p['water'] > 35), ('all', lambda p: True))


def _family(sid: str) -> str:
    from ..tables import DEFROST_FAMILY
    return DEFROST_FAMILY.get(sid, 'J')


def _src_kind(src: str) -> str:
    return 'panasonic' if src == 'panasonic' else 'keymark'


def _kinds(pt) -> set:
    k = {_src_kind(pt['src']), 'all'}
    if k & {'keymark'}:
        k.add('keymark_min_load' if pt.get('min_load') else 'keymark_modulating')
    return k


def min_hz_at(doc: dict, out: float):
    """The Model file's minimum compressor frequency at this outdoor temperature (frequency_limits, linear between
    the grid points, held beyond them); None if not given."""
    rows = sorted((r['outdoor_c'], r['min_hz']) for r in (doc or {}).get('frequency_limits') or []
                  if r.get('min_hz') is not None)
    if not rows:
        return None
    if out <= rows[0][0]:
        return rows[0][1]
    for (t0, h0), (t1, h1) in zip(rows, rows[1:]):
        if out <= t1:
            return h0 + (h1 - h0) * (out - t0) / (t1 - t0)
    return rows[-1][1]


def min_load_hz(rows, models_doc) -> dict:
    """At the KEYMARK min_load points (the unit at its lowest setting): the model's inferred compressor frequency
    against the Model file's min_hz there (median and range of the ratio and of both, all points, fitted and held out)."""
    pairs = []
    for r in rows:
        pt = r['pt']
        if not pt.get('min_load') or r.get('hz') is None:
            continue
        mh = min_hz_at(models_doc.get(pt['model']), pt['out'])
        pairs.append((r['hz'], mh, pt))
    if not pairs:
        return {'n': 0}
    hz = [a for a, _, _ in pairs]
    ratio = [a / b for a, b, _ in pairs if b]
    out = {'n': len(pairs), 'model_hz_median': round(S.median(hz), 1), 'model_hz_range': [round(min(hz), 1), round(max(hz), 1)]}
    mins = [b for _, b, _ in pairs if b]
    if mins:
        out.update({'file_min_hz_median': round(S.median(mins), 1), 'file_min_hz_range': [round(min(mins), 1), round(max(mins), 1)],
                    'ratio_model_over_min_median': round(S.median(ratio), 3),
                    'ratio_range': [round(min(ratio), 3), round(max(ratio), 3)]})
    out['points'] = [{'model': p['model'], 'src': p['src'], 'bin': p.get('bin'), 'out': p['out'], 'water': p['water'],
                      'model_hz': round(a, 1), 'file_min_hz': None if b is None else round(b, 1)} for a, b, p in pairs][:60]
    return out


def trigger_variant(tps, variant, DP, donor_cond, fam):
    """The table points' trigger: 'manual' keeps the Series' rule (or the clock at the family rate without one);
    'clock' the clock at the family's measured rate everywhere."""
    out = []
    for tp in tps:
        if tp is None:
            out.append(None)
            continue
        tp = dict(tp)
        r = DP.rate(fam, tp['out'], tp.get('rh', 85.0))
        clock = 60.0 / r if r and r > 1e-3 else None
        has_rule = tp['line'] > -90
        if variant == 'clock' or not has_rule:
            tp['line'] = -99.0
            tp['cond'] = {**tp['cond'], 'auto_force_after_h': None}
            tp['clock_min'] = clock
        out.append(tp)
    return out


def table_errors(M, tps, pts):
    """Per point (elec %, COP %) of the frost-cycle average at the point's heat, or None (unsolved)."""
    rows = []
    for pt, tp in zip(pts, tps):
        r = A.table_pred(M, tp) if tp is not None else None
        if r is None:
            rows.append({'pt': pt, 'e': None})
            continue
        e = 100.0 * (r[0] - pt['pin']) / pt['pin']
        rows.append({'pt': pt, 'e': e, 'cop': 100.0 * (pt['pin'] / r[0] - 1.0), 'cycle': r[2], 'hz': r[1]})
    return rows


def summarise(rows):
    """Per source kind and band: MAPE / bias of electricity and COP (the baseline), with today's raw reference table
    ('raw', as the integration runs it, the point's own cell left out) and the shipped fitted model ('ship': steady
    cycle + the integration's defrost model) on the same points where they solve."""
    out = {}
    for kind in ('panasonic', 'keymark', 'keymark_modulating', 'keymark_min_load', 'all'):
        for band, f in BANDS:
            rr = [x for x in rows if kind in _kinds(x['pt']) and f(x['pt'])]
            if not rr:
                continue
            ok = [x for x in rr if x['e'] is not None]
            c = {'n': len(rr), 'unsolved': len(rr) - len(ok)}
            if ok:
                c.update({'elec_mape': round(S.fmean(abs(x['e']) for x in ok), 2),
                          'elec_bias': round(S.fmean(x['e'] for x in ok), 2),
                          'cop_mape': round(S.fmean(abs(x['cop']) for x in ok), 2),
                          'cop_bias': round(S.fmean(x['cop'] for x in ok), 2)})
            for k in ('raw', 'ship'):
                v = [x[k] for x in rr if x.get(k) is not None]
                if v:
                    c[k + '_elec_mape'] = round(S.fmean(abs(y) for y in v), 2)
                    c[k + '_elec_bias'] = round(S.fmean(v), 2)
                    c[k + '_n'] = len(v)
            out[f'{kind}|{band}'] = c
    return out


def flatten(p, sid, RF):
    """A copy of p with the Series' own "name@group" / "name@series" entries folded into the shared names (and the
    other hardware's entries dropped), so the free parameters act on this Series (the Model-level ones are kept)."""
    chain = [RF.GROUP_OF.get(sid)] if RF.GROUP_OF.get(sid) else []
    chain.append(sid)
    q = {k: v for k, v in p.items() if '@' not in k}
    for h in chain:
        for k, v in p.items():
            if k.endswith('@' + h):
                q[k[:-len(h) - 1]] = v
    models = {m for m, s_ in RF.SERIES_OF.items() if s_ == sid}
    for k, v in p.items():
        if '@' in k and k.split('@', 1)[1] in models:
            q[k] = v
    return q


def free_for(p, model, RF):
    """The free parameters and their bounds for this Series: FREE, with the plate exchanger as its UA per m² where the
    hardware gives the area (cycle_model.for_hw then computes plate_hex_water_ua_kw_per_k from it)."""
    from ..start_values import FREE as SVF
    free = list(FREE)
    bounds = {n: SVF.get(n, RF.PARAMS[n][1:3]) for n in FREE}
    area = RF.for_hw(dict(p), model).get('plate_hex_area_m2')
    if area:
        n = 'plate_hex_ua_per_area_kw_per_k_m2'
        lo, hi = bounds['plate_hex_water_ua_kw_per_k']
        free[-1] = n
        bounds[n] = (lo / area, hi / area)
    return free, bounds


def lm_tables(Mt, fitpts, p0, prep, log, iters, free, bounds):
    """LM on the free parameters over the fit points' frost-cycle residuals (5 % scale, Huber); prep(p) -> table points."""
    RF = A._G['RF']

    def cost(pc):
        r = []
        for tp in prep(pc):
            if tp is None:
                r.append(3.0)
                continue
            pr = A.table_pred(Mt, tp)
            r.append(3.0 if pr is None else (pr[0] - tp['pin']) / tp['pin'] / 0.05)
        return [x * A.huber_w(x) for x in r]
    pcur, lam = dict(p0), 1e-2
    hist = []
    for it in range(iters):
        r0 = cost(pcur)
        c0 = sum(x * x for x in r0)
        J = []
        for n in free:
            v = pcur[n]
            h = 1e-3 * max(abs(v), 0.05)
            lo, hi = bounds[n]
            if v + h > hi:
                h = -h
            pcur[n] = v + h
            J.append([(x - y) / h for x, y in zip(cost(pcur), r0)])
            pcur[n] = v
        m = len(free)
        JtJ = [[sum(J[i][k] * J[j][k] for k in range(len(r0))) for j in range(m)] for i in range(m)]
        Jtr = [sum(J[i][k] * r0[k] for k in range(len(r0))) for i in range(m)]
        ok, c1 = False, c0
        for _ in range(8):
            Am = [[JtJ[i][j] + (lam * (JtJ[i][i] + 1e-9) if i == j else 0.0) for j in range(m)] for i in range(m)]
            d = A.solve_lin(Am, [-x for x in Jtr])
            if d is None:
                lam *= 10
                continue
            old = dict(pcur)
            for n, dv in zip(free, d):
                lo, hi = bounds[n]
                pcur[n] = min(hi, max(lo, pcur[n] + dv))
            c1 = sum(x * x for x in cost(pcur))
            if c1 < c0:
                lam = max(1e-6, lam / 5)
                ok = True
                break
            pcur = old
            lam *= 8
        hist.append(round(c1 if ok else c0, 2))
        log(f'  table fit it {it}: {c0:.1f} -> {(c1 if ok else c0):.1f}')
        if not ok or (c0 - c1) / max(1e-9, c0) < 1e-4:
            break
    at_b = []
    for n in free:
        lo, hi = bounds[n]
        if abs(pcur[n] - lo) < 1e-6 or abs(pcur[n] - hi) < 1e-6:
            at_b.append(f'{n}={pcur[n]:.4g} [{lo}, {hi}]')
    return pcur, {'cost': hist, 'at_bounds': at_b, 'params_free': {k: round(pcur[k], 5) for k in free},
                  'start_free': {k: round(p0[k], 5) for k in free}}


def lm_unified(setups, var, prep_for, log, iters):
    """One table-only fit across all Series: SHARED parameters one value per refrigerant (the compressor map), the
    others (coil, plate exchanger) per Series; LM with a residual block per Series, recomputed only where a parameter
    acts. Starts: the shared value = the mean of the group's starts."""
    RF = A._G['RF']
    pc = {sid: dict(su['p0']) for sid, su in setups.items()}
    refr = {}
    for sid, su in setups.items():
        refr.setdefault(su['refrigerant'], []).append(sid)
    names = []                                      # (label, parameter, [series])
    for r, ss in sorted(refr.items()):
        for n in SHARED:
            names.append((f'{n}@{r}', n, ss))
            v = S.fmean(pc[sid][n] for sid in ss)
            for sid in ss:
                pc[sid][n] = v
    for sid in setups:
        for n in setups[sid]['free'][len(SHARED):]:
            names.append((f'{n}@{sid}', n, [sid]))
    preps = {sid: prep_for(sid, var) for sid in setups}

    def block(sid):
        r = []
        for tp in preps[sid](pc[sid]):
            if tp is None:
                r.append(3.0)
                continue
            pr = A.table_pred(setups[sid]['Mt'], tp)
            r.append(3.0 if pr is None else (pr[0] - tp['pin']) / tp['pin'] / 0.05)
        return [x * A.huber_w(x) for x in r]

    def vec(bl):
        return [x for sid in setups for x in bl[sid]]

    def setv(label_n, ss, v):
        lo, hi = setups[ss[0]]['bounds'][label_n]
        v = min(hi, max(lo, v))
        for sid in ss:
            pc[sid][label_n] = v
    lam, hist = 1e-2, []
    for it in range(iters):
        t0 = time.time()
        base = {sid: block(sid) for sid in setups}
        r0 = vec(base)
        c0 = sum(x * x for x in r0)
        J = []
        for _, n, ss in names:
            v = pc[ss[0]][n]
            h = 1e-3 * max(abs(v), 0.05)
            lo, hi = setups[ss[0]]['bounds'][n]
            if v + h > hi:
                h = -h
            setv(n, ss, v + h)
            bl = dict(base)
            for sid in ss:
                bl[sid] = block(sid)
            J.append([(x - y) / h for x, y in zip(vec(bl), r0)])
            setv(n, ss, v)
        m = len(names)
        JtJ = [[sum(a_ * b_ for a_, b_ in zip(J[i], J[j])) for j in range(m)] for i in range(m)]
        Jtr = [sum(a_ * b_ for a_, b_ in zip(J[i], r0)) for i in range(m)]
        ok, c1 = False, c0
        for _ in range(8):
            Am = [[JtJ[i][j] + (lam * (JtJ[i][i] + 1e-9) if i == j else 0.0) for j in range(m)] for i in range(m)]
            d = A.solve_lin(Am, [-x for x in Jtr])
            if d is None:
                lam *= 10
                continue
            old = {sid: dict(p) for sid, p in pc.items()}
            for (_, n, ss), dv in zip(names, d):
                setv(n, ss, pc[ss[0]][n] + dv)
            c1 = sum(x * x for x in vec({sid: block(sid) for sid in setups}))
            if c1 < c0:
                lam = max(1e-6, lam / 5)
                ok = True
                break
            for sid in pc:
                pc[sid] = old[sid]
            lam *= 8
        hist.append(round(c1 if ok else c0, 2))
        log(f'  unified table fit it {it}: {c0:.1f} -> {(c1 if ok else c0):.1f} ({time.time() - t0:.0f} s)')
        if not ok or (c0 - c1) / max(1e-9, c0) < 1e-4:
            break
    at_b, by_s = [], {}
    for label, n, ss in names:
        lo, hi = setups[ss[0]]['bounds'][n]
        v = pc[ss[0]][n]
        if abs(v - lo) < 1e-6 or abs(v - hi) < 1e-6:
            at_b.append(f'{label}={v:.4g} [{lo}, {hi}]')
            for sid in ss:
                by_s.setdefault(sid, []).append(f'{label}={v:.4g} [{lo}, {hi}]')
    return pc, {'cost': hist, 'at_bounds': at_b, 'at_bounds_by_series': by_s,
                'shared': {label: round(pc[ss[0]][n], 5) for label, n, ss in names if n in SHARED},
                'refrigerant_groups': refr}


def transfer(Md, pT, pD):
    """The donor's ADR-5 parts on the target hardware, physically scaled (as adr5.bronze)."""
    RF = A._G['RF']
    Mt = A.Model(Md.driver)
    Mt.s = dict(Md.s)
    air = pT.get('coil_airflow_520rpm_m3_per_s', RF.AIR_520) / pD.get('coil_airflow_520rpm_m3_per_s', RF.AIR_520)
    try:
        rT, rD = (RF.heating(p, 45.0, 30.0, 15.0, 0.0, 85.0) for p in (pT, pD))
        pr, hr = rT.power_kw / rD.power_kw, rT.heat_kw / rD.heat_kw
    except Exception:  # noqa: BLE001
        pr = hr = 1.0
    Mt.P_def = Md.P_def * pr
    Mt.d0, Mt.d1 = Md.d0, Md.d1 / max(0.2, pr)
    Mt.s['e0'] = Md.s['e0'] * air
    for k in ('a_qs', 'a_qd'):
        Mt.s[k] = Md.s[k] * hr
    Mt.norm = Md.norm * air
    return Mt, {'airflow_ratio': round(air, 4), 'power_ratio_45Hz': round(pr, 4), 'heat_ratio_45Hz': round(hr, 4)}


def unit_cells(ws, fn, key):
    preds = [fn(w) for w in ws]
    return A.cells(ws, preds, key)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--group', required=True, choices=sorted(GROUPS))
    ap.add_argument('--series-only', default='', help='only these Series of the group (comma separated)')
    ap.add_argument('--units', default='')
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(HERE, 'cache'))
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--driver', default='a')
    ap.add_argument('--train-from', default='2025-10-01')
    ap.add_argument('--train-to', default='2026-10-01')
    ap.add_argument('--test-from', default='2026-10-22')
    ap.add_argument('--holdout', type=int, default=3)
    ap.add_argument('--rows', type=int, default=2000)
    ap.add_argument('--local-rows', type=int, default=600)
    ap.add_argument('--max-intervals', type=int, default=600)
    ap.add_argument('--max-stops', type=int, default=800)
    ap.add_argument('--max-windows', type=int, default=1500)
    ap.add_argument('--steady-rows', type=int, default=2000)
    ap.add_argument('--iters', type=int, default=10)
    ap.add_argument('--outer-fit', type=int, default=3)
    ap.add_argument('--tf-iters', type=int, default=10)
    ap.add_argument('--share-live', type=float, default=0.7)
    ap.add_argument('--share-tables', type=float, default=0.3)
    ap.add_argument('--share-interval', type=float, default=0.2)
    ap.add_argument('--free-trigger-offset', action='store_true')
    ap.add_argument('--local-windows', default='2026-01-05:2026-01-26,2026-10-01:2026-10-22')
    ap.add_argument('--variants', default='manual,clock')
    ap.add_argument('--no-donor', action='store_true', help='smoke test: the default ADR-5 parts, no donor fit')
    ap.add_argument('--no-live', action='store_true', help='tables only (the live scoring of step 3 left out)')
    a, _ = ap.parse_known_args(argv)
    t_start = time.time()
    G = GROUPS[a.group]
    oem.STABLE_K, oem.NO_HEATER, oem.IDLE_HEAT, oem.BACKUP_HEATER = 1.0, True, True, True
    RF = core.load()[0]
    HC = core.load_module('hardware_config')
    MH = core.load_module('measured_history')
    DP = core.load_module('defrost_plan')
    from .. import tables as TB
    from ..start_values import _split
    fm = HC.FittedModel()
    _, spec = fm.for_model('MDC07J3E5')
    p_ship = {**RF.defaults(), **spec['params'], '_newton': bool(spec.get('newton', True))}
    reg = registry.by_id()
    model_of = lambda u: reg[u]['model']
    series_models = HC.load_series()
    models_all = HC.load_models()
    A._G.update(RF=RF, MH=MH, HY=MH, pump=OP.pump_kw, cache=a.cache, holdout=set())
    rnd = random.Random(0)
    tr0, tr1, cut = A._ts(a.train_from), A._ts(a.train_to), A._ts(a.test_from)
    cond_of = lambda hw: HC.deice_condition(HC.resolve(models_all[hw], series_models[RF.SERIES_OF.get(hw, hw)]))
    log = lambda m: print(m, flush=True)
    pool = Pool(a.workers)

    def pool_grids(jobs):
        return {k: g for k, g in pool.map(A._grid_task, jobs, chunksize=4) if g is not None}

    def p_ship_for(sid_or_model):
        """The shipped fitted model's parameters for this Model (its Series group in fitted_model.yaml)."""
        r = fm.for_model(sid_or_model)
        if r is None:
            return {**RF.for_hw(p_ship, sid_or_model), '_newton': True}
        return {**RF.defaults(), **r[1]['params'], '_newton': True}

    doc = {'what': f'Baseline (ADR-0005 prototype on table points only), group {a.group}', 'group': G,
           'fitted_model': fm.header, 'source': oem.ATTRIBUTION, 'args': vars(a),
           'bounds_changed': {'tau_ps': [10.0, 45.0], 'tau_pd': [5.0, 45.0]}}

    # ---------------- 1. the donor Series: their ADR-5 parts on their own public live units (shipped clean coil)
    def donor_fit(dsid, dunits):
        t0 = time.time()
        DUs = {}
        for u in ([] if a.no_donor else dunits):
            try:
                DUs[u] = A.prep_unit(u, a, p_ship_for(model_of(u)), cond_of(model_of(u)), dsid, DP, MH, RF)
                log(f'donor unit {u}: {len(DUs[u].t)} minutes, {len(DUs[u].eps)} defrosts')
            except Exception as e:  # noqa: BLE001
                log(f'donor unit {u}: {e!r}')
        Md = A.Model(a.driver)
        rows, eps, stops, ivs = [], [], [], []
        for u, U in DUs.items():
            sel, _ = A.pick_rows(U, tr0, tr1, a.rows, rnd)
            rows += A.make_rows(U, sel, pool_grids(A.row_jobs(U, sel, u)))
            eps += A.ep_set(U, tr0, tr1)
            stops += A.stop_set(U, tr0, tr1, a.max_stops, rnd)
            ivs += A.iv_set(U, tr0, tr1, a.max_intervals, rnd)
        Md.P_def = S.median(e['Pm'] for e in eps) if eps else 1.0
        log(f'donor {dsid}: rows {len(rows)}, defrosts {len(eps)}, stops {len(stops)}, intervals {len(ivs)}')
        at_b = []
        if DUs:
            fit_d = A.fit_series(Md, DUs, (rows, eps, stops, ivs), [], a, log)
            at_b = A.at_bounds(Md, fit_d)
        xs = [(Md.mfrost(e['u'], e['ma'], e['mb']), e['D']) for e in eps]
        if len(xs) > 10:
            mx, my = S.fmean(x for x, _ in xs), S.fmean(y for _, y in xs)
            vx = sum((x - mx) ** 2 for x, _ in xs)
            Md.d1 = sum((x - mx) * (y - my) for x, y in xs) / vx if vx > 0 else 0.0
            Md.d0 = my - Md.d1 * mx
        durs = sorted(e['D'] for e in eps)
        if durs and (Md.d1 < 0 or not 2.0 <= Md.d0 <= 15.0):     # an implausible regression: the median duration
            Md.d0, Md.d1 = S.median(durs), 0.0
        info = {'durations_min_q25_50_75': [round(durs[int(q * (len(durs) - 1))], 1) for q in (0.25, 0.5, 0.75)] if durs else None,
                'series': dsid, 'units': list(DUs), 'params': Md.dump(), 'at_bounds': at_b,
                'intervals_train': A.interval_report(Md, DUs, ivs, _family(dsid), DP, {}).get('all') if DUs else None,
                'seconds': round(time.time() - t0)}
        log(f'donor {dsid}: ' + json.dumps(info['params']['series']))
        return Md, p_ship_for(model_of(dunits[0])), info

    sids = [x for x in G['series'] if not a.series_only or x in a.series_only.split(',')]
    donors = {}
    for sid in sids:
        dsid = DONOR_OF[sid] if a.group == 'unified' else G['donor']
        if dsid not in donors:
            donors[dsid] = donor_fit(dsid, DONOR_UNITS[dsid])
    doc['donors'] = {k: v[2] for k, v in donors.items()}
    doc['donor'] = next(iter(doc['donors'].values()))

    # ---------------- 2. per Series: the clean coil on its table points only
    def start_of(sid, ms):
        f = START_OF.get(sid) if a.group == 'unified' else G['start']
        if not f:
            return p_ship_for(ms[0]), 'shipped'
        with open(os.path.join(HERE, f)) as fh:
            return {**RF.defaults(), **RF.from_legacy(json.load(fh)['params']), '_newton': True}, f
    variants = [v for v in a.variants.split(',') if v]
    res_series, fitted, setups = {}, {}, {}
    for sid in sids:
        ms = [m for m in series_models[sid].get('models') or [] if m in models_all]
        pts = TB.panasonic_points(ms) + TB.keymark_points(ms)
        if not pts:
            res_series[sid] = {'n_points': 0}
            continue
        fitp, held = _split(pts, a.holdout)
        for x in fitp:
            x['held'] = False
        for x in held:
            x['held'] = True
        fam = _family(sid)
        p0, start_name = start_of(sid, ms)
        p0 = flatten(p0, sid, RF)
        free, bounds = free_for(p0, ms[0], RF)
        dsid = DONOR_OF[sid] if a.group == 'unified' else G['donor']
        Md, pD, _ = donors[dsid]
        Mt, tr = transfer(Md, {**RF.for_hw(p0, ms[0]), '_newton': True}, pD)
        setups[sid] = {'free': free, 'bounds': bounds, 'ms': ms, 'fitp': fitp, 'allp': fitp + held, 'fam': fam, 'p0': p0, 'Mt': Mt,
                       'refrigerant': HC.value(series_models[sid].get('refrigerant'))}
        res_series[sid] = {'models': ms, 'family_rate': fam, 'donor': dsid, 'refrigerant': setups[sid]['refrigerant'],
                           'n_points': {'fit': len(fitp), 'held_out': len(held),
                                        'panasonic': sum(1 for x in pts if x['src'] == 'panasonic'),
                                        'keymark': sum(1 for x in pts if x['src'] != 'panasonic')},
                           'trigger_rule': bool(cond_of(ms[0]).get('pipe_line_c')), 'transfer': tr, 'start': start_name}

    def prep_for(sid, var):
        su = setups[sid]

        def prep(pc, subset=None):
            subset = su['fitp'] if subset is None else subset
            pc = dict(pc)        # a new object: cycle_model.for_hw caches per dict identity (in-place changes are not seen)
            tps = A.table_prep(subset, lambda hw: {**RF.for_hw(pc, hw), '_newton': True}, cond_of, su['fam'], DP, MH,
                               pool_grids, f'{sid}-{var}')
            return trigger_variant(tps, var, DP, None, su['fam'])
        return prep

    def score(sid, var, pfit, info, t0):
        su = setups[sid]
        prep, allp, Mt = prep_for(sid, var), su['allp'], su['Mt']
        start_rows = table_errors(Mt, prep(su['p0'], allp), allp)
        rows_ = table_errors(Mt, prep(pfit, allp), allp)
        hold_rows = [r for r in rows_ if r['pt']['held']]
        held_cells = {}
        for r in hold_rows:
            if r['pt']['src'] == 'panasonic':
                held_cells.setdefault(r['pt']['model'], set()).add((r['pt']['out'], r['pt']['water']))
        for r in rows_:
            pt = r['pt']
            try:
                r['raw'] = TB.raw_residual_pct(pt, held_cells) if pt['held'] else None
            except Exception:  # noqa: BLE001
                r['raw'] = None
            try:
                r['ship'] = TB.residual_pct(RF, p_ship_for(pt['model']), pt)
            except Exception:  # noqa: BLE001
                r['ship'] = None
        cyc = [r['cycle'] for r in rows_ if isinstance(r.get('cycle'), dict)]
        out = {**info, 'seconds': round(time.time() - t0),
               'held_out': summarise(hold_rows), 'fit_points': summarise([r for r in rows_ if not r['pt']['held']]),
               'start_held_out': summarise([r for r in start_rows if r['pt']['held']]),
               'by_climate_held_out': {c: summarise([r for r in hold_rows if r['pt']['src'] == c]).get('all|all')
                                       for c in sorted({r['pt']['src'] for r in hold_rows})},
               'min_load_hz': min_load_hz(rows_, models_all),
               'median_cycle_interval_min': round(S.median(c['interval_min'] for c in cyc), 1) if cyc else None,
               'cycles': [{'model': r['pt']['model'], 'src': r['pt']['src'], 'out': r['pt']['out'],
                           'water': r['pt']['water'], 'interval_min': r['cycle']['interval_min'],
                           'defrost_min': r['cycle']['defrost_min']}
                          for r in rows_ if isinstance(r.get('cycle'), dict) and r['pt']['out'] in (-7.0, 2.0, 7.0)][:40]}
        log(f'{sid} {var}: held-out ' + json.dumps(out['held_out'].get('all|all')))
        return out

    for var in variants:
        if a.group == 'unified':
            t0 = time.time()
            pfits, uinfo = lm_unified(setups, var, prep_for, log, a.tf_iters)
            doc.setdefault('unified', {})[var] = uinfo
            for sid in setups:
                res_series[sid][var] = score(sid, var, pfits[sid], {'params_free': {k: round(pfits[sid][k], 5) for k in setups[sid]['free']},
                                                                     'at_bounds': uinfo['at_bounds_by_series'].get(sid, []),
                                                                     'start_free': {k: round(setups[sid]['p0'][k], 5) for k in setups[sid]['free']}}, t0)
                fitted[(sid, var)] = (pfits[sid], setups[sid]['Mt'])
        else:
            for sid, su in setups.items():
                t0 = time.time()
                pfit, info = lm_tables(su['Mt'], su['fitp'], su['p0'], prep_for(sid, var), log, a.tf_iters, su['free'],
                                       su['bounds'])
                res_series[sid][var] = score(sid, var, pfit, info, t0)
                fitted[(sid, var)] = (pfit, su['Mt'])
    doc['series'] = res_series

    # ---------------- 3. the public live units of the Series: Bronze baseline vs today's Silver
    units = [] if a.no_live else [u for u in G['score'] if u in reg]
    if units:
        sid = G['series'][0]
        fam = _family(sid)
        hp = DP.HP_KWH.get(fam, 0.25)
        Us = {}
        for u in units:
            try:
                Us[u] = A.prep_unit(u, a, p_ship_for(model_of(u)), cond_of(model_of(u)), fam, DP, MH, RF)
                log(f'unit {u}: {len(Us[u].t)} minutes, {len(Us[u].eps)} defrosts')
            except Exception as e:  # noqa: BLE001
                log(f'unit {u}: {e!r}')
        W, wjobs = [], []
        for u, U in Us.items():
            allw = A.windows_all(U, cut, U.last + 60)
            allw = rnd.sample(allw, min(len(allw), a.max_windows))
            for i0 in allw:
                w = A.window_obj(U, i0, 'all_hours')
                if w is None:
                    continue
                W.append(w)
                wjobs.append(((u, i0), U.p, w['ret'], w['lpm'], w['air'], w['rh'], None, 'Q', max(0.3, w['q_run']),
                              (0.5, 0.65, 0.8, 0.9, 1.0, 1.12, 1.3, 1.55)))
        gs = pool_grids(wjobs)
        for w in W:
            w['g_ship'] = gs.get((w['u'], w['i0']))
        W = [w for w in W if w['g_ship'] is not None]
        log(f'test windows: {len(W)}')
        Afull = {u: A.a_factors(U, tr0, tr1, U.p, fam, DP, pool, a.steady_rows, rnd) for u, U in Us.items()}
        live = {'units': {str(u): {'model': model_of(u), 'windows': sum(1 for w in W if w['u'] == u)} for u in Us},
                'test_from': a.test_from}
        for var in variants:
            pfit, Mt = fitted[(sid, var)]
            Ub = {}
            for u, U in Us.items():
                Ub[u] = copy.copy(U)
                Ub[u].p = {**RF.for_hw(pfit, model_of(u)), '_newton': True}
            jobs = [((w['u'], w['i0']), Ub[w['u']].p, *j[2:]) for w, j in zip(W, [x for x in wjobs if gs.get(x[0])])]
            gb = pool_grids(jobs)
            Wb = [dict(w, g=gb[(w['u'], w['i0'])]) for w in W if gb.get((w['u'], w['i0']))]
            for win in a.local_windows.split(','):
                lo_, hi_ = (A._ts(x) for x in win.split(':'))
                M2 = copy.deepcopy(Mt)
                keep_share = a.share_interval
                lf = {}
                for u in Ub:
                    a.share_interval = keep_share if cond_of(model_of(u)).get('pipe_line_c') else 0.0
                    lf[u] = A.local_factors(M2, Ub, Ub[u], lo_, hi_, a, pool_grids, rnd, log)
                a.share_interval = keep_share
                Aw = {u: A.a_factors(U, lo_, hi_, U.p, fam, DP, pool, 600, rnd) for u, U in Us.items()}
                fns = {
                    'bronze_baseline': lambda w, m: A.adr_window(M2, Ub[w['u']], w, m),
                    'silver_RC2_3w': lambda w, m: A.a_window(dict(w, g=w['g_ship']), Aw[w['u']]['kA'], Aw[w['u']]['L'], fam, DP, hp, m),
                    'silver_RC2_year': lambda w, m: A.a_window(dict(w, g=w['g_ship']), Afull[w['u']]['kA'], Afull[w['u']]['L'], fam, DP, hp, m),
                    'silver_RC2_no_defrost_term': lambda w, m: A.a_window(dict(w, g=w['g_ship']), Aw[w['u']]['kA'], 1.0, fam, DP, hp, m, False),
                }
                sc = {}
                for grp in ['all'] + [str(u) for u in Ub]:
                    ws = [w for w in Wb if grp == 'all' or str(w['u']) == grp]
                    if not ws:
                        continue
                    sc[grp] = {'n': len(ws)}
                    for v, fn in fns.items():
                        sc[grp][v] = {'elec': unit_cells(ws, lambda w: fn(w, 'P'), 'pel'),
                                      'heat': unit_cells(ws, lambda w: fn(w, 'Q'), 'q')}
                ivs_test = []
                for u in Ub:
                    ivs_test += A.iv_set(Ub[u], cut, Ub[u].last + 60, 400, rnd)
                live[f'{var}|{win}'] = {
                    'local_factors': {str(u): v for u, v in lf.items()},
                    'silver_factors_3w': {str(u): {k: round(x, 4) if isinstance(x, float) else x for k, x in f.items()} for u, f in Aw.items()},
                    'scores': sc,
                    'intervals_test': A.interval_report(M2, Ub, ivs_test, fam, DP, {u: f['L'] for u, f in Aw.items()}).get('all')}
                log(f'live {var} {win}: ' + json.dumps({k: sc['all'][k]['elec'].get('all') for k in fns}))
        live['silver_factors_year'] = {str(u): {k: round(x, 4) if isinstance(x, float) else x for k, x in f.items()} for u, f in Afull.items()}
        doc['live'] = live
    doc['runtime_s'] = round(time.time() - t_start)
    pool.close()
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1, default=str)
    md = summary_md(doc)
    with open(os.path.join('models', a.name + '_units.md'), 'w') as f:
        f.write(md)
    print(md)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write(md)


def _c(c, k='mape', b='bias_energy_pct'):
    return '-' if not c or k not in c else f"{c[k]:.1f} / {c[b]:+.1f}"


def summary_md(doc):
    L = [f"## {doc['what']}", '', f"runtime {doc.get('runtime_s')} s", '',
         *[f"donor {d['series']} (units {d['units']}) params: " + json.dumps(d['params']['series']) +
           '; at bounds: ' + json.dumps(d['at_bounds']) for d in doc['donors'].values()], '']
    for var, u in (doc.get('unified') or {}).items():
        L += [f"unified {var}: shared {json.dumps(u['shared'])}; at bounds {json.dumps(u['at_bounds'])}; cost {u['cost']}", '']
    for sid, R in doc['series'].items():
        if not R.get('n_points'):
            continue
        L += [f"### {sid}: points {json.dumps(R['n_points'])}, own trigger rule {R['trigger_rule']}, start {R['start']}", '']
        for var in [k for k in R if k in ('manual', 'clock')]:
            x = R[var]
            L += [f"**{var}**: free {json.dumps(x['params_free'])}; at bounds {json.dumps(x['at_bounds'])}", '',
                  '| held-out | n | elec MAPE / bias | COP MAPE / bias | train elec | start elec | raw table elec | shipped elec |',
                  '|---|---|---|---|---|---|---|---|']
            for k, c in x['held_out'].items():
                s0, tr = x['start_held_out'].get(k), x['fit_points'].get(k)
                L.append(f"| {k} | {c['n']} ({c['unsolved']} unsolved) | {_c(c, 'elec_mape', 'elec_bias')} | "
                         f"{_c(c, 'cop_mape', 'cop_bias')} | {_c(tr, 'elec_mape', 'elec_bias')} | {_c(s0, 'elec_mape', 'elec_bias')} | "
                         f"{_c(c, 'raw_elec_mape', 'raw_elec_bias')} | {_c(c, 'ship_elec_mape', 'ship_elec_bias')} |")
            mh = {k: v for k, v in (x.get('min_load_hz') or {}).items() if k != 'points'}
            L += ['', 'min_load points, model Hz vs the Model file min_hz: ' + json.dumps(mh)]
            L.append('')
    lv = doc.get('live')
    if lv:
        L += ['### Live (hourly, test from ' + lv['test_from'] + ')', '']
        for k, v in lv.items():
            if '|' not in k:
                continue
            L += [f'**{k}** — MAPE % / energy bias %', '',
                  '| units | variant | elec all | elec -2..2 | elec >=5 | heat all | heat -2..2 | heat >=5 |',
                  '|---|---|---|---|---|---|---|---|']
            for grp, sc in v['scores'].items():
                for var, c in sc.items():
                    if var == 'n':
                        continue
                    e, h = c['elec'], c['heat']
                    L.append(f"| {grp} (n {sc['n']}) | {var} | {_c(e.get('all'))} | {_c(e.get('-2..2'))} | "
                             f"{_c(e.get('air>=5'))} | {_c(h.get('all'))} | {_c(h.get('-2..2'))} | {_c(h.get('air>=5'))} |")
            L += ['', 'local factors: ' + json.dumps(v['local_factors']), 'intervals: ' + json.dumps(v['intervals_test']), '']
    return '\n'.join(L) + '\n'


if __name__ == '__main__':
    main()
