"""Ship a live-data joint fit (a joint_fit result file) as the fitted model (hardware/fitted_model.yaml, ADR-0001).

    python -m tools.modelbuild.ship_fit <result.json> --round RC1 --run 48480399444 --series J,TC,L [--write]

- `parameters`: the fit's shared values (the base Series', e.g. J's).
- `per_hardware`: per fitted hardware (a Series, or a Model such as WDG09LE5 for the build label L9) its own "name@hw"
  values; a parameter group of the fit (`--hw-group JD:TC+L:...`, "name@JD") is written out into each member Series'
  entries (the integration has no groups), below the Series' own values, as cycle_model.for_hw resolves them.
- The table-fitted Models already shipped (`table_series`, table_fits.py --ship) keep exactly their parameter sets: their
  entries are rewritten against the new shared values (only what differs and is no hardware constant).
- `series`: the live-data Series the integration uses the fitted model for (`--series`, the ones that passed the gate
  and are Gold, support.py) plus the table Series; a fitted Series not listed (e.g. M: no qualifying units) keeps its
  per_hardware values but its Models stay on their reference tables (hardware_config.FittedModel.for_model).

Checks before writing: every shipped Model resolves to the same parameter set as the fit (cycle_model.for_hw with the
fit's groups), every table Model to the same set as before, and hardware_config.check_fitted finds no problem.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os

from . import core
from .units import LABEL_HW

HERE = os.path.dirname(__file__)
FM = os.path.join(HERE, '..', '..', 'custom_components', 'wp_optimizer', 'hardware', 'fitted_model.yaml')
MANIFEST = os.path.join(HERE, '..', '..', 'custom_components', 'wp_optimizer', 'manifest.json')


def _v(x) -> str:
    if isinstance(x, bool):
        return 'true' if x else 'false'
    x = round(float(x), 6)
    return repr(int(x)) + '.0' if x == int(x) and abs(x) < 1e15 else repr(x)


def _q(s) -> str:
    return '"' + str(s).replace('"', "'") + '"'


def _groups(doc: dict, hw_names: set[str]) -> dict[str, list[str]]:
    """{group: [member hardware]} from the result's "name@group" keys and the round's --hw-group spec (flags)."""
    out = {}
    for spec in (doc.get('hw_group') or '').split(','):
        if spec.count(':') == 2:
            g, members, _ = spec.split(':')
            out[g] = [LABEL_HW.get(m, m) for m in members.split('+')]
    unknown = {k.partition('@')[2] for k in doc['params'] if '@' in k} - hw_names - set(out)
    if unknown:
        raise SystemExit(f'groups {sorted(unknown)} without members: pass --hw-group as in the round (e.g. JD:TC+L:eta)')
    return out


def build(doc: dict, old: dict, series: list[str], groups: dict[str, list[str]], meta: dict):
    RF = core.load()[0]
    HC = core.load_module('hardware_config')
    S, M = HC.load_series(), HC.load_models()
    p = RF.from_legacy(doc['params'])
    shared = {k: float(v) for k, v in p.items() if '@' not in k and k in RF.PARAMS and isinstance(v, (int, float))}
    missing = [k for k in RF.PARAMS if k not in shared and k not in RF.OPTIONAL_PARAMS]
    for k in missing:                                       # not in the result: the old shipped value
        shared[k] = float((old.get('parameters') or {})[k])
    hw_fit = sorted({k.partition('@')[2] for k in p if '@' in k} - set(groups))
    for h in hw_fit:
        if h not in S and h not in M:
            raise SystemExit(f'fitted hardware {h!r}: no Series or Model file')
    per: dict[str, dict] = {}
    for h in hw_fit:                                       # the fit's own entries, with the group's below them
        e = {}
        for g, members in groups.items():
            if h in members:
                e.update({k.partition('@')[0]: float(v) for k, v in p.items() if k.endswith('@' + g)})
        e.update({k.partition('@')[0]: float(v) for k, v in p.items() if k.endswith('@' + h)})
        per[h] = {k: v for k, v in e.items() if k in RF.PARAMS}
    for g, members in groups.items():                     # a member without own entries
        for h in members:
            if h not in per:
                per[h] = {k.partition('@')[0]: float(v) for k, v in p.items() if k.endswith('@' + g)}
    fit_p = {**RF.defaults(), **p}
    base = doc.get('series') or 'J'
    covered = [code for code, mdl in M.items() if mdl.get('series') in hw_fit or code in hw_fit or mdl.get('series') == base
               or any(mdl.get('series') in mm for mm in groups.values())]
    for g, members in groups.items():                     # the fit's view: with its groups
        for h in members:
            RF.set_group(h, g)
    try:
        want = {code: dict(RF.for_hw(fit_p, code)) for code in covered}
    finally:
        for members in groups.values():
            for h in members:
                RF.set_group(h, None)
    # the plate exchanger fitted per m² of plate (--uaw-area): the integration takes the conductance itself, per
    # Series (the base Series' in the shared set), per Model where a Model's area differs from its Series'
    PW = 'plate_hex_water_ua_kw_per_k'
    if 'plate_hex_ua_per_area_kw_per_k_m2' in p and 'plate_hex_ua_per_area_kw_per_k_m2' not in RF.PARAMS:
        by_s: dict[str, list] = {}
        for code in covered:
            by_s.setdefault(M[code].get('series'), []).append(code)
        for sid, codes in by_s.items():
            vals = {code: float(want[code][PW]) for code in codes}
            v0 = vals[codes[0]] if len({round(v, 9) for v in vals.values()}) == 1 else None
            if sid == base:
                shared[PW] = v0 if v0 is not None else sum(vals.values()) / len(vals)
            else:
                per.setdefault(sid, {})[PW] = v0 if v0 is not None else sum(vals.values()) / len(vals)
            if v0 is None:
                for code, v in vals.items():
                    per.setdefault(code, {})[PW] = v
    # the table-fitted Models: the same parameter set as before against the new shared values
    old_p = HC.fitted_parameters(old)
    tser = list(old.get('table_series') or [])
    table_models = [m for m in (old.get('per_hardware') or {}) if (M.get(m) or {}).get('series') in tser]
    for m in table_models:
        q = RF.for_hw(old_p, m)
        const = {**RF.HARDWARE.get((M[m] or {}).get('series'), {}), **RF.HARDWARE.get(m, {})}
        per[m] = {k: float(q[k]) for k in RF.PARAMS if k in q and k not in const and isinstance(q[k], (int, float))
                  and abs(float(q[k]) - shared[k]) > 1e-12}
    lst = list(series) + [s for s in tser if s not in series]
    fm = {'header': meta, 'series': lst, 'table_series': tser, 'solver': {'newton': bool(p.get('_newton', doc.get('newton', True)))},
          'parameters': shared, 'per_hardware': per}
    # checks
    probs = HC.check_fitted(fm, S, M)
    if probs:
        raise SystemExit('check_fitted: ' + '; '.join(probs))
    new_p = HC.fitted_parameters(fm)
    worst = []
    for code in covered:                                   # the integration's view: no groups
        a, b = want[code], RF.for_hw(new_p, code)
        d = [k for k in RF.PARAMS if isinstance(a.get(k), (int, float))
             and abs(float(a[k]) - float(b.get(k, 1e99))) > 1e-5 * max(1.0, abs(float(a[k])))]
        if d:
            worst.append(f'{code}: {d[:5]}')
    for m in table_models:
        a, b = RF.for_hw(old_p, m), RF.for_hw(new_p, m)
        d = [k for k in RF.PARAMS if isinstance(a.get(k), (int, float)) and abs(float(a[k]) - float(b.get(k, 1e99))) > 1e-9]
        if d:
            worst.append(f'table Model {m}: {d[:5]}')
    if worst:
        raise SystemExit('the shipped file does not reproduce the fit: ' + '; '.join(worst))
    return fm, hw_fit


def to_yaml(fm: dict) -> str:
    h = fm['header']
    L = ['# Generated by the model build (tools/modelbuild): the one jointly fitted parameter set of the cycle model.',
         '# Never edit by hand (ADR-0001); the integration refuses a file that does not match its hardware files or code.',
         '# Written by tools/modelbuild/ship_fit.py (live-data fit) and table_fits.py --ship (table-fitted Models).',
         'header:', '  format: 1']
    for k in ('fit_round', 'date', 'code_version', 'run'):
        L.append(f'  {k}: {_q(h[k])}')
    L.append('  units: [' + ', '.join(str(u) for u in h['units']) + ']')
    for k in ('data_months', 'description'):
        L.append(f'  {k}: {_q(h[k])}')
    L.append('series: [' + ', '.join(_q(s) for s in fm['series']) + ']')
    L.append('table_series: [' + ', '.join(_q(s) for s in fm['table_series']) + ']')
    L += ['solver:', f'  newton: {_v(fm["solver"]["newton"])}', 'parameters:']
    L += [f'  {k}: {_v(v)}' for k, v in fm['parameters'].items()]
    L.append('per_hardware:')
    for hw, e in fm['per_hardware'].items():
        L.append(f'  {hw}:' + ('' if e else ' {}'))
        L += [f'    {k}: {_v(v)}' for k, v in e.items()]
    return '\n'.join(L) + '\n'


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('result', help='joint_fit result json (the live-data fit to ship)')
    ap.add_argument('--round', required=True)
    ap.add_argument('--run', required=True, help='GitHub Actions run id')
    ap.add_argument('--series', required=True, help='live-data Series the integration uses the fit for (Gold), e.g. J,TC,L')
    ap.add_argument('--hw-group', default='', help="the round's --hw-group spec (e.g. JD:TC+L:eta+e1+es+kinv)")
    ap.add_argument('--description', default='')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args(argv)
    with open(a.result) as f:
        doc = json.load(f)
    doc['hw_group'] = a.hw_group
    C = core.load_module('config')
    with open(FM, encoding='utf-8') as f:
        old = C.parse(f.read())
    HC = core.load_module('hardware_config')
    S, M = HC.load_series(), HC.load_models()
    groups = _groups(doc, set(S) | set(M))
    units = sorted(int(u) for u, v in (doc.get('validation_pooled') or {}).items() if isinstance(v, dict))
    with open(MANIFEST) as f:
        ver = json.load(f)['version']
    meta = {'format': 1, 'fit_round': a.round, 'date': (doc.get('built') or str(dt.date.today()))[:10], 'code_version': ver,
            'run': f'GitHub Actions run {a.run}', 'units': units,
            'data_months': f"heating months from {doc.get('data_from', '2023-10')}, 1-minute steady rows before the test start "
                           f"(test from {doc.get('test_from', '2026-10-01')}, held out)",
            'description': a.description or f'round {a.round} (run {a.run})'}
    fm, hw_fit = build(doc, old, [s for s in a.series.split(',') if s], groups, meta)
    print('series:', fm['series'], '| fitted hardware:', hw_fit, '| groups:', groups)
    for h in hw_fit:
        print(f'  {h}: ' + ', '.join(f'{k}={round(v, 4)}' for k, v in fm['per_hardware'][h].items()))
    if a.write:
        with open(FM, 'w', encoding='utf-8') as f:
            f.write(to_yaml(fm))
        C2 = core.load_module('config')
        with open(FM, encoding='utf-8') as f:
            back = C2.parse(f.read())
        probs = HC.check_fitted(back, S, M)
        print('written', FM, 'check:', probs or 'ok')


if __name__ == '__main__':
    main()
