"""The selection gate between live data and table data (user rule, 9 Dec 2026): a Series ships the model trained on
live data (support level Silver) only when that model beats the model trained on table data (Bronze) on the same
held-out OEM test data; otherwise it ships the table data (decision: live / tables). Silver also needs enough units
and a full winter (support.py). Both fits are scored on the same test rows (the newest winter, from base.yaml's
test_from, never fitted, plus the held-out units), per unit; a Series' score is the mean over its units.

The live-data fit passes when, for the Series,
    MAPE(tables) − MAPE(live) ≥ gate.mape_gain_min              (better overall by at least this many points)
    and cold MAPE(live) − cold MAPE(tables) ≤ gate.cold_margin  (the cell below gate.cold_below_c not worse by more)
with the thresholds in config/base.yaml (gate:). The cold check counts only with ≥ gate.cold_min_rows test rows in
the cell for both fits; otherwise it is recorded as not testable and does not block.

    python -m tools.modelbuild.gate --live <result.json> --tables <result.json> [...] [--live-run ID --tables-run ID] --write

The table-data fits for the gate must not have seen the Series' live data (round TI: leave one Series out).

writes config/gate.yaml (committed); tools/modelbuild/support.py reads it, so a Model's level changes only through
the gate (then: python -m tools.modelbuild.support --write).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os

from . import core, registry

HERE = os.path.dirname(__file__)
OUT = os.path.join(HERE, 'config', 'gate.yaml')
BASE = os.path.join(HERE, 'config', 'base.yaml')
COLD_BINS = {-2.0: ('<-7', '-7..-2'), -7.0: ('<-7',)}


def _parse(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        return core.load_module('config').parse(f.read())


def thresholds() -> dict:
    g = _parse(BASE).get('gate') or {}
    return {'mape_gain_min': float(g.get('mape_gain_min', 0.3)), 'cold_margin': float(g.get('cold_margin', 1.0)),
            'cold_below_c': float(g.get('cold_below_c', -2.0)), 'cold_min_rows': int(g.get('cold_min_rows', 30))}


def full_winters(first: str | None, last: str | None) -> int | None:
    """Heating seasons fully covered by a unit's data span (from 15 Oct to 15 Apr)."""
    if not first or not last:
        return None
    a, b = dt.date.fromisoformat(first[:10]), dt.date.fromisoformat(last[:10])
    return sum(1 for y in range(a.year - 1, b.year + 1) if a <= dt.date(y, 10, 15) and b >= dt.date(y + 1, 4, 15))


def unit_scores(doc: dict, cold_below: float) -> dict[int, dict]:
    """Per test unit: MAPE and mean bias (%), and the cold cell's MAPE and row count."""
    out = {}
    for u, v in (doc.get('validation_pooled') or {}).items():
        if not isinstance(v, dict) or v.get('mape_pct') is None:
            continue
        bins = v.get('by_out_mean') or {}
        cells = [bins[b] for b in COLD_BINS[cold_below] if b in bins]
        n = sum(c[2] for c in cells)
        out[int(u)] = {'mape_pct': v['mape_pct'], 'bias_pct': v.get('mean_pct'), 'n': v.get('n'),
                       'cold_mape_pct': round(sum(c[1] * c[2] for c in cells) / n, 2) if n else None, 'cold_n': n}
    return out


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 2) if xs else None


def series_scores(us: dict[int, dict], series_of: dict[int, str]) -> dict[str, dict]:
    by: dict[str, list] = {}
    for u, s in us.items():
        if u in series_of:
            by.setdefault(series_of[u], []).append((u, s))
    out = {}
    for sk, lst in by.items():
        cold = [(s['cold_mape_pct'], s['cold_n']) for _, s in lst if s['cold_n']]
        n = sum(c[1] for c in cold)
        out[sk] = {'units': sorted(u for u, _ in lst), 'mape_pct': _mean(s['mape_pct'] for _, s in lst),
                   'bias_pct': _mean(s['bias_pct'] for _, s in lst),
                   'cold_mape_pct': round(sum(a * b for a, b in cold) / n, 2) if n else None, 'cold_n': n}
    return out


def decide(live: dict, tab: dict, th: dict) -> tuple[str, str]:
    if live.get('mape_pct') is None or tab.get('mape_pct') is None:
        return 'tables', 'not scored on both levels'
    gain = round(tab['mape_pct'] - live['mape_pct'], 2)
    if gain < th['mape_gain_min']:
        return 'tables', f'live data not better: MAPE {live["mape_pct"]} % vs {tab["mape_pct"]} % on table data ' \
                         f'(gain {gain:+} points, needs ≥ {th["mape_gain_min"]})'
    cold_ok = (live.get('cold_n') or 0) >= th['cold_min_rows'] and (tab.get('cold_n') or 0) >= th['cold_min_rows']
    if cold_ok:
        worse = round(live['cold_mape_pct'] - tab['cold_mape_pct'], 2)
        if worse > th['cold_margin']:
            return 'tables', f'live data worse below {th["cold_below_c"]:g} °C: {live["cold_mape_pct"]} % vs ' \
                             f'{tab["cold_mape_pct"]} % (by {worse} points, margin {th["cold_margin"]})'
        cold = f'; below {th["cold_below_c"]:g} °C {live["cold_mape_pct"]} % vs {tab["cold_mape_pct"]} %'
    else:
        cold = f'; cold cell not testable (< {th["cold_min_rows"]} test rows)'
    return 'live', f'live data beats table data by {gain} points: MAPE {live["mape_pct"]} % vs {tab["mape_pct"]} %{cold}'


def run(live_doc: dict, tab_doc: dict, live_run: str, tab_run: str, th: dict | None = None) -> dict:
    th = th or thresholds()
    reg = registry.load()
    series_of = {int(u['id']): u['series'] for u in reg}
    model_of = {int(u['id']): u.get('model') for u in reg}
    lu, tu = unit_scores(live_doc, th['cold_below_c']), unit_scores(tab_doc, th['cold_below_c'])
    common = set(lu) & set(tu)                                   # the same test units for both
    ls = series_scores({u: lu[u] for u in common}, series_of)
    ts = series_scores({u: tu[u] for u in common}, series_of)
    res = {'decided': dt.date.today().isoformat(), 'thresholds': th, 'live_run': live_run, 'tables_run': tab_run,
           'test_from': live_doc.get('test_from') or _parse(BASE).get('test_from'), 'series': {}, 'units': {}}
    for sk in sorted(set(ls) | set(ts)):
        d, why = decide(ls.get(sk, {}), ts.get(sk, {}), th)
        res['series'][sk] = {'decision': d, 'reason': why, 'live': ls.get(sk), 'tables': ts.get(sk)}
    rep = live_doc.get('units_report') or {}
    for u in sorted(common):
        r = rep.get(str(u)) or {}
        res['units'][u] = {'series': series_of.get(u), 'model': model_of.get(u), 'live': lu[u], 'tables': tu[u],
                           'first': r.get('first'), 'last': r.get('last'), 'days': r.get('days_with_rows'),
                           'full_winters': full_winters(r.get('first'), r.get('last'))}
    for sk, r in res['series'].items():                     # the Series' data depth (Silver needs a full winter)
        ws = [v['full_winters'] for v in res['units'].values() if v['series'] == sk and v['full_winters'] is not None]
        r['full_winters'] = max(ws) if ws else None
    return res


def _q(s) -> str:
    return '"' + str(s).replace('\\', '/').replace('"', "'") + '"'


def _v(x) -> str:
    return 'null' if x is None else (_q(x) if isinstance(x, str) else str(x))


def to_yaml(res: dict) -> str:
    L = ['# Generated by tools/modelbuild/gate.py (the selection gate between live-data and table-data models); do not',
         '# edit. support.py reads it: a Model ships the live-data model only where its Series passed here.',
         f'decided: {_q(res["decided"])}', f'live_run: {_q(res["live_run"])}', f'tables_run: {_q(res["tables_run"])}',
         f'test_from: {_v(res["test_from"])}', 'thresholds:']
    L += [f'  {k}: {v}' for k, v in res['thresholds'].items()]
    L.append('series:')
    for sk, r in res['series'].items():
        L += [f'  {sk}:', f'    decision: {_q(r["decision"])}', f'    reason: {_q(r["reason"])}',
              f'    full_winters: {_v(r.get("full_winters"))}']
        for lv in ('live', 'tables'):
            s = r[lv]
            if not s:
                L.append(f'    {lv}: null')
                continue
            L.append(f'    {lv}:')
            L.append(f'      units: [{", ".join(map(str, s["units"]))}]')
            L += [f'      {k}: {_v(s[k])}' for k in ('mape_pct', 'bias_pct', 'cold_mape_pct', 'cold_n')]
    L.append('units:')
    for u, r in res['units'].items():
        L += [f'  u{u}:', f'    series: {_v(r["series"])}', f'    model: {_v(r["model"])}']
        L += [f'    {k}: {_v(r.get(k))}' for k in ('first', 'last', 'days', 'full_winters')]
        for lv in ('live', 'tables'):
            s = r[lv]
            L.append(f'    {lv}:')
            L += [f'      {k}: {_v(s[k])}' for k in ('mape_pct', 'bias_pct', 'cold_mape_pct', 'cold_n')]
    return '\n'.join(L) + '\n'


def load() -> dict:
    return _parse(OUT) if os.path.exists(OUT) else {}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--live', required=True, help='result json of the live-data fit (validation_pooled)')
    ap.add_argument('--tables', required=True, nargs='+', help='result json(s) of the table-data fit, scored on the same '
                    'test set; several: per-Series fits (each unit from the first file that scores it)')
    ap.add_argument('--live-run', default='')
    ap.add_argument('--tables-run', default='')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args(argv)
    with open(a.live) as f:
        ld = json.load(f)
    td = {'validation_pooled': {}}
    for path in a.tables:
        with open(path) as f:
            for u, v in (json.load(f).get('validation_pooled') or {}).items():
                td['validation_pooled'].setdefault(u, v)
    res = run(ld, td, a.live_run, a.tables_run)
    for sk, r in res['series'].items():
        print(f'{sk:4s} {r["decision"]:6s} {r["reason"]}')
    if a.write:
        with open(OUT, 'w', encoding='utf-8') as f:
            f.write(to_yaml(res))
        print('wrote', os.path.relpath(OUT))
        from . import support                                  # the levels and the coverage table follow the gate
        support.main(['--write'])


if __name__ == '__main__':
    main()
