"""The maximum compressor frequency per outdoor temperature, from a Hz-anchored series model (stage2 --hz-floor):
(a) the service-manual capacity tables: the frequency that delivers each table capacity (the tables give the
    capacity at the frequency limit), per variant; the documented steps (series.py freq_steps) check the method;
(b) the OEM units: the upper envelope of the frequency the model needs for the metered heat (× the unit's level
    factor), per 1 K of the unit's OWN outdoor reading (the limit follows that reading).
Run through ml.py --maxhz <params file>."""
import json
import os
import statistics as S

from .. import oem_data as oem
from ..units import SERIES


def main(a, RF_unused=None) -> None:
    from .. import core
    RF, FIT, HY, _T = core.load()
    with open(a.maxhz) as f:
        doc = json.load(f)
    p = {**RF.defaults(), **RF.from_legacy(doc['params'])}
    if doc.get('newton'):                                   # the converged solver travels with the parameters
        p['_newton'] = True
    levels = doc.get('levels', {})
    ser = SERIES[getattr(a, 'series', 'J') or 'J']
    out = {'kind': 'maxhz', 'params_from': a.maxhz, 'tables': {}, 'units': {}}
    for mdl in ser['models']:                                # (a) the tables
        per = {}
        for pt in FIT.table_points((mdl,), warm_only=False):
            try:
                hz = RF.hz_for_heat(p, pt['cap'], pt['ret'], pt['lpm'], pt['out'], 85.0, pt['fan'])
            except Exception:
                hz = None
            if hz is None:
                continue
            pw = RF.heating(p, hz, pt['ret'], pt['lpm'], pt['out'], 85.0, pt['fan']).power_kw
            per.setdefault(pt['out'], []).append((pt['water'], round(hz, 1), round(100 * (pw - pt['pin']) / pt['pin'], 1)))
        out['tables'][mdl] = {str(k): v for k, v in sorted(per.items())}
        print(f'table {mdl} (out: [(water, Hz, power err %)]):', json.dumps(out['tables'][mdl]), flush=True)
    print('documented steps:', json.dumps(ser.get('freq_steps')), flush=True)
    for sid in (int(u) for u in a.units.split(',')):         # (b) the OEM envelope
        uf = levels.get(f'unit_heat_factor:u{sid}')
        kf = 1.0 / uf if uf else levels.get(f'kf:u{sid}', 1.0)   # true heat = metered × kf (old files: kf:u<id>)
        rows = [r for r in oem.steady_rows(oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline), RF.CW, interval=a.interval)
                if r.get('out') is not None]
        bins = {}
        for r in rows[::max(1, len(rows) // 40000)]:
            if r['q'] < 1.0:                                 # only the upper part matters
                continue
            b = int(r['out'] // 1)
            bins.setdefault(b, []).append(r)
        env = {}
        for b, rr in sorted(bins.items()):
            if len(rr) < 30:
                continue
            top = sorted(rr, key=lambda r: r['q'])[-min(len(rr), 60):]   # the highest-heat rows of the bin
            hz = []
            for r in top:
                try:
                    h = RF.hz_for_heat(p, r['q'] * kf, r['retT'], r['lpm'], r['out'], 85.0)
                except Exception:
                    h = None
                if h is not None:
                    hz.append(h)
            if len(hz) >= 10:
                hz.sort()
                env[b] = {'n_bin': len(rr), 'hz_p50_top': round(hz[len(hz) // 2], 1), 'hz_p90_top': round(hz[int(0.9 * len(hz))], 1),
                          'hz_max': round(hz[-1], 1), 'q_max': round(top[-1]['q'], 2)}
        out['units'][str(sid)] = env
        print(f'unit {sid} (kf {kf}) envelope by own outdoor °C:', json.dumps(env), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    print('saved', a.name)
