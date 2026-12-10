"""Support level per Model (three levels, decided 10 Dec 2026; docs/support-levels.md), derived (never hand-entered)
from the hardware files, the unit registry, the table fits, the selection gate and the user reports, written for the
integration (custom_components/wp_optimizer/hardware/support.yaml) and the docs (docs/supported-models.md):

    unrated   no level: no table for the Model; Series defaults and local learning only
    bronze    table data (Panasonic and/or HP KEYMARK): the table fit, or the raw reference table ("table, not
              fitted"); a table fit ships when it beats the raw table on held-out table points (table_fits.py),
              its held-out score is kept as information
    silver    OEM live data beats the tables: the Series' live-data fit passed the selection gate (gate.py: beats the
              independent table fits on held-out OEM data), with at least levels.silver_min_units qualifying units
              and levels.silver_min_winters full winters
    gold      Silver and verified: at least one accepted user report for this Model that does not contradict the
              model (user_reports.py)

A "verified by N users" badge shows at every level; a contradicting report removes the verification and adds a note.
A Model moves up only through these files (thresholds in config/base.yaml, levels: and gate:).

    python -m tools.modelbuild.support --write      (from the repository root)
    python -m tools.modelbuild.support --check
"""
from __future__ import annotations

import argparse
import os
import sys

from . import core, gate, keymark, registry, table_fits, tables, user_reports

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', '..'))
HW_OUT = os.path.join(ROOT, 'custom_components', 'wp_optimizer', 'hardware', 'support.yaml')
DOC_OUT = os.path.join(ROOT, 'docs', 'supported-models.md')
HEISHAMON = os.path.join(ROOT, 'custom_components', 'wp_optimizer', 'hardware', 'heishamon_models.yaml')
QUALIFYING = ('in', 'partial', 'holdout')
LEVELS = ('gold', 'silver', 'bronze', 'unrated')
LEVEL_TEXT = {'gold': 'Gold', 'silver': 'Silver', 'bronze': 'Bronze', 'unrated': 'Unrated'}
LEVEL_MEANS = {'gold': 'live data, verified by users', 'silver': 'live data beats the tables',
               'bronze': 'table data', 'unrated': 'no table: Series defaults and local learning'}
GATE_TEXT = {'live': 'live data wins', 'tables': 'table data kept'}
GATE_LEGACY = {'gold': 'live', 'silver': 'tables'}         # gate.yaml written before the three levels (10 Dec 2026)


def gate_decision(g: dict | None) -> str | None:
    """The gate's decision for a Series: 'live' (the live-data fit wins) or 'tables'; None when not gated."""
    d = (g or {}).get('decision')
    return GATE_LEGACY.get(d, d)
LEVELS_DOC = 'support-levels.md'


def _q(s) -> str:
    return '"' + str(s).replace('\\', '/').replace('"', "'") + '"'


def _parse(path: str) -> dict:
    C = core.load_module('config')
    with open(path, encoding='utf-8') as f:
        return C.parse(f.read())


def _levels_cfg() -> dict:
    lv = _parse(os.path.join(os.path.dirname(__file__), 'config', 'base.yaml')).get('levels') or {}
    return {'silver_min_units': int(lv.get('silver_min_units', 2)),
            'silver_min_winters': int(lv.get('silver_min_winters', 1))}


def build() -> list[dict]:
    HC = core.load_module('hardware_config')
    series, models = HC.load_series(), HC.load_models()
    fm = HC.load_fitted_model()
    fitted = set(fm.get('series') or [])
    per_hw = set((fm.get('per_hardware') or {}).keys())
    reg = registry.load()
    T = core.load_module('reference_tables_data').TABLES
    km = {m: (sid, cert, date) for sid, (cert, date, ms) in keymark.SUBTYPES.items() for m in ms}
    gd = gate.load()
    gates = gd.get('series') or {}
    tfl = table_fits.load()
    tf = {m: dict(v, label=lab, job=r.get('job'), run=r.get('run') or tfl.get('run'), decision=r.get('decision')) for lab, r in (tfl.get('labels') or {}).items()
          for m, v in (r.get('models') or {}).items()}
    ur = user_reports.per_model()
    cfg = _levels_cfg()
    est = level2_estimate(gates)
    out = []
    for code in sorted(models, key=lambda c: (models[c].get('series') or '', c)):
        m = models[code]
        sk = m.get('series')
        s = series.get(sk) or {}
        units = [u for u in reg if u['series'] == sk and u['status'] in QUALIFYING]
        own = [int(u['id']) for u in units if u.get('model') == code]
        src = []
        has_table = code in T or code in tables.SUPPLEMENT
        if code in T:
            src.append({'kind': 'panasonic_table',
                        'ref': T[code].get('source') or f'service manual capacity table ({T[code]["name"]})'})
        elif code in tables.SUPPLEMENT:
            src.append({'kind': 'panasonic_table', 'ref': tables.SUPPLEMENT[code]['source']})
        if code in km:
            sid, cert, date = km[code]
            src.append({'kind': 'keymark', 'ref': f'HP KEYMARK certificate {cert} ({date}), subtype {sid}'})
        g = gates.get(sk) or {}
        t = tf.get(code)
        # Bronze from the tables (the table fit's held-out score is information, not a bar)
        if t and t.get('passed'):
            level, why = 'bronze', f"table fit: {t['holdout_abs_pct']} % on held-out table points ({t['job']})"
            if t.get('common_raw_abs_pct') is not None:
                why = (f"table fit: {t['common_fit_abs_pct']} % on held-out table points, raw table "
                       f"{t['common_raw_abs_pct']} % ({t['job']})")
        elif has_table:
            level = 'bronze'
            why = 'table, not fitted' + (f" ({t['decision']})" if t and t.get('decision') else
                                         f" (table fit {t['holdout_abs_pct']} % on held-out points)"
                                         if t and t.get('holdout_abs_pct') is not None else '')
        else:
            level, why = 'unrated', ('HP KEYMARK data, not fitted yet' if code in km else 'no table')
        # Silver through the gate, the units and the winters
        silver_pending = None
        if units:
            dec = gate_decision(g)
            if not g:
                silver_pending = 'live data not gated yet'
            elif dec != 'live':
                why += f"; live data not better than table data ({g.get('reason')})"
            elif len(units) < cfg['silver_min_units']:
                silver_pending = f"gate passed, but {len(units)} qualifying unit(s) (needs {cfg['silver_min_units']})"
            elif (g.get('full_winters') or 0) < cfg['silver_min_winters']:
                silver_pending = f"gate passed, but no full winter of data yet (needs {cfg['silver_min_winters']})"
            elif sk not in fitted:                          # Silver means the integration runs the live-data fit
                silver_pending = 'gate passed, but the live-data fit is not shipped (hardware/fitted_model.yaml series)'
            else:
                level, why = 'silver', g.get('reason')
        # Gold: Silver and verified by users
        rep = ur.get(code) or {}
        verified = bool(rep.get('verified'))
        gold_pending = None
        if level == 'silver' and verified:
            level = 'gold'
        elif level == 'silver':
            gold_pending = 'no accepted user report yet' if not rep.get('note') else 'user reports contradict the model'
        if level in ('silver', 'gold'):
            sc = g.get('live') or {}
            exp_src = f"held-out OEM test data of the {sk} Series' units, gate run {gd.get('live_run')}"
        elif level == 'bronze' and g.get('tables'):
            sc = g['tables']
            exp_src = f"held-out OEM test data of the {sk} Series' units, table fit {gd.get('tables_run')}"
        elif level == 'bronze' and est:
            sc = est
            exp_src = f"estimated from the table fits of Series {', '.join(est['series'])} on their held-out OEM test data"
        else:
            sc, exp_src = {}, None
        fl = m.get('frequency_limits') or []
        fsrc = next((r.get('source') for r in fl if r.get('source')), None)
        deice = s.get('deice_rule') or {}
        if deice.get('value') is None and isinstance(s.get('deice'), dict):   # the H files' deice block (pipe line)
            line = s['deice'].get('pipe_line_c') or {}
            if line.get('value') is not None:
                deice = {'value': line['value'], 'source': line.get('source')}
        name = (s.get('name') or '').lower()
        out.append({
            'model': code, 'series': sk, 'level': level, 'level_text': LEVEL_TEXT[level], 'level_means': LEVEL_MEANS[level],
            'gate': why, 'silver_pending': silver_pending, 'gold_pending': gold_pending, 'verified_by': rep.get('n', 0), 'verification_note': rep.get('note'),
            'help': f'docs/{LEVELS_DOC}#{level}',
            'type': 'hydraulic split' if 'hydraulic split' in name else 'split' if 'split' in name else
                    'monobloc' if 'monobloc' in name else None,
            'refrigerant': HC.value(s.get('refrigerant')),
            'coverage': {'model_file': True, 'series_file': bool(s), 'reference_table': has_table,
                         'cycle_model': sk in fitted or code in per_hw or sk in per_hw},
            'gate_live': g.get('live') if g else None, 'gate_tables': g.get('tables') if g else None,
            'series_units': sorted(int(u['id']) for u in units), 'own_units': sorted(own),
            'in_fitted_model': sk in fitted or code in per_hw, 'table_sources': src,
            'table_fit_holdout_abs_pct': (t or {}).get('holdout_abs_pct'),
            'expected_mape_pct': sc.get('mape_pct'), 'expected_bias_pct': sc.get('bias_pct'),
            'expected_cold_mape_pct': sc.get('cold_mape_pct'), 'expected_source': exp_src,
            'reported_unit_heat_factor': rep.get('unit_heat_factor_median'),
            'reported_frequency_limits': rep.get('frequency_limits_median') or {},
            'deice_rule': deice.get('value') is not None,
            'deice_source': deice.get('source') or deice.get('note'),
            'frequency_limits_source': fsrc,
        })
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
         '# Support level per Model: gold, silver, bronze or unrated (docs/support-levels.md), the gate and table-fit',
         '# results behind it, the user-report badge and the expected accuracy.',
         'models:']
    for r in rows:
        L.append(f'  {r["model"]}:')
        for k in ('series', 'level', 'level_text', 'level_means', 'gate', 'silver_pending', 'gold_pending', 'verification_note', 'help',
                  'type', 'refrigerant'):
            L.append(f'    {k}: {"null" if r[k] is None else _q(r[k])}')
        L.append(f'    verified_by: {r["verified_by"]}')
        L.append(f'    table_fit_holdout_abs_pct: {"null" if r["table_fit_holdout_abs_pct"] is None else r["table_fit_holdout_abs_pct"]}')
        L.append(f'    reported_unit_heat_factor: {"null" if r["reported_unit_heat_factor"] is None else r["reported_unit_heat_factor"]}')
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
    cold = f", <−2 °C {_pct(sc['cold_mape_pct'])} (n {sc.get('cold_n', '?')})" if sc.get('cold_mape_pct') is not None else ''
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
           'Every Model has a support level ([what the levels mean and how to help](support-levels.md)):', '',
           '- **Bronze**: table data (Panasonic tables and/or HP KEYMARK): the table fit, or the raw reference table '
           '("table, not fitted"); the table fit\'s score on held-out table points is shown as information.',
           '- **Silver**: OEM live data beats the tables: trained on live data from public MID-metered units '
           '([units](units.md)), and shown to beat the table fits on held-out data (the selection gate), with enough '
           'units and a full winter of data.',
           '- **Gold**: Silver, and verified by users: at least one accepted user report that does not contradict '
           'the model.',
           '- **Unrated**: no table for the Model; Series defaults and local learning only.', '',
           '"Verified by N users" counts accepted user reports for that Model at any level; a report that shows the '
           'model is off removes the verification and adds a note. Thresholds: `levels:` and `gate:` in '
           '`tools/modelbuild/config/base.yaml`.', '',
           '**Out-of-sample accuracy**: the electricity at the measured heat on public test data never used for '
           'fitting (the newest winter and held-out units): mean abs error (MAPE), mean bias, and the MAPE below '
           '−2 °C outdoor.', '']
    if gs:
        out += [f"Gate: live-data run {gd.get('live_run')}, table-data run {gd.get('tables_run')}, test data from "
                f"{gd.get('test_from')}, decided {gd.get('decided')}.", '',
                '| Series | Live data | Table data | Gate | Why |', '|---|---|---|---|---|']
        for sk, r in gs.items():
            out.append(f"| {sk} | {_score(r.get('live'))} | {_score(r.get('tables'))} | {GATE_TEXT.get(gate_decision(r), r['decision'])} | "
                       f"{r['reason'].replace('|', '/')} |")
        est = level2_estimate(gs)
        if est:
            out += ['', f"Expected for a Bronze Model (table data only): {_score(est)} (estimated from Series "
                        f"{', '.join(est['series'])})."]
    else:
        out.append('Not gated yet: no Model is Silver until the gate has run (shown as "Silver pending").')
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
        if r['expected_source'] and r['expected_source'].startswith('estimated') and acc != '—':
            acc += ' (' + r['expected_source'] + ')'
        deice = 'yes' if r['deice_rule'] else 'no'
        fq = r['frequency_limits_source'] or '—'
        fq = fq if len(fq) <= 100 else fq[:99].rstrip() + '…'
        heisha = ('yes' if r['model'] in hm_codes else 'no') if hm else '—'
        lvl = f"**{r['level_text']}** ([?]({LEVELS_DOC}#{r['level']})): {r['level_means']}"
        if r['silver_pending']:
            lvl += f"; Silver pending ({r['silver_pending']})"
        if r['gold_pending']:
            lvl += f"; Gold pending ({r['gold_pending']})"
        if r['verified_by']:
            lvl += f"; ✔ verified by {r['verified_by']} user{'s' if r['verified_by'] > 1 else ''}"
        if r['verification_note']:
            lvl += f"; note: {r['verification_note']}"
        lvl += f" — {r['gate']}" if r['gate'] else ''
        if r['table_fit_holdout_abs_pct'] is not None and r['level'] == 'bronze':
            acc = f"table fit {r['table_fit_holdout_abs_pct']} % on held-out table points; OEM: " + acc
        cells = [r['model'], r['series'], r['type'] or '—', r['refrigerant'] or '—', heisha, cov, lvl,
                 '; '.join(src) or '—', acc, deice, fq]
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
                     f"**Unrated** ([?]({LEVELS_DOC}#unrated)): not covered yet" + (f' ({gaps})' if gaps else ''), src, '—', '—', '—']
            out.append('| ' + ' | '.join(str(c).replace('|', '/') for c in cells) + ' |')
    out += ['', '## Units', '',
            'Every public Panasonic system looked at ([units](units.md) has the meters and decisions). Test scores: '
            'out of sample (from the gate run): the live-data fit (Silver) and the table-data fit (Bronze).', '',
            '| Unit | Series | Model | Status | Reason | Live-data fit (Silver) | Table-data fit (Bronze) |', '|---:|---|---|---|---|---|---|']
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
