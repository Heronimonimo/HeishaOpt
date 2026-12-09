"""Stage 1: fit the series' hardware model on the service manual's capacity tables (all variants together).
Free: what a full-load table can identify (compressor efficiency level and its pressure-ratio slope, the outdoor coil,
the plate condenser); everything else from the series prior (generic building blocks: part load, humidity, frost).

    python -m tools.modelbuild.start_values J        (from the repository root)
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


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--iters', type=int, default=25)
    a = ap.parse_args(argv)
    RF, FIT, HY, TAB = core.load()
    ser = SERIES[a.series]
    with open(os.path.join(os.path.dirname(__file__), f'{a.series}_prior.json')) as f:
        prior = RF.from_legacy(json.load(f)['params'])
    start = {**RF.defaults(), **prior}
    unpin = {**{k: (start.get(k, v[0]), start.get(k, v[0])) for k, v in RF.PARAMS.items() if k not in FREE}, **FREE}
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
        'free_in_stage': sorted(FREE), 'fan_rated': ser['fan_rated'], 'freq_steps': ser['freq_steps'],
        'table_fit': rep, 'cost': round(cost, 4),
        'sources': ['Panasonic Aquarea service manuals, Heating Capacity Tables (custom_components/wp_optimizer/reference_tables_data.py)',
                    'generic building blocks: tools/modelbuild/' + f'{a.series}_prior.json'],
    }
    print('saved', core.save_model(f'{a.series}_stage1', doc))
    for mdl, r in rep.items():
        print(f"  {mdl}: warm points mean |power error| {r['warm_mean_abs_pct']} %")


if __name__ == '__main__':
    main()
