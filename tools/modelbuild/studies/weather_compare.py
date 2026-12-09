"""How different are the two weather sources of the model build, per unit: the Open-Meteo Historical Forecast API
(the forecast models, best match, as the integration's forecast; default since 2026-12-09) against the ERA5
reanalysis (Historical Weather API, the fits before). Hourly values at each unit's coarse location, over the cached
heating months: mean and rms of (forecast models − ERA5) for temperature, relative humidity and wind, overall, in
the cold (forecast-model air below 0 °C) and in fog-like hours (relative humidity ≥ 95 %). Aggregates only (no
coordinates, no time series).

    python -m tools.modelbuild.studies.weather_compare J --units 607,159 --interval 60 --name X [--from 2025-10]"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os

from .. import oem_data as oem


def _stats(d: list[float]) -> dict:
    if not d:
        return {'n': 0}
    m = sum(d) / len(d)
    return {'n': len(d), 'mean': round(m, 2), 'rms': round(math.sqrt(sum(x * x for x in d) / len(d)), 2)}


def compare(sid: int, cache: str, interval: int, months) -> dict:
    era, hf = {}, {}
    for y, m in months:
        mp = oem.month_path(cache, sid, interval, y, m)
        hp = oem.hf_path(cache, sid, y, m)
        if not (os.path.exists(mp) and os.path.exists(hp)):
            continue
        with gzip.open(mp, 'rt') as f:
            for k, r in json.load(f).items():
                if r.get('wx_T') is not None:
                    t = int(k) - int(k) % 3600
                    era[t] = (r['wx_T'], r.get('wx_rh'), r.get('wx_wind'))
        with gzip.open(hp, 'rt') as f:
            hf.update({int(k): v for k, v in json.load(f).items()})
    common = sorted(set(era) & set(hf))
    out = {'hours': len(common)}
    for name, sel in (('all', lambda h: True), ('cold_below_0C', lambda h: h[0] < 0.0),
                      ('fog_rh_95', lambda h: h[1] is not None and h[1] >= 95)):
        rows = [(hf[t], era[t]) for t in common if sel(hf[t])]
        out[name] = {
            'T_K': _stats([h[0] - e[0] for h, e in rows]),
            'rh_pct': _stats([h[1] - e[1] for h, e in rows if h[1] is not None and e[1] is not None]),
            'wind_kmh': _stats([h[2] - e[2] for h, e in rows if h[2] is not None and e[2] is not None]),
        }
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--name', required=True)
    ap.add_argument('--from', dest='frm', default='2025-10')
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(os.path.dirname(__file__)), 'cache'))
    a, _ = ap.parse_known_args(argv)                         # the workflow's fit arguments are ignored
    y0, m0 = (int(x) for x in a.frm.split('-'))
    months = [(y, m) for y, m in oem.winter_months() if (y, m) >= (y0, m0)]
    doc = {'what': 'weather sources: Open-Meteo forecast models (Historical Forecast API, best match) minus ERA5',
           'attribution': oem.ATTRIBUTION, 'months_from': a.frm, 'units': {}}
    for u in (int(x) for x in a.units.split(',') if x):
        doc['units'][str(u)] = compare(u, a.cache, a.interval, months)
        print(f'weather {u}: ' + json.dumps(doc['units'][str(u)]), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)


if __name__ == '__main__':
    main()
