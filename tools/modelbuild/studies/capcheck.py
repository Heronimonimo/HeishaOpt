"""Capacity check per unit, no fit: the J physics (a fixed parameter file) with only the compressor displacement V of
the unit's hardware scaled ('compressor_displacement_m3': the displacement alone; 'size': the displacement, outdoor coil (uac) and plate
exchanger (uaw) together, relative to the J's per cm³, i.e. the same machine built bigger). Per steady row the frequency that matches the measured electricity is inferred; the
model heat at that frequency against the measured heat tells whether the hardware constants fit:
  level   median(model heat / measured heat) — a per-unit level absorbs this
  shape   that ratio by electricity tercile (low / mid / high load): the right displacement keeps it FLAT
  hz      the inferred frequencies (p5 / p50 / p95) and the rows no frequency in 14-100 Hz explains
Per unit and scale; aggregates only.

    python -m tools.modelbuild.capcheck J --units 241,440 --interval 300 --name X --offline \
        [--params tools/modelbuild/series_Y.json --scales 0.7,0.85,1,1.2,1.4,1.7,2 --sample 400]
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as S

from .. import core, oem_data as oem
from ..units import SERIES


def _q(v, x):
    v = sorted(v)
    return round(v[min(len(v) - 1, int(x * len(v)))], 3) if v else None


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=300)
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    ap.add_argument('--params', default='tools/modelbuild/series_Y.json')
    ap.add_argument('--scales', default='0.7,0.85,1,1.2,1.4,1.7,2')
    ap.add_argument('--sample', type=int, default=400)
    a, _ = ap.parse_known_args(argv)
    RF, FIT, HY, TAB = core.load()
    p = {**RF.defaults(), **RF.from_legacy(json.load(open(a.params))['params'])}
    hw_of = {u: sk for sk in SERIES for u in SERIES[sk].get('oem', {})}
    scales = [float(x) for x in a.scales.split(',')]
    doc = {'what': 'capacity check: J physics, displacement scaled per hardware (no fit)', 'params': a.params, 'units': {}}
    for u in (int(x) for x in a.units.split(',') if x):
        sk = hw_of.get(u, a.series)
        hw0 = dict(SERIES[sk].get('hw', {}))
        paths = oem.fetch(u, a.cache, interval=a.interval, offline=True)
        rows = [dict(r, out=r['wxT'], hw=sk) for r in oem.steady_rows(paths, RF.CW, interval=a.interval)
                if r.get('wxT') is not None]
        if not rows:
            doc['units'][str(u)] = {'rows': 0}
            continue
        rows = rows[::max(1, len(rows) // a.sample)]
        t1, t2 = _q([r['pel'] for r in rows], 1 / 3), _q([r['pel'] for r in rows], 2 / 3)
        res = {'hw': sk, 'V0': hw0.get('compressor_displacement_m3'), 'rows': len(rows), 'pel_terciles_kw': [t1, t2],
               'q_kw_p50': _q([r['q'] for r in rows], .5), 'q_kw_p98': _q([r['q'] for r in rows], .98), 'by_scale': {}}
        for mode, s in [(m, x) for m in ('displacement', 'size') for x in scales]:
            hw = dict(hw0, compressor_displacement_m3=hw0.get('compressor_displacement_m3', p.get('compressor_displacement_m3')) * s)
            if mode == 'size':                               # the whole machine scaled: coil and plate exchanger with it
                hw.update(coil_ua_kw_per_k=p['coil_ua_kw_per_k'] * s * hw0.get('compressor_displacement_m3', p['compressor_displacement_m3']) / p['compressor_displacement_m3'], plate_hex_water_ua_kw_per_k=p['plate_hex_water_ua_kw_per_k'] * s * hw0.get('compressor_displacement_m3', p['compressor_displacement_m3']) / p['compressor_displacement_m3'])
            RF.register_hardware(sk, hw)
            rat, hz, miss, band = [], [], 0, {'low': [], 'mid': [], 'high': []}
            for r in rows:
                try:
                    f = oem.infer_hz(RF, HY, p, r)
                except Exception:
                    f = None
                if f is None:
                    miss += 1
                    continue
                try:
                    qm = RF.heating(RF.for_hw(p, sk), f, r['retT'], r['lpm'], r['out'], r['rh'], None).heat_kw
                except Exception:
                    miss += 1
                    continue
                x = qm / r['q']
                rat.append(x)
                hz.append(f)
                band['low' if r['pel'] < t1 else 'mid' if r['pel'] < t2 else 'high'].append(x)
            lvl = S.median(rat) if rat else None
            res['by_scale'][f'{mode}x{s}'] = {
                'level': round(lvl, 3) if lvl else None, 'unsolved': miss,
                'shape': {k: round(S.median(v) / lvl, 3) if v and lvl else None for k, v in band.items()},
                'spread_p10_p90': [_q(rat, .1), _q(rat, .9)], 'hz': [_q(hz, .05), _q(hz, .5), _q(hz, .95)]}
        RF.register_hardware(sk, hw0)
        doc['units'][str(u)] = res
        print(f'capcheck {u}: ' + json.dumps(res), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)


if __name__ == '__main__':
    main()
