"""The unit registry (config/units.yaml): every public Panasonic system looked at, in or out of the joint fit and why.
units.py builds the build labels' unit lists from it, the OEM jobs take the data windows (from / until) and the held-out
units from it, and docs/units.md is generated from it.

    python -m tools.modelbuild.registry --check        validate (also a test: tests/test_unit_registry.py)
    python -m tools.modelbuild.registry --docs         write docs/units.md
"""
from __future__ import annotations

import argparse
import datetime as dt
import os

from . import core

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config', 'units.yaml')
DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'docs', 'units.md')
STATUS = ('in', 'partial', 'holdout', 'out')
SERIES = ('J', 'TC', 'L', 'M', 'H', 'H5', 'TCH', 'TCH16', 'unidentified')
LABELS = ('J', 'TC', 'L', 'L9', 'M', 'H', 'H5', 'TCH', 'TCH16')   # units.py LABEL_HW
REQUIRED = ('id', 'series', 'model', 'heat_meter', 'elec_meter', 'status', 'reason', 'decided')
KEYS = REQUIRED + ('label', 'from', 'until', 'revisit', 'notes')
_CACHE: dict = {}


def load(path: str = PATH) -> list[dict]:
    """The registry's units (a list of mappings, in file order)."""
    if path not in _CACHE:
        C = core.load_module('config')
        with open(path, encoding='utf-8') as f:
            doc = C.parse(f.read())
        _CACHE[path] = list((doc or {}).get('units') or [])
    return _CACHE[path]


def by_id(path: str = PATH) -> dict[int, dict]:
    return {int(u['id']): u for u in load(path)}


def _date(s) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(s))
    except ValueError:
        return None


def validate(path: str = PATH) -> list[str]:
    """Problems in the registry (empty: valid): required fields, known status / Series / label, a Model file for a
    unit the fits may use, valid dates and windows, unique ids, a window on a partial unit."""
    HC = core.load_module('hardware_config')
    models = HC.load_models()
    errors, seen = [], set()
    for i, u in enumerate(load(path)):
        w = f"unit {u.get('id', f'#{i}')}"
        for k in REQUIRED:
            if u.get(k) in (None, ''):
                errors.append(f'{w}: {k} missing')
        for k in u:
            if k not in KEYS:
                errors.append(f'{w}: unknown field {k}')
        if u.get('id') in seen:
            errors.append(f'{w}: listed twice')
        seen.add(u.get('id'))
        st = u.get('status')
        if st not in STATUS:
            errors.append(f'{w}: status {st!r} not one of {STATUS}')
        if u.get('series') not in SERIES:
            errors.append(f'{w}: series {u.get("series")!r} not one of {SERIES}')
        if st in ('in', 'partial', 'holdout'):
            if u.get('label') not in LABELS:
                errors.append(f'{w}: a unit the fits use needs a build label {LABELS}')
            if u.get('model') not in models:
                errors.append(f'{w}: model {u.get("model")!r} has no Model file (hardware/models)')
            elif u.get('series') != models[u['model']].get('series'):
                errors.append(f'{w}: model {u["model"]} is not of the {u.get("series")} Series')
        elif u.get('label'):
            errors.append(f'{w}: a unit that is out has no build label')
        if _date(u.get('decided')) is None:
            errors.append(f'{w}: decided {u.get("decided")!r} is not a date')
        a, b = (_date(u[k]) if u.get(k) is not None else None for k in ('from', 'until'))
        for k in ('from', 'until'):
            if u.get(k) is not None and _date(u[k]) is None:
                errors.append(f'{w}: {k} {u[k]!r} is not a date')
        if a and b and a >= b:
            errors.append(f'{w}: window from {a} is not before until {b}')
        if st == 'partial' and not (u.get('from') or u.get('until')):
            errors.append(f'{w}: partial needs a data window (from / until)')
    return errors


def window(sid: int, path: str = PATH) -> tuple[str | None, str | None]:
    """(from, until) of a unit (None: open)."""
    u = by_id(path).get(int(sid)) or {}
    return u.get('from'), u.get('until')


def holdouts(path: str = PATH) -> set[int]:
    return {int(u['id']) for u in load(path) if u.get('status') == 'holdout'}


def for_label(label: str, path: str = PATH) -> tuple[dict, dict]:
    """({id: model} of the units the fits use (in, partial, holdout), {id: reason} of the label's Series' units that
    are out) for a build label (units.py)."""
    use = {int(u['id']): u['model'] for u in load(path)
           if u.get('label') == label and u.get('status') in ('in', 'partial', 'holdout')}
    out = {int(u['id']): u['reason'] for u in load(path)
           if u.get('status') == 'out' and u.get('series') == label}
    return use, out


def revisits(path: str = PATH) -> list[dict]:
    """The units with a revisit condition (a decision to look at again)."""
    return [u for u in load(path) if u.get('revisit')]


def markdown(path: str = PATH) -> str:
    rows = sorted(load(path), key=lambda u: (SERIES.index(u['series']) if u['series'] in SERIES else 9,
                                             STATUS.index(u['status']) if u['status'] in STATUS else 9, int(u['id'])))
    out = ['# Units of the model build',
           '',
           '<!-- generated from tools/modelbuild/config/units.yaml by `python -m tools.modelbuild.registry --docs`; '
           'do not edit -->',
           '',
           'Every public Panasonic system on [heatpumpmonitor.org](https://heatpumpmonitor.org) that was looked at for the '
           'joint fit of the cycle model (data CC BY 4.0), whether it is used and why. Status: **in** fitted and scored, '
           '**partial** fitted on a data window only, **holdout** scored but never fitted, **out** not used. The joint '
           'fit uses only units with a MID class-2 heat meter and a class-1 electricity meter.',
           '',
           '| Unit | Series | Model | Heat meter | Electricity meter | Status | Window | Reason | Decided |',
           '|---:|---|---|---|---|---|---|---|---|']
    for u in rows:
        win = ' '.join(x for x in (f"from {u['from']}" if u.get('from') else '',
                                   f"before {u['until']}" if u.get('until') else '') if x) or ''
        reason = u['reason'] + (f" ({u['notes']})" if u.get('notes') else '')
        out.append(f"| {u['id']} | {u['series']} | {u['model']} | {u['heat_meter']} | {u['elec_meter']} | "
                   f"{u['status']} | {win} | {reason.replace('|', '/')} | {u['decided']} |")
    rv = revisits(path)
    if rv:
        out += ['', '## To revisit', '']
        out += [f"- **{u['id']}** ({u['series']}, {u['status']}): {u['revisit']}" for u in rv]
    return '\n'.join(out) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--docs', action='store_true')
    a = ap.parse_args(argv)
    errs = validate()
    if errs:
        raise SystemExit('unit registry: ' + '; '.join(errs))
    if a.docs:
        with open(DOCS, 'w', encoding='utf-8') as f:
            f.write(markdown())
        print('wrote', DOCS)
    print(f'unit registry ok: {len(load())} units')


if __name__ == '__main__':
    main()
