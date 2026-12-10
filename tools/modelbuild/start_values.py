"""Stage 1: fit the series' hardware model on the service manual's capacity tables (all variants together).
Free: what a full-load table can identify (compressor efficiency level and its pressure-ratio slope, the outdoor coil,
the plate condenser); everything else from the series prior (generic building blocks: part load, humidity, frost).

    python -m tools.modelbuild.start_values J        (from the repository root)

--anchored: a Series without public monitored units (the H generation): start from the shipped fitted model
(hardware/fitted_model.yaml) with the label's hardware (Series and Model files: refrigerant, displacement, fans, plate
exchanger) and free only what the fitted model keeps per hardware (--free, default compressor efficiency, outdoor coil
and plate exchanger), so the result can join the fitted model as per_hardware entries. The table errors before and
after are reported per Model. As a job of a fit round (module start_values): --label picks the build label (the round's
series is the positional argument) and --name the output file; other job arguments are ignored.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics as S
import time

from . import core
from .units import SERIES

FREE = {'compressor_efficiency': (0.6, 0.98), 'efficiency_ratio_slope': (-0.3, 0.3), 'efficiency_speed_curvature': (0.0, 0.6), 'coil_ua_kw_per_k': (0.3, 3.0), 'plate_hex_water_ua_kw_per_k': (2.0, 20.0)}
HEAT_MAX_OUT = 15.0   # table rows warmer than this (25 °C) are outside the heating range: left out (one 5 kW point is an outlier)


ANCHORED_FREE = ('compressor_efficiency', 'coil_ua_kw_per_k', 'plate_hex_water_ua_kw_per_k')


def _errors(RF, FIT, p: dict, models, per_model_hw: bool) -> dict:
    """Per Model: (outdoor, water, power error %, Hz) at every table point and the warm points' mean |error|; with
    per_model_hw the Model file's own constants (fan airflow etc.) on top of p."""
    rep = {}
    for mdl in models:
        q = RF.for_hw(p, mdl) if per_model_hw else p
        errs = []
        for pt in FIT.table_points((mdl,), warm_only=False):
            try:
                hz = RF.hz_for_heat(q, pt['cap'], pt['ret'], pt['lpm'], pt['out'], 85.0, pt['fan'])
                pw = None if hz is None else RF.heating(q, hz, pt['ret'], pt['lpm'], pt['out'], 85.0, pt['fan']).power_kw
            except (OverflowError, ValueError, ZeroDivisionError):   # the cycle did not solve
                pw = None
            if pw is None:
                errs.append((pt['out'], pt['water'], None, None))
                continue
            errs.append((pt['out'], pt['water'], round(100 * (pw - pt['pin']) / pt['pin'], 1), round(hz, 1)))
        warm_e = [e[2] for e in errs if e[2] is not None and 2 < e[0] <= HEAT_MAX_OUT]
        cold_e = [e[2] for e in errs if e[2] is not None and e[0] <= 2]
        rep[mdl] = {'points': errs, 'warm_mean_abs_pct': round(S.mean(abs(x) for x in warm_e), 2) if warm_e else None,
                    'cold_mean_abs_pct': round(S.mean(abs(x) for x in cold_e), 2) if cold_e else None,
                    'unsolved': sum(1 for e in errs if e[2] is None)}
    return rep


def _bounds(spec: str) -> dict:
    """'name=lo:hi,...' → {name: (lo, hi)}."""
    out = {}
    for part in filter(None, (spec or '').split(',')):
        k, _, r = part.partition('=')
        lo, _, hi = r.partition(':')
        out[k.strip()] = (float(lo), float(hi))
    return out


def anchored(a, RF, FIT) -> None:
    """Fit the label's per-hardware parameters on its tables, the shared physics as shipped (see the module doc)."""
    HC = core.load_module('hardware_config')
    ser = SERIES[a.label]
    fm = HC.FittedModel()
    if not fm.ok:
        raise SystemExit('fitted model refused: ' + '; '.join(fm.problems))
    shared = {k: v for k, v in fm.params.items() if '@' not in k}
    start = RF.for_hw(shared, ser['hw_name'])          # the label's hardware constants folded in (flat set)
    free = [x for x in (a.free.split(',') if a.free else ANCHORED_FREE) if x]
    bounds = {**FREE, 'compressor_efficiency': (0.5, 0.98), **_bounds(a.bounds)}
    unpin = {**{k: (start.get(k, v[0]), start.get(k, v[0])) for k, v in RF.PARAMS.items() if k not in free},
             **{k: bounds.get(k, RF.PARAMS[k][1:3]) for k in free}}
    warm = [x for x in FIT.table_points(tuple(ser['models'])) if x['out'] <= HEAT_MAX_OUT]
    opts = FIT.FitOptions(unpin=unpin, cold_table=(FIT.table_points(tuple(ser['models']), warm_only=False, cold_only=True), 1.0, 0.15))
    t0 = time.time()
    before = _errors(RF, FIT, start, ser['models'], False)
    p, cost = FIT.fit([], start, iters=a.iters, table=warm, table_weight=1.0, log=lambda m: print(m, flush=True), opts=opts)
    after = _errors(RF, FIT, p, ser['models'], False)
    hw_name = ser['hw_name']
    per_hw = {k: round(p[k], 6) for k in free}
    doc = {'label': a.label, 'name': ser['name'], 'models': ser['models'], 'stage': 'anchored',
           'built': time.strftime('%Y-%m-%d %H:%M'), 'fit_seconds': round(time.time() - t0),
           'anchor': {'fit_round': fm.header.get('fit_round'), 'date': fm.header.get('date'),
                      'series': fm.doc.get('series')},
           'free': free, 'start': {k: round(start[k], 6) for k in free},
           'per_hardware': {hw_name: per_hw},
           'table_fit_before': before, 'table_fit': after, 'cost': round(cost, 4),
           'confidence': 'lower: fitted on the service manual\'s capacity tables only (no public monitored unit)',
           'sources': ['Panasonic Aquarea service manuals, Heating Capacity Tables (reference_tables_data.py)',
                       'shared physics: hardware/fitted_model.yaml', 'hardware: hardware/series + hardware/models']}
    print('saved', core.save_model(a.name or f'{a.label}_anchored', doc))
    print('per_hardware', hw_name, json.dumps(per_hw))
    for mdl in ser['models']:
        b, r = before[mdl], after[mdl]
        print(f"  {mdl}: warm |power error| {b['warm_mean_abs_pct']} -> {r['warm_mean_abs_pct']} %, "
              f"cold {b['cold_mean_abs_pct']} -> {r['cold_mean_abs_pct']} %, unsolved {r['unsolved']}")


def _split(pts: list[dict], every: int) -> tuple[list, list]:
    """Every n-th point per Model and source (ordered by outdoor, water) held out of the fit; (fit, held out)."""
    if every <= 1:
        return pts, []
    fit, hold, k = [], [], {}
    for pt in sorted(pts, key=lambda x: (x['model'], x['src'], x['out'], x['water'])):
        i = k[(pt['model'], pt['src'])] = k.get((pt['model'], pt['src']), -1) + 1
        (hold if i % every == every // 2 else fit).append(pt)
    return fit, hold


def _per_model(RF, TB, p: dict, pts: list[dict]) -> dict:
    """Per Model: mean |error|, mean error (%) and the unsolved count."""
    by: dict = {}
    for pt in pts:
        try:
            e = TB.residual_pct(RF, p, pt)
        except (OverflowError, ValueError, ZeroDivisionError):
            e = None
        d = by.setdefault(pt['model'], {'e': [], 'unsolved': 0})
        if e is None:
            d['unsolved'] += 1
        else:
            d['e'].append(e)
    return {m: {'n': len(d['e']), 'abs_pct': round(S.mean(abs(x) for x in d['e']), 2) if d['e'] else None,
                'bias_pct': round(S.mean(d['e']), 2) if d['e'] else None, 'unsolved': d['unsolved']}
            for m, d in by.items()}


def _per_model_raw(TB, pts: list[dict], held: dict) -> dict:
    """_per_model for the raw reference table (tables.raw_residual_pct)."""
    by: dict = {}
    for pt in pts:
        e = TB.raw_residual_pct(pt, held)
        d = by.setdefault(pt['model'], {'e': [], 'unsolved': 0})
        if e is None:
            d['unsolved'] += 1
        else:
            d['e'].append(e)
    return {m: {'n': len(d['e']), 'abs_pct': round(S.mean(abs(x) for x in d['e']), 2) if d['e'] else None,
                'bias_pct': round(S.mean(d['e']), 2) if d['e'] else None, 'unsolved': d['unsolved']}
            for m, d in by.items()}


def _pooled(RF, TB, p: dict, start: dict, pts: list[dict], held: dict) -> dict:
    """The label's held-out points pooled (all Models and sources), all, warm (above 2 °C) and cold: mean |error| of
    the fit, the raw table and the Series defaults on the points fit and raw both solve, and each one's unsolved count.
    The fit and the defaults are scored as the integration predicts the point (tables.residual_pct: steady cycle + its
    defrost model), the raw table as it runs (its values already contain the defrosts)."""
    out = {}
    for part, sel in (('all', list(pts)), ('warm', [x for x in pts if x['out'] > 2]),
                      ('cold', [x for x in pts if x['out'] <= 2])):
        rows = []
        for pt in sel:
            def res(f):
                try:
                    return f()
                except (OverflowError, ValueError, ZeroDivisionError):
                    return None
            rows.append((res(lambda: TB.residual_pct(RF, p, pt)), TB.raw_residual_pct(pt, held),
                         res(lambda: TB.residual_pct(RF, start, pt))))
        both = [r for r in rows if r[0] is not None and r[1] is not None]   # fit vs raw on the same points
        st = [r[2] for r in rows if r[2] is not None]
        out[part] = {'n': len(sel), 'n_common': len(both),
                     'fit_abs_pct': round(S.mean(abs(r[0]) for r in both), 2) if both else None,
                     'raw_abs_pct': round(S.mean(abs(r[1]) for r in both), 2) if both else None,
                     'start_abs_pct': round(S.mean(abs(x) for x in st), 2) if st else None,
                     'fit_unsolved': sum(r[0] is None for r in rows), 'raw_unsolved': sum(r[1] is None for r in rows),
                     'start_unsolved': sum(r[2] is None for r in rows)}
    return out


def common_holdout(RF, TB, p: dict, start: dict, allp: dict, holdout: int) -> dict:
    """The scores on the common held-out set: the same split (every holdout-th point per Model and source) of every
    table source, fitted or not, so jobs fitted on different sources (Panasonic only, Panasonic + HP KEYMARK) are scored
    on the same points, against the raw reference table as the integration runs it and the Series defaults (start)."""
    common = []
    for src, pts in allp.items():
        common += _split(pts, holdout)[1]
    held = {}
    for x in common:
        if x['src'] == 'panasonic':
            held.setdefault(x['model'], set()).add((x['out'], x['water']))
    warm = [x for x in common if x['out'] > 2]
    cold = [x for x in common if x['out'] <= 2]
    return {'note': 'the same held-out split of every table source (fitted or not), all points, points above 2 °C '
                    '(warm) and at or below (cold): fit = this job\'s parameters as the integration predicts the point '
                    '(steady cycle at the rating humidity + its defrost model, tables.residual_pct), raw = the raw '
                    'reference table as the integration runs it (tables.raw_residual_pct, the Panasonic point left out '
                    'of its table; defrosts already in it), start = the Series defaults (the start parameters, hardware '
                    'files)',
            'defrost': 'integration defrost_plan (tables.with_rating)',
            'sources': sorted(k for k, v in allp.items() if v),
            'fit_all': _per_model(RF, TB, p, common), 'raw_all': _per_model_raw(TB, common, held),
            'fit': _per_model(RF, TB, p, warm), 'raw': _per_model_raw(TB, warm, held),
            'start': _per_model(RF, TB, start, warm), 'fit_cold': _per_model(RF, TB, p, cold),
            'raw_cold': _per_model_raw(TB, cold, held), 'start_cold': _per_model(RF, TB, start, cold),
            'pooled': _pooled(RF, TB, p, start, common, held)}


def rescore(doc: dict, cache: str) -> dict:
    """A table-fit result scored again on the complete common held-out set (every source fetched here: a job whose
    HP KEYMARK fetch failed in CI is scored on the same points as the others). Evaluation only, no fit."""
    from . import tables as TB
    RF = core.load()[0]
    ser = SERIES[doc['label']]
    with open(os.path.join(os.path.dirname(__file__), os.path.basename(doc['start']))) as f:
        prior = RF.from_legacy(json.load(f)['params'])
    start = RF.for_hw({**RF.defaults(), **prior}, ser['hw_name'])
    for kv in (x for x in (doc.get('set') or '').split(',') if x):
        k, v = kv.split('=')
        start[RF.legacy_name(k)] = float(v)
    if doc.get('dpd_prior'):
        start[DPD] = doc['dpd_prior']['centre']
    p = {**RF.defaults(), **RF.from_legacy(doc['params'])}
    allp = {'panasonic': TB.panasonic_points(ser['models']), 'keymark': TB.keymark_points(ser['models'], cache)}
    return {**doc, 'common_holdout': common_holdout(RF, TB, p, start, allp, doc['holdout_every']),
            'sources_available': sorted(k for k, v in allp.items() if v), 'rescored': True}


def table_fit(a, RF, FIT) -> None:
    """--tables: the label fitted on manufacturer tables (tables.py: Panasonic and/or HP KEYMARK), all its Models
    together with their own hardware, free the stage-1 set; with --holdout N every N-th point per Model and source is
    held out and scored (the sanity bar for shipping a table-trained Series). Every source is scored (cross-check)."""
    from . import tables as TB
    ser = SERIES[a.label]
    if a.start_file:
        with open(a.start_file) as f:
            prior = RF.from_legacy(json.load(f)['params'])
    else:
        with open(os.path.join(os.path.dirname(__file__), f'{a.label}_prior.json')) as f:
            prior = RF.from_legacy(json.load(f)['params'])
    start = RF.for_hw({**RF.defaults(), **prior}, ser['hw_name'])
    for kv in (x for x in a.set.split(',') if x):              # --set: fixed values (a diagnostic, e.g. dpd=0)
        k, v = kv.split('=')
        start[RF.legacy_name(k)] = float(v)
    free_b = {**FREE, **_bounds(a.bounds)}
    log_priors, dpd_prior = {}, None
    if a.dpd_sd > 0 and DPD not in {RF.legacy_name(kv.split('=')[0]) for kv in a.set.split(',') if kv}:
        src, se = prior, {}
        if a.dpd_from:                                          # the live-data k's of a joint fit (models/<name>.json)
            with open(a.dpd_from) as f:
                d_ = json.load(f)
            src, se = RF.from_legacy(d_['params']), d_.get('param_se') or {}
        dpd_prior = dpd_centre(RF, src, a.dpd_ref, ser['hw_name'], se)   # the live-data k's, hardware-scaled
        dpd_prior['file'] = a.dpd_from or 'start parameters'
        start[DPD] = dpd_prior['centre']
        free_b.setdefault(DPD, (dpd_prior['centre'] / 30.0, dpd_prior['centre'] * 30.0))
        log_priors[DPD] = (None, dpd_prior['centre'], a.dpd_sd)
        print(f"discharge drop: prior {dpd_prior['centre']:.1f} (sd ln {a.dpd_sd}) from {dpd_prior['from']}", flush=True)
    unpin = {**{k: (start.get(k, v[0]), start.get(k, v[0])) for k, v in RF.PARAMS.items() if k not in free_b}, **free_b}
    allp = {'panasonic': TB.panasonic_points(ser['models'])}
    try:
        allp['keymark'] = TB.keymark_points(ser['models'], a.cache)
    except Exception as e:                                    # offline: reported
        print(f'keymark: not available ({e})', flush=True)
    srcs = [x for x in a.tables.split(',') if x]
    fitp, hold = [], []
    for src in srcs:
        if not allp.get(src):
            raise SystemExit(f'--tables {src}: no points for {ser["models"]} (fetch failed or no data)')
        f_, h_ = _split(allp[src], a.holdout)
        fitp += f_
        hold += h_
    unfitted = [x for src, pts in allp.items() if src not in srcs for x in pts]
    # Points at or below 2 °C include defrosts (tables and EN 14825 bins alike): every point carries the integration's
    # defrost cost there (tables.with_rating), so the steady model plus it is fitted to all points alike. --cold-band B:
    # the cold points only bound the fit (±B, the rule before 10 Dec 2026) instead of pulling it.
    if a.cold_band > 0:
        warm = [x for x in fitp if x['out'] > 2]
        cold = [x for x in fitp if x['out'] <= 2]
    else:
        warm, cold = list(fitp), []
    opts = FIT.FitOptions(unpin=unpin, table=(warm, 1.0, None),
                          cold_table=(cold, 1.0, a.cold_band) if cold else ([], 0.0, None), log_priors=log_priors)
    t0 = time.time()
    before = {src: _per_model(RF, TB, start, pts) for src, pts in allp.items()}
    p, cost = FIT.fit([], start, iters=a.iters, log=lambda m: print(m, flush=True), opts=opts)
    se = dict(FIT.LAST)
    at_bounds = sorted(k for k, (lo, hi) in free_b.items() if lo < hi and (abs(p[k] - lo) < 1e-6 * max(1, abs(lo)) or abs(p[k] - hi) < 1e-6 * max(1, abs(hi))))
    doc = {'label': a.label, 'name': ser['name'], 'models': ser['models'], 'stage': 'tables',
           'built': time.strftime('%Y-%m-%d %H:%M'), 'fit_seconds': round(time.time() - t0),
           'tables_fitted': srcs, 'sources_available': sorted(k for k, v in allp.items() if v), 'holdout_every': a.holdout, 'points_fitted': len(fitp), 'points_held_out': len(hold),
           'start': a.start_file or f'{a.label}_prior.json', 'set': a.set, 'free': sorted(free_b), 'at_bounds': at_bounds,
           'params': {k: (round(v, 6) if isinstance(v, float) else v) for k, v in p.items() if not k.startswith(('kf:', 'unit_heat_factor:'))},
           'param_se': se, 'dpd_prior': dpd_prior,
           'table_scores_before': before,
           'table_scores': {src: _per_model(RF, TB, p, pts) for src, pts in allp.items()},
           'cold_band': a.cold_band,
           'table_scores_fitted': _per_model(RF, TB, p, fitp),
           'table_scores_holdout': _per_model(RF, TB, p, hold),
           'table_scores_holdout_warm': _per_model(RF, TB, p, [x for x in hold if x['out'] > 2]),
           'table_scores_holdout_cold': _per_model(RF, TB, p, [x for x in hold if x['out'] <= 2]),
           'scores_note': 'fitted / holdout: all points (steady cycle at the rating humidity + the integration\'s '
                          'defrost model); holdout_warm above 2 °C, holdout_cold at or below',
           'common_holdout': common_holdout(RF, TB, p, start, allp, a.holdout),
           'unfitted_sources': {'sources': sorted({x['src'] for x in unfitted}),
                                'fit': _per_model(RF, TB, p, [x for x in unfitted if x['out'] > 2]),
                                'raw': _per_model_raw(TB, [x for x in unfitted if x['out'] > 2], {})},
           'keymark_provenance': __import__('tools.modelbuild.keymark', fromlist=['P']).PROVENANCE, 'cost': round(cost, 4),
           'confidence': 'table data only (no public monitored unit)',
           'sources': ['Panasonic Aquarea service manuals, Heating Capacity Tables (reference_tables_data.py, tables.py)',
                       'HP KEYMARK (heatpumpkeymark.com; fetched at build time, not redistributed)',
                       'hardware: hardware/series + hardware/models']}
    print('saved', core.save_model(a.name or f'{a.label}_tables', doc))
    for m in ser['models']:
        print(f"  {m}: fitted {doc['table_scores_fitted'].get(m)}, held out {doc['table_scores_holdout'].get(m)}", flush=True)
    print('  common held-out (pooled):', doc['common_holdout']['pooled'], flush=True)
    print('  at bounds:', at_bounds, flush=True)
    if DPD in se:
        print(f"  discharge drop k {se[DPD]['value']:.1f} (se ln {se[DPD]['se']:.3f}), prior {dpd_prior and dpd_prior['centre']}", flush=True)


DPD = 'discharge_pressure_drop_coefficient'


def dpd_centre(RF, params: dict, ref_series: str, hw: str, se: dict | None = None) -> dict:
    """The prior centre of a table-only Series' discharge drop k: the live-data k's in the start parameters (the plain
    one belongs to ref_series, "k@hw" ones to their hardware), each scaled to this hardware by (V_i/V_hw)² (k ∝ 1/A²
    of the discharge line, sized with the displacement; the refrigerant is in ṁ and ρ), their geometric mean —
    weighted by 1/se² of ln k when the fit's standard errors are given (se: name → {"se": ...}), so a k the live data
    could not pin down counts little."""
    se = se or {}
    vh = RF.for_hw({}, hw).get('compressor_displacement_m3')
    ks = {ref_series: (DPD, params.get(DPD))} | {k.split('@', 1)[1]: (k, v) for k, v in params.items() if k.startswith(DPD + '@')}
    acc, wsum, used = 0.0, 0.0, {}
    for src, (name, k) in ks.items():
        vs = RF.for_hw({}, src).get('compressor_displacement_m3')
        if k and k > 0 and vs and vh:
            s_ = (se.get(name) or {}).get('se')
            w = 1.0 / max(0.05, s_) ** 2 if s_ else 1.0
            used[src] = {'k_scaled': round(k * (vs / vh) ** 2, 3), 'se_ln': s_, 'weight': round(w, 4)}
            acc += w * math.log(used[src]['k_scaled'])
            wsum += w
    if not wsum:
        raise SystemExit(f'no live-data discharge drop in the start parameters for the prior ({ks})')
    return {'centre': round(math.exp(acc / wsum), 3), 'from': used}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--iters', type=int, default=25)
    ap.add_argument('--label', default='', help='the build label to fit (default: the positional series)')
    ap.add_argument('--name', default='', help='output models/<name>.json (default <label>_stage1 / _anchored)')
    ap.add_argument('--anchored', action='store_true', help='per-hardware parameters on top of the shipped fitted model')
    ap.add_argument('--free', default='', help='--anchored: the free parameters (comma-separated)')
    ap.add_argument('--bounds', default='', help='name=lo:hi,...: bounds of free parameters (both modes)')
    ap.add_argument('--hw', action='store_true', help='plain mode: the label\'s hardware files (refrigerant, displacement, '
                    'fans, airflow, plate exchanger, subcooler) on top of the prior')
    ap.add_argument('--tables', default='', help='panasonic, keymark or both: fit on these table sources (table_fit)')
    ap.add_argument('--holdout', type=int, default=0, help='--tables: hold out every N-th point per Model and source')
    ap.add_argument('--start-file', default='', help='--tables: start parameters (default: the label\'s prior)')
    ap.add_argument('--set', default='', help='--tables: name=value,...: fixed parameter values')
    ap.add_argument('--dpd-sd', type=float, default=0.0, help='--tables: fit the discharge drop k with a soft prior (sd of ln k) '
                    'around the hardware-scaled live-data k of the start parameters (dpd_centre)')
    ap.add_argument('--dpd-from', default='', help='--tables --dpd-sd: take the live-data k\'s from this model json')
    ap.add_argument('--dpd-ref', default='J', help='--tables: the Series the start parameters\' plain discharge drop belongs to')
    ap.add_argument('--cold-band', type=float, default=0.0, help='--tables: points at or below 2 °C only bound the fit '
                    'within ± this share (0: fitted like the others, with the integration\'s defrost model)')
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    a, _ = ap.parse_known_args(argv)
    a.label = a.label or a.series
    RF, FIT, HY, TAB = core.load()
    if a.tables:
        table_fit(a, RF, FIT)
        return
    if a.anchored:
        anchored(a, RF, FIT)
        return
    a.series = a.label
    ser = SERIES[a.series]
    with open(os.path.join(os.path.dirname(__file__), f'{a.series}_prior.json')) as f:
        prior = RF.from_legacy(json.load(f)['params'])
    start = {**RF.defaults(), **prior}
    if a.hw:
        start = RF.for_hw(start, ser['hw_name'])
    free_b = {**FREE, **_bounds(a.bounds)}
    unpin = {**{k: (start.get(k, v[0]), start.get(k, v[0])) for k, v in RF.PARAMS.items() if k not in free_b}, **free_b}
    warm = [x for x in FIT.table_points(tuple(ser['models'])) if x['out'] <= HEAT_MAX_OUT]   # pin all but the free set
    opts = FIT.FitOptions(unpin=unpin, cold_table=(FIT.table_points(tuple(ser['models']), warm_only=False, cold_only=True), 1.0, 0.15))
    t0 = time.time()
    p, cost = FIT.fit([], start, iters=a.iters, table=warm, table_weight=1.0, log=lambda m: print(m, flush=True), opts=opts)
    # table residuals per variant (model power at the table's capacity vs the table's power)
    rep = {}
    for mdl in ser['models']:
        pts = [x for x in FIT.table_points((mdl,), warm_only=False)]
        errs = []
        for pt in pts:
            hz = RF.hz_for_heat(p, pt['cap'], pt['ret'], pt['lpm'], pt['out'], 85.0, pt['fan'])
            if hz is None:
                continue
            pw = RF.heating(p, hz, pt['ret'], pt['lpm'], pt['out'], 85.0, pt['fan']).power_kw
            errs.append((pt['out'], pt['water'], round(100 * (pw - pt['pin']) / pt['pin'], 1), round(hz, 1)))
        warm_e = [e[2] for e in errs if 2 < e[0] <= HEAT_MAX_OUT]
        rep[mdl] = {'points': errs, 'warm_mean_abs_pct': round(S.mean(abs(x) for x in warm_e), 2) if warm_e else None}
    doc = {
        'series': a.series, 'name': ser['name'], 'models': ser['models'], 'stage': 1,
        'built': time.strftime('%Y-%m-%d %H:%M'), 'fit_seconds': round(time.time() - t0),
        'params': {k: (round(v, 6) if isinstance(v, float) else v) for k, v in p.items() if not k.startswith(('kf:', 'unit_heat_factor:'))},
        'free_in_stage': sorted(free_b), 'hardware_files': bool(a.hw), 'fan_rated': ser['fan_rated'], 'freq_steps': ser['freq_steps'],
        'table_fit': rep, 'cost': round(cost, 4),
        'sources': ['Panasonic Aquarea service manuals, Heating Capacity Tables (custom_components/wp_optimizer/reference_tables_data.py)',
                    'generic building blocks: tools/modelbuild/' + f'{a.series}_prior.json'],
    }
    print('saved', core.save_model(a.name or f'{a.series}_stage1', doc))
    for mdl, r in rep.items():
        print(f"  {mdl}: warm points mean |power error| {r['warm_mean_abs_pct']} %")


if __name__ == '__main__':
    main()
