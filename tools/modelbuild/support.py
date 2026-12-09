"""Support level per Model, derived (never hand-entered) from the hardware files, the unit registry and the table
sources, and written for the integration (custom_components/wp_optimizer/hardware/support.yaml) and the docs
(docs/supported-models.md):

    live     level 1, "trained on live data": the Model's Series has qualifying public units in the registry
             (config/units.yaml: status in / partial / holdout; MID class-2 heat and class-1 electricity meters)
             and passed the selection gate
    tables   level 2, "trained on table data": no qualifying units, but manufacturer tables (Panasonic service-manual
             capacity tables, HP KEYMARK EN 14825 / EN 14511 points)
    none     neither

A Model moves from level 2 to level 1 by itself once its Series gets a qualifying unit in the registry (the next
`--write`; the test fails while the generated files are stale) — but only through the selection gate
(gate.py, config/gate.yaml): level 1 ships only where it beats level 2 on held-out data. The expected accuracy per
Model is its Series' score at the shipped level in that gate.

    python -m tools.modelbuild.support --write      (from the repository root)
    python -m tools.modelbuild.support --check
"""
from __future__ import annotations

import argparse
import os
import sys

from . import core, gate, keymark, registry, tables

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', '..'))
HW_OUT = os.path.join(ROOT, 'custom_components', 'wp_optimizer', 'hardware', 'support.yaml')
DOC_OUT = os.path.join(ROOT, 'docs', 'supported-models.md')
HEISHAMON = os.path.join(ROOT, 'custom_components', 'wp_optimizer', 'hardware', 'heishamon_models.yaml')
QUALIFYING = ('in', 'partial', 'holdout')
LEVEL_TEXT = {'live': 'trained on live data', 'tables': 'trained on table data', 'none': 'not supported'}


def _q(s) -> str:
    return '"' + str(s).replace('\\', '/').replace('"', "'") + '"'


def _parse(path: str) -> dict:
    C = core.load_module('config')
    with open(path, encoding='utf-8') as f:
        return C.parse(f.read())


def build() -> list[dict]:
    HC = core.load_module('hardware_config')
    series, models = HC.load_series(), HC.load_models()
    fitted = set(HC.load_fitted_model().get('series') or [])
    reg = registry.load()
    T = core.load_module('reference_tables_data').TABLES
    km = {m: (sid, cert, date) for sid, (cert, date, ms) in keymark.SUBTYPES.items() for m in ms}
    gates = (gate.load().get('series') or {})
    out = []
    for code in sorted(models, key=lambda c: (models[c].get('series') or '', c)):
        m = models[code]
        sk = m.get('series')
        s = series.get(sk) or {}
        units = [u for u in reg if u['series'] == sk and u['status'] in QUALIFYING]
        own = [int(u['id']) for u in units if u.get('model') == code]
        src = []
        if code in T:
            src.append({'kind': 'panasonic_table', 'ref': f'service manual capacity table ({T[code]["name"]})'})
        elif code in tables.SUPPLEMENT:
            src.append({'kind': 'panasonic_table', 'ref': tables.SUPPLEMENT[code]['source']})
        if code in km:
            sid, cert, date = km[code]
            src.append({'kind': 'keymark', 'ref': f'HP KEYMARK certificate {cert} ({date}), subtype {sid}'})
        g = (gates.get(sk) or {})
        if units and g.get('decision') == 'live':               # level 1 only through the gate (gate.py)
            level, why = 'live', g.get('reason')
        elif src:
            level = 'tables'
            why = g.get('reason') if g else ('live data not gated yet' if units else 'no qualifying public units')
        else:
            level, why = 'none', 'no qualifying public units and no tables'
        shipped = g.get(level) if level in ('live', 'tables') and g else None
        fl = m.get('frequency_limits') or []
        fsrc = next((r.get('source') for r in fl if r.get('source')), None)
        deice = s.get('deice_rule') or {}
        if deice.get('value') is None and isinstance(s.get('deice'), dict):   # the H files' deice block (pipe line)
            line = s['deice'].get('pipe_line_c') or {}
            if line.get('value') is not None:
                deice = {'value': line['value'], 'source': line.get('source')}
        name = (s.get('name') or '').lower()
        out.append({
            'model': code, 'series': sk, 'level': level, 'level_text': LEVEL_TEXT[level], 'gate': why,
            'type': 'hydraulic split' if 'hydraulic split' in name else 'split' if 'split' in name else
                    'monobloc' if 'monobloc' in name else None,
            'refrigerant': HC.value(s.get('refrigerant')),
            'coverage': {'model_file': True, 'series_file': bool(s), 'reference_table': code in T or code in tables.SUPPLEMENT,
                         'cycle_model': sk in fitted or sk in gates},
            'gate_live': g.get('live') if g else None, 'gate_tables': g.get('tables') if g else None,
            'series_units': sorted(int(u['id']) for u in units), 'own_units': sorted(own),
            'in_fitted_model': sk in fitted, 'table_sources': src,
            'expected_mape_pct': (shipped or {}).get('mape_pct'), 'expected_bias_pct': (shipped or {}).get('bias_pct'),
            'expected_cold_mape_pct': (shipped or {}).get('cold_mape_pct'),
            'expected_source': (f"held-out OEM test data of the {sk} Series' units, gate run "
                                f"{gate.load().get('live_run' if level == 'live' else 'tables_run')}") if shipped else None,
            'deice_rule': deice.get('value') is not None,
            'deice_source': deice.get('source') or deice.get('note'),
            'frequency_limits_source': fsrc,
        })
    est = level2_estimate(gates)
    for r in out:
        if r['level'] == 'tables' and r['expected_mape_pct'] is None and est:
            r['expected_mape_pct'], r['expected_bias_pct'], r['expected_cold_mape_pct'] = est['mape_pct'], est['bias_pct'], est['cold_mape_pct']
            r['expected_source'] = f"estimated from the table-data fits of Series {', '.join(est['series'])} on their held-out OEM test data"
    return out


def level2_estimate(gates: dict) -> dict | None:
    """What a table-trained Model can expect: the mean over the gated Series of the table-data fit's test scores."""
    tb = {sk: g['tables'] for sk, g in gates.items() if g.get('tables') and g['tables'].get('mape_pct') is not None}
    if not tb:
        return None
    mean = lambda k: (round(sum(v[k] for v in tb.values() if v.get(k) is not None) /
                            max(1, sum(1 for v in tb.values() if v.get(k) is not None)), 2)
                      if any(v.get(k) is not None for v in tb.values()) else None)
    return {'series': sorted(tb), 'mape_pct': mean('mape_pct'), 'bias_pct': mean('bias_pct'), 'cold_mape_pct': mean('cold_mape_pct')}


def heishamon_models() -> list[dict]:
    """The Models HeishaMon recognises (hardware/heishamon_models.yaml, identifiers only), when present."""
    if not os.path.exists(HEISHAMON):
        return []
    doc = _parse(HEISHAMON)
    out, seen = [], set()
    for m in (doc.get('models') or []):                      # one row per outdoor / monobloc unit
        code = isinstance(m, dict) and (m.get('outdoor_code') or m.get('code'))
        if code and code not in seen:
            seen.add(code)
            out.append({**m, 'code': code})
    return out


def to_yaml(rows: list[dict]) -> str:
    L = ['# Generated by tools/modelbuild/support.py (python -m tools.modelbuild.support --write); do not edit.',
         '# Support level per Model: live (trained on live data: qualifying public units of its Series in the',
         '# model build\'s unit registry), tables (trained on table data: manufacturer tables only), none.',
         'models:']
    for r in rows:
        L.append(f'  {r["model"]}:')
        for k in ('series', 'level', 'level_text', 'gate', 'type', 'refrigerant'):
            L.append(f'    {k}: {"null" if r[k] is None else _q(r[k])}')
        L.append(f'    series_units: [{", ".join(map(str, r["series_units"]))}]')
        L.append(f'    own_units: [{", ".join(map(str, r["own_units"]))}]')
        L.append(f'    in_fitted_model: {"true" if r["in_fitted_model"] else "false"}')
        if r['table_sources']:
            L.append('    table_sources:')
            for t in r['table_sources']:
                L.append(f'      - kind: {_q(t["kind"])}')
                L.append(f'        ref: {_q(t["ref"])}')
        else:
            L.append('    table_sources: []')
        for k in ('expected_mape_pct', 'expected_bias_pct', 'expected_cold_mape_pct'):
            L.append(f'    {k}: {"null" if r[k] is None else r[k]}')
        L.append(f'    expected_source: {"null" if r["expected_source"] is None else _q(r["expected_source"])}')
        L.append(f'    deice_rule: {"true" if r["deice_rule"] else "false"}')
        for k in ('deice_source', 'frequency_limits_source'):
            L.append(f'    {k}: {"null" if r[k] is None else _q(r[k])}')
    return '\n'.join(L) + '\n'


def _pct(x, sign=False) -> str:
    return '—' if x is None else (f'{x:+.2f} %' if sign else f'{x:.2f} %')


def _score(sc: dict | None) -> str:
    if not sc or sc.get('mape_pct') is None:
        return '—'
    cold = f", <−2 °C {_pct(sc['cold_mape_pct'])} (n {sc['cold_n']})" if sc.get('cold_mape_pct') is not None else ''
    return f"{_pct(sc['mape_pct'])}, bias {_pct(sc.get('bias_pct'), True)}{cold}"


def to_markdown(rows: list[dict]) -> str:
    gd = gate.load()
    gs = gd.get('series') or {}
    hm = heishamon_models()
    hm_codes = {str(m.get('code')) for m in hm if m.get('code')}
    out = ['# Supported Models and their accuracy', '',
           '<!-- generated from the hardware files, tools/modelbuild/config/units.yaml, config/gate.yaml and '
           'hardware/heishamon_models.yaml by `python -m tools.modelbuild.support --write`; do not edit (the Tests '
           'workflow fails when this file is stale) -->', '',
           'HeishaOpt\'s cycle model is fitted per Series. A Model has one of two support levels:', '',
           '- **Trained on live data** (level 1): its Series is fitted on public units with MID-metered heat and '
           'electricity ([units](units.md)).',
           '- **Trained on table data** (level 2): fitted on the manufacturer\'s tables only (Panasonic service-manual '
           'capacity tables, HP KEYMARK EN 14825 / EN 14511 points).', '',
           'Level 1 is used only where it beats level 2 on held-out data (the selection gate, '
           '`tools/modelbuild/gate.py`, thresholds under `gate:` in `tools/modelbuild/config/base.yaml`): both are '
           'scored on the same public test data never used for fitting (the newest winter and held-out units), and '
           'the level-2 fit never saw that Series\' live data. A Model moves to level 1 only through this gate.', '',
           '**Out-of-sample accuracy**: the electricity at the measured heat on that test data, mean abs error (MAPE) '
           'and mean bias, and the MAPE below −2 °C outdoor.', '']
    if gs:
        out += [f"Gate: live-data run {gd.get('live_run')}, table-data run {gd.get('tables_run')}, test data from "
                f"{gd.get('test_from')}, decided {gd.get('decided')}.", '',
                '| Series | Level 1 (live data) | Level 2 (table data) | Shipped | Why |', '|---|---|---|---|---|']
        for sk, r in gs.items():
            out.append(f"| {sk} | {_score(r.get('live'))} | {_score(r.get('tables'))} | {LEVEL_TEXT[r['decision']]} | "
                       f"{r['reason'].replace('|', '/')} |")
        est = level2_estimate(gs)
        if est:
            out += ['', f"Expected for a Model trained on table data only: {_score(est)} (estimated from Series "
                        f"{', '.join(est['series'])})."]
    else:
        out.append('Not gated yet: every Model ships table data until the gate has run.')
    out += ['', '## Models', '',
            'Coverage: **M** Model file, **S** Series file, **T** reference table, **C** cycle model fitted.', '',
            '| Model | Series | Type | Refrigerant | HeishaMon | Coverage | Support level | Sources | '
            'Out-of-sample accuracy (shipped level) | Deice rule | Frequency limits source |',
            '|---|---|---|---|---|---|---|---|---|---|---|']
    for r in rows:
        cov = ' '.join(k for k, f in (('M', 'model_file'), ('S', 'series_file'), ('T', 'reference_table'),
                                       ('C', 'cycle_model')) if r['coverage'][f]) or '—'
        src = [f"{len(r['series_units'])} public units ({len(r['own_units'])} of this Model)"] if r['series_units'] else []
        src += [t['ref'] for t in r['table_sources']]
        acc = _score({'mape_pct': r['expected_mape_pct'], 'bias_pct': r['expected_bias_pct'],
                      'cold_mape_pct': r['expected_cold_mape_pct'], 'cold_n': '…'})
        if r['expected_source'] and r['expected_source'].startswith('estimated'):
            acc += ' (' + r['expected_source'] + ')'
        deice = 'yes' if r['deice_rule'] else 'no'
        fq = r['frequency_limits_source'] or '—'
        fq = fq if len(fq) <= 100 else fq[:99].rstrip() + '…'
        heisha = ('yes' if r['model'] in hm_codes else 'no') if hm else '—'
        cells = [r['model'], r['series'], r['type'] or '—', r['refrigerant'] or '—', heisha, cov,
                 r['level_text'] + (f" ({r['gate']})" if r['gate'] else ''), '; '.join(src) or '—', acc, deice, fq]
        out.append('| ' + ' | '.join(str(c).replace('|', '/') for c in cells) + ' |')
    have = {r['model'] for r in rows}
    for m in hm:
        code = str(m.get('code') or '')
        if code and code not in have:
            km = [f"HP KEYMARK certificate {k.get('certificate')}" for k in (m.get('keymark') or []) if isinstance(k, dict)]
            src = '; '.join(([f"Panasonic table {m['panasonic_table']}"] if m.get('panasonic_table') else []) + km) or '—'
            gaps = ', '.join(str(g) for g in (m.get('gaps') or []))
            cov = 'T' if (m.get('heishaopt') or {}).get('reference_table') else '—'
            cells = [code, m.get('series') or '—', m.get('type') or '—', m.get('refrigerant') or '—', 'yes', cov,
                     LEVEL_TEXT['none'] + (f' ({gaps})' if gaps else ''), src, '—', '—', '—']
            out.append('| ' + ' | '.join(str(c).replace('|', '/') for c in cells) + ' |')
    out += ['', '## Units', '',
            'Every public Panasonic system looked at ([units](units.md) has the meters and decisions). Test scores: '
            'out of sample (from the gate run), level 1 / level 2.', '',
            '| Unit | Series | Model | Status | Reason | Level 1 (live data) | Level 2 (table data) |', '|---:|---|---|---|---|---|---|']
    gu = gd.get('units') or {}
    for u in sorted(registry.load(), key=lambda u: (u['series'], int(u['id']))):
        sc = gu.get(f"u{u['id']}") or {}
        out.append(f"| {u['id']} | {u['series']} | {u.get('model')} | {u['status']} | {u['reason'].replace('|', '/')} | "
                   f"{_score(sc.get('live'))} | {_score(sc.get('tables'))} |")
    return '\n'.join(out) + '\n'


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    rows = build()
    want = {HW_OUT: to_yaml(rows), DOC_OUT: to_markdown(rows)}
    if a.write:
        for p, t in want.items():
            with open(p, 'w', encoding='utf-8') as f:
                f.write(t)
            print('wrote', os.path.relpath(p, ROOT))
        return 0
    stale = [p for p, t in want.items() if not os.path.exists(p) or open(p, encoding='utf-8').read() != t]
    for p in stale:
        print('stale:', os.path.relpath(p, ROOT), '(python -m tools.modelbuild.support --write)')
    if not a.check:
        sys.stdout.write(want[DOC_OUT])
    return 1 if stale else 0


if __name__ == '__main__':
    raise SystemExit(main())
