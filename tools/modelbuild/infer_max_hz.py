"""The maximum compressor frequency inferred from the Panasonic full-load table (ADR-0010): per Panasonic cell below
the nominal cap (the tables cap the heat at the nominal capacity; a capped cell is not at the maximum), the frequency
at which the fitted model gives the printed heat; per outdoor temperature the highest of the cells at LOW_WATER_C or
below (the unit throttles its maximum at a warm outlet: the cells above it give lower frequencies, shown per water
temperature), compared with the Model file's max_hz. Panasonic heat only: its electricity is never used. The 5J is skipped by
default: its limits are the owner's measurements.

    python -m tools.modelbuild.infer_max_hz --params tools/modelbuild/studies/params/<set>.json --models A,B [--out f.json]

Writes nothing into the Model files: the report says what to adopt (as max_hz with origin "inferred")."""
from __future__ import annotations

import argparse
import json

from . import build_maps as B
from .cycle_model import model as M

CAP_SHARE = 0.95               # a cell at or above this share of the nominal capacity is capped, not at the maximum
LOW_WATER_C = 35.0             # °C: the cells up to this outlet give the unthrottled maximum
HZ_LO, HZ_HI = 15.0, 160.0


def solve_hz(model: str, x: dict) -> float | None:
    """Hz at which the fitted model gives the cell's heat; None when it does not reach it in HZ_LO..HZ_HI."""
    def heat(f):
        try:
            return M.power(B._PAR, x['q'], x['ta'], x['tw'], x['rh'], 5.0, f_fixed=f, model=model, tret=x.get('tret'))[1]
        except (ValueError, ZeroDivisionError, OverflowError):
            return None
    lo, hi = HZ_LO, HZ_HI
    qlo, qhi = heat(lo), heat(hi)
    if qlo is None or qhi is None or not qlo <= x['q'] <= qhi:
        return None
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        qm = heat(mid)
        if qm is None:
            return None
        lo, hi = (mid, hi) if qm < x['q'] else (lo, mid)
    return round(0.5 * (lo + hi), 1)


def infer(params: str, model: str) -> dict:
    B._init(params, None, model)
    pts = [x for x in M.load_points([model]) if x['src'] == 'pan' and not x.get('rated') and not x.get('cert')]
    _, lim = M.v9.read_model(model, 30.0)
    rows = {}
    for x in pts:
        nom = x.get('nominal')
        if nom and x['q'] >= CAP_SHARE * nom:
            continue
        hz = solve_hz(model, x)
        rows.setdefault(x['ta'], []).append({'water_c': x['tw'], 'heat_kw': x['q'], 'hz': hz})
    out = []
    for ta in sorted(rows):
        hzs = [r['hz'] for r in rows[ta] if r['hz'] is not None]
        low = [r['hz'] for r in rows[ta] if r['hz'] is not None and r['water_c'] <= LOW_WATER_C]
        _mn, mx = M.v9.fminmax(lim, ta) if lim else (None, None)
        med = max(low) if low else None
        out.append({'outdoor_c': ta, 'inferred_max_hz': med, 'spread_hz': [min(hzs), max(hzs)] if hzs else None,
                    'model_file_max_hz': mx, 'diff_hz': None if med is None or mx is None else round(med - mx, 1),
                    'cells': rows[ta]})
    return {'model': model, 'params': params, 'rows': out}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--params', required=True)
    ap.add_argument('--models', required=True)
    ap.add_argument('--skip', default='MDC05J3E5', help="Models whose limits are measured (default: the owner's 5J)")
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    skip = set(filter(None, a.skip.split(',')))
    res = [infer(a.params, m) for m in a.models.split(',') if m not in skip]
    for r in res:
        print(f"{r['model']}  ({r['params']})")
        print('  outdoor  inferred  spread        file   diff')
        for row in r['rows']:
            sp = row['spread_hz']
            print(f"  {row['outdoor_c']:6.0f}  {row['inferred_max_hz'] if row['inferred_max_hz'] is not None else '-':>8}"
                  f"  {str(sp):12}  {row['model_file_max_hz'] if row['model_file_max_hz'] is not None else '-':>6}"
                  f"  {row['diff_hz'] if row['diff_hz'] is not None else '-':>5}")
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(res, f, indent=1)


if __name__ == '__main__':
    main()
