"""Which single physical parameter makes a unit match both its power (measured / model = 1) and the J minimum of
19-20 Hz at its lowest steady heat? Scanned against a series model the unit was not fitted on (the plan way round:
power and Hz from heat, flow temperature, flow and the weather archive). Candidates:
  kf   the heat meter reading low (true heat = metered × kf)
  rc   recirculation: cold exhaust air drawn back into the coil
  dta  the air at the coil this much colder than the weather archive (K)
  uae  the coil's UA × this factor (fouling, obstruction, less airflow)
  hzs  the compressor's effective speed per reported Hz (wear, undercharge)
Run through ml.py --hzscan <params file>."""
import json
import os
import statistics as S

from .. import oem_data as oem, physplan

GRID = {'kf': (1.0, 1.04, 1.08, 1.12, 1.16, 1.2),
        'exhaust_recirculation_share': (0.0, 0.1, 0.2, 0.3, 0.45, 0.6),
        'dta': (0.0, 1.0, 2.0, 3.0, 4.0, 6.0),
        'coil_conductance_kw_per_k': (1.0, 0.85, 0.7, 0.55, 0.4),
        'speed_scale': (1.0, 0.95, 0.9, 0.85, 0.8)}


def main(a, RF) -> None:
    from .. import core
    RF_, _F, HY, _T = core.load()
    with open(a.hzscan) as f:
        doc = json.load(f)
    base = {**RF_.defaults(), **RF_.from_legacy(doc['params'])}
    if doc.get('newton'):                                   # the converged solver travels with the parameters
        base['_newton'] = True
    out = {'kind': 'hzscan', 'params_from': a.hzscan, 'units': {}}
    for sid in (int(u) for u in a.units.split(',')):
        st = [dict(r, out=r['wxT']) for r in oem.steady_rows(oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline), RF_.CW, interval=a.interval)
              if r.get('wxT') is not None]
        st = st[::max(1, len(st) // 1500)]
        res = {}
        for name, grid in GRID.items():
            res[name] = {}
            for v in grid:
                p = dict(base)
                kf = 1.0
                if name == 'kf':
                    kf = v
                elif name == 'coil_conductance_kw_per_k':
                    p['coil_conductance_kw_per_k'] = base['coil_conductance_kw_per_k'] * v
                elif name in ('exhaust_recirculation_share', 'speed_scale'):
                    p[name] = v
                rat, hz = [], []
                for r in st:
                    air = r['out'] - (v if name == 'dta' else 0.0)
                    pw, h = physplan._power(RF_, HY, p, r['q'], r['flowT'], r['lpm'], air, r['rh'], kf)
                    if pw:
                        rat.append(r['pel'] / pw); hz.append(h)
                hz.sort()
                q = lambda f: round(hz[min(len(hz) - 1, int(f * len(hz)))], 1) if hz else None
                res[name][str(v)] = {'power_ratio': round(S.median(rat), 4) if rat else None, 'hz_p01': q(0.01),
                                     'hz_p05': q(0.05), 'hz_p50': q(0.5), 'n': len(rat)}
            print(f'hzscan {sid} {name}:', json.dumps(res[name]), flush=True)
        out['units'][str(sid)] = res
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    print('saved', a.name)
