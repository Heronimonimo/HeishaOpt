"""The unified fit side by side with one fit per Series: per unit the test error, bias, the high-speed and cold cells,
per Series the edge cells (each unit's own bias removed), the fitted parameters of every fit and which sit at a bound,
and the shared parameters that differ most between the per-Series fits (the lead for the physics the unified model
still misses). Every joint-fit round runs as this pair until the unified model needs no per-Series physics.

    python -m tools.modelbuild.studies.compare_unified UNIFIED.json SERIES.json [SERIES.json ...] [--ci ci_run.json]

The bounds come from the jobs' --extra in the CI config (matched on the result file's job name), else the cycle
model's defaults. Older result files with the short parameter names are read through from_legacy."""
from __future__ import annotations

import argparse
import json
import math
import os

from .. import core

CELLS = {   # name: (grid, test on the cell key 'hz band|other band')
    '>=45 Hz': ('hz_x_out', lambda c: c.startswith('45+')),
    '<-2 C': ('hz_x_out', lambda c: c.endswith('|<-2') or c.endswith('|<-7')),   # '<-7': results from 9 Dec 2026 on
    '<-7 C': ('hz_x_out', lambda c: c.endswith('|<-7')),
    '>8 C': ('hz_x_out', lambda c: c.endswith('|8+')),
    '<25 Hz': ('hz_x_out', lambda c: c.startswith('<25')),
    '>=45 Hz & <3 C': ('hz_x_out', lambda c: c.startswith('45+') and (c.endswith('|<-7') or c.endswith('|<-2') or c.endswith('|-2..3'))),
    '>=45 Hz & flow 36+': ('hz_x_ret', lambda c: c.startswith('45+') and c.endswith('36+')),
}


def _job(path: str) -> str:
    b = os.path.basename(path)[:-5]
    return b.split('_stage2_', 1)[-1] if '_stage2_' in b else b


def _cell(v: dict, grid: str, test, bias: float | None = None) -> tuple[float | None, int]:
    s = n = 0.0
    for c, x in (v.get('grids', {}).get(grid) or {}).items():
        if x and x[1] >= 10 and test(c):
            s += (x[0] - (v['bias_pct'] if bias is None else bias)) * x[1]
            n += x[1]
    return (s / n if n else None), int(n)


def _bounds(RF, ci: dict | None, job: str) -> dict:
    out = {}
    j = next((x for x in (ci or {}).get('jobs', []) if x['name'] == job), None)
    for kv in (j or {}).get('extra', '').split(','):
        if '=' in kv and ':' in kv:
            k, v = kv.split('=')
            lo, hi = (float(x) for x in v.split(':'))
            out[RF.legacy_name(k)] = (lo, hi)
    return out


def _at_bound(RF, p: dict, free: list, b: dict) -> list:
    hits = []
    for k, v in p.items():
        base = k.split('@')[0]
        if not isinstance(v, (int, float)) or (k not in free and base not in free and '@' not in k):
            continue
        lo, hi = b.get(base) or (RF.PARAMS.get(base, (0, -math.inf, math.inf))[1:3])
        if lo == hi:
            continue
        if abs(v - lo) <= 1e-3 * max(1e-9, abs(hi - lo)):
            hits.append(f'{k}=lo')
        elif abs(v - hi) <= 1e-3 * max(1e-9, abs(hi - lo)):
            hits.append(f'{k}=hi')
    return hits


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('unified')
    ap.add_argument('series', nargs='+')
    ap.add_argument('--ci', default='')
    ap.add_argument('--exclude', default='241', help='units left out of the means and edge cells (e.g. held-out units with known meter issues)')
    a = ap.parse_args()
    RF = core.load()[0]
    ci = json.load(open(a.ci)) if a.ci else None
    U = json.load(open(a.unified))
    S = [json.load(open(x)) for x in a.series]
    names = [_job(a.unified)] + [_job(x) for x in a.series]
    fits = [U] + S
    for d in fits:
        d['params'] = RF.from_legacy(d['params'])
        d['free_in_stage'] = [RF.legacy_name(x) for x in d.get('free_in_stage', [])]
    hw = U['hardware']
    own = {}                                             # unit -> the per-Series result that holds it
    for d in S:
        for u, v in d['validation_pooled'].items():
            if v.get('n'):
                own[u] = d
    print('== per unit: abs / bias %, >=45 Hz and <-2 C (raw cell error %, n) -- unified | own Series fit')
    print(f"{'unit':>5} {'hw':4} {'n':>5}  {'abs':>5} {'bias':>6} {'>=45Hz':>12} {'<-2C':>12}   |  "
          f"{'abs':>5} {'bias':>6} {'>=45Hz':>12} {'<-2C':>12}")
    fmt = lambda x: (f'{x[0]:+6.1f}({x[1]:4d})' if x[0] is not None else ' ' * 12)
    for u, v in U['validation_pooled'].items():
        if not v.get('n'):
            continue
        w = own.get(u, {}).get('validation_pooled', {}).get(u)
        left = (f"{u:>5} {hw.get(u, '?'):4} {v['n']:5}  {v['abs_pct']:5.1f} {v['bias_pct']:+6.1f} "
                f"{fmt(_cell(v, 'hz_x_out', CELLS['>=45 Hz'][1], 0.0))} {fmt(_cell(v, 'hz_x_out', CELLS['<-2 C'][1], 0.0))}")
        right = (f"{w['abs_pct']:5.1f} {w['bias_pct']:+6.1f} {fmt(_cell(w, 'hz_x_out', CELLS['>=45 Hz'][1], 0.0))} "
                 f"{fmt(_cell(w, 'hz_x_out', CELLS['<-2 C'][1], 0.0))}") if w and w.get('n') else '-'
        print(left + '   |  ' + right)
    print(f'\n== mean abs % (units in both; excluded: {a.exclude or "none"}):')
    ex = {x for x in a.exclude.split(',') if x}
    us = [u for u, v in U['validation_pooled'].items() if v.get('n') and u in own and u not in ex]
    for t in sorted({hw[u] for u in us}):
        uu = [u for u in us if hw[u] == t]
        mu = sum(U['validation_pooled'][u]['abs_pct'] for u in uu) / len(uu)
        ms = sum(own[u]['validation_pooled'][u]['abs_pct'] for u in uu) / len(uu)
        print(f'  {t:4} {len(uu)} units: unified {mu:.2f}  own Series {ms:.2f}')
    mu = sum(U['validation_pooled'][u]['abs_pct'] for u in us) / max(1, len(us))
    ms = sum(own[u]['validation_pooled'][u]['abs_pct'] for u in us) / max(1, len(us))
    print(f'  all  {len(us)} units: unified {mu:.2f}  own Series {ms:.2f}')
    print('\n== edge cells per type (each unit\'s own bias removed, n >= 10 per cell): unified | own Series')
    for t in sorted({hw[u] for u in us}):
        for name, (g, test) in CELLS.items():
            def pooled(src):
                s = n = 0.0
                for u in us:
                    if hw[u] != t:
                        continue
                    v = (U if src is None else own[u])['validation_pooled'][u]
                    x, k = _cell(v, g, test)
                    if x is not None:
                        s += x * k
                        n += k
                return (s / n if n else None), int(n)
            a_, b_ = pooled(None), pooled('own')
            if a_[1] or b_[1]:
                f = lambda x: f'{x[0]:+6.1f} ({x[1]})' if x[0] is not None else '-'
                print(f'  {t:4} {name:20} {f(a_):>14} | {f(b_)}')
    print('\n== parameters (readable names); * = free in that fit')
    keys = sorted({k for d in fits for k in d['params'] if isinstance(d['params'][k], (int, float))
                   and (k in d['free_in_stage'] or '@' in k)})
    print(f"{'parameter':48}" + ''.join(f'{n[:14]:>15}' for n in names))
    for k in keys:
        row = ''
        for d in fits:
            v = d['params'].get(k)
            mark = '*' if k in d['free_in_stage'] or '@' in k else ' '
            row += f'{v:14.4g}{mark}' if isinstance(v, (int, float)) else f"{'-':>15}"
        print(f'{k:48}' + row)
    print('\n== at a bound')
    for n, d in zip(names, fits):
        print(f"  {n}: {', '.join(_at_bound(RF, d['params'], d['free_in_stage'], _bounds(RF, ci, n))) or 'none'}")
    print('\n== shared parameters that differ most between the per-Series fits (max/min ratio; free in all of them)')
    common = set.intersection(*[set(d['free_in_stage']) for d in S]) if S else set()
    spread = []
    for k in common:
        vs = [d['params'].get(k) for d in S]
        if all(isinstance(x, (int, float)) and x > 0 for x in vs):
            spread.append((max(vs) / min(vs), k, vs))
    for r, k, vs in sorted(spread, reverse=True):
        print(f"  {k:48} x{r:6.2f}  " + '  '.join(f'{n}:{v:.4g}' for n, v in zip(names[1:], vs)))


if __name__ == '__main__':
    main()
