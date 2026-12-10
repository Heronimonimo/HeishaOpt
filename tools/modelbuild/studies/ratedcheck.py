"""Consistency check of the two table sources, no fit: per Model with both a Panasonic capacity table and an HP KEYMARK
subtype, the EN 14511 rated point A7/W35 (and A7/W55) of KEYMARK against the Panasonic table at the same air and water
(bilinear in the table's outdoor × water grid). If they agree there, a gap of the model on the KEYMARK part-load bins
comes from how those bins are read (part load, flow, Cdh); if they disagree, from a definition difference (load,
pump power, ΔT). Also KEYMARK's own A7 part-load bin (average climate, W27 / W36) against the table at that point.

Only ratios leave the job (KEYMARK raw values are not redistributed): capacity, electricity and COP of KEYMARK / table.

    python -m tools.modelbuild.studies.ratedcheck J --name J_stage2_RATED --cache tools/modelbuild/cache
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as S

from .. import core, keymark
from ..tables import SUPPLEMENT


def _interp(t: dict, out: float, water: float):
    """(cap kW, pin kW) bilinear in the table's grid; None outside it or at an empty cell."""
    def seg(xs, x):
        for i in range(len(xs) - 1):
            a, b = xs[i], xs[i + 1]
            if min(a, b) <= x <= max(a, b):
                return i, (0.0 if a == b else (x - a) / (b - a))
        return None
    so, sw = seg(t['outdoor'], out), seg(t['water'], water)
    if so is None or sw is None:
        return None
    (i, fo), (j, fw) = so, sw
    res = []
    for key in ('cap', 'pin'):
        g = t[key]
        try:
            c = [[g[i + di][j + dj] for dj in (0, 1)] for di in (0, 1)]
        except IndexError:
            return None
        need = [(di, dj) for di in (0, 1) for dj in (0, 1) if (fo if di else 1 - fo) > 0 and (fw if dj else 1 - fw) > 0]
        if any(not c[di][dj] for di, dj in need):
            return None
        v = sum((fo if di else 1 - fo) * (fw if dj else 1 - fw) * (c[di][dj] or 0) for di in (0, 1) for dj in (0, 1))
        res.append(v / 1000.0)
    return tuple(res)


def _r(a, b):
    return round(100.0 * (a / b - 1.0), 1)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series', nargs='?', default='J')
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(os.path.dirname(__file__)), 'cache'))
    a, _ = ap.parse_known_args(argv)
    T = {**core.load_module('reference_tables_data').TABLES, **{k: v for k, v in SUPPLEMENT.items()}}
    rows = []
    for sid, (cert, date, models) in keymark.SUBTYPES.items():
        ms = [m for m in models if m in T]
        if not ms:
            continue
        try:
            groups = keymark.parse(keymark.fetch(sid, a.cache))
        except Exception as e:  # noqa: BLE001 — an outage of one subtype must not stop the check
            print(f'subtype {sid}: {e}')
            continue
        for m in ms:
            for p in keymark.model_points(groups, m):
                kind = ('rated' if p['src'] == 'keymark14511'
                        else 'bin' if p['src'] == 'keymark14825c3' and p['out'] == 7.0 else None)
                if not kind:
                    continue
                tp = _interp(T[m], p['out'], p['water'])
                if not tp or not tp[0] or not tp[1]:
                    continue
                cap, pin = tp
                rows.append({'model': m, 'point': f"{kind} A{p['out']:g}/W{p['water']:g}", 'kind': kind,
                             'water': p['water'], 'cap_pct': _r(p['cap'], cap), 'pin_pct': _r(p['pin'], pin),
                             'cop_pct': _r(p['cap'] / p['pin'], cap / pin)})
    summ = {}
    for kind in ('rated', 'bin'):
        for w in sorted({r['water'] for r in rows if r['kind'] == kind}):
            rs = [r for r in rows if r['kind'] == kind and r['water'] == w]
            summ[f'{kind} W{w:g}'] = {k: {'median': round(S.median(r[k] for r in rs), 1),
                                          'min': min(r[k] for r in rs), 'max': max(r[k] for r in rs)}
                                      for k in ('cap_pct', 'pin_pct', 'cop_pct')} | {'n': len(rs)}
    os.makedirs('models', exist_ok=True)
    json.dump({'rows': rows, 'summary': summ}, open(f'models/{a.name}.json', 'w'), indent=1)
    lines = ['# KEYMARK vs Panasonic table at the same point (KEYMARK / table − 1, %)', '',
             '| point | n | capacity med (min..max) | electricity med | COP med (min..max) |', '|---|---|---|---|---|']
    for k, s in summ.items():
        lines.append(f"| {k} | {s['n']} | {s['cap_pct']['median']} ({s['cap_pct']['min']}..{s['cap_pct']['max']}) | "
                     f"{s['pin_pct']['median']} | {s['cop_pct']['median']} ({s['cop_pct']['min']}..{s['cop_pct']['max']}) |")
    lines += ['', '| Model | point | capacity % | electricity % | COP % |', '|---|---|---|---|---|']
    lines += [f"| {r['model']} | {r['point']} | {r['cap_pct']} | {r['pin_pct']} | {r['cop_pct']} |" for r in rows]
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
