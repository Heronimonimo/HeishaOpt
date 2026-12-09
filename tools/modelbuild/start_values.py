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
    a, _ = ap.parse_known_args(argv)
    a.label = a.label or a.series
    RF, FIT, HY, TAB = core.load()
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
