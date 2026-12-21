"""Recipes (ADR-0011 decision 6): how a Series is fitted, by name, in tools/modelbuild/config/recipes.yaml.

A recipe names the sources, the free and fixed parameters, the bounds, which maxima are fitted, the model and point
options, the weights and the search; a Series override inside a recipe must name the hardware feature that justifies
it. A recipe spec may compose recipes with "+": "r0_l+tilt_ua" is r0_l with tilt_ua's keys on top (a variant of a
Fit round names the spec it used per Series). This module turns a spec and a Series into the flag line of
`python -m tools.modelbuild.cycle_model.model <SERIES> --name <set> <flags>`.

    python -m tools.modelbuild.recipes --check                 the problems (also run by tests/test_recipes.py)
    python -m tools.modelbuild.recipes --list                  the recipes and their notes
    python -m tools.modelbuild.recipes <spec> <SERIES>         the fit's flag line
"""
from __future__ import annotations

import argparse
import os

from . import core

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, 'config', 'recipes.yaml')

KEYS = ('base', 'note', 'sources', 'free', 'free_add', 'free_drop', 'free_with_fit_max', 'fix', 'bounds', 'fit_max', 'options', 'weights',
        'search', 'overrides')
MERGED = ('fix', 'bounds', 'options', 'weights', 'search')       # merged key by key over the base
# option -> (flag, kind): 'value' passes the value, 'bool' the flag when true, 'neg' the flag when false
OPTIONS = {'b': ('--b', 'value'), 'split': ('--split', 'value'), 'fan_slope': ('--fan-slope', 'value'),
           'sc_mode': ('--sc-mode', 'value'), 'etav_form': ('--etav-form', 'value'),
           'defrost_form': ('--defrost-form', 'value'), 'defrost_heat': ('--defrost-heat', 'bool'),
           'coil_phys': ('--coil-phys', 'bool'), 'model_fan': ('--model-fan', 'bool'), 'dedupe': ('--dedupe', 'bool'),
           'km_fix': ('--km-fix', 'bool'), 'fan_tie': ('--fan-tie', 'value'), 'fan_tie_models': ('--fan-tie-models', 'value'),
           'pin_min_above': ('--pin-min-above', 'value'), 'pin_plaus': ('--pin-plaus', 'value'),
           'pin_max': ('--pin-max', 'value'), 'max_steps': ('--max-steps', 'value'),
           'skip_low_maxhz': ('--skip-low-maxhz', 'bool'), 'max_ceiling': ('--no-max-ceiling', 'neg'),
           'max_penalty': ('--no-max-penalty', 'neg'), 'model_airflow': ('--model-airflow', 'bool')}
WEIGHTS = {'w_datasheet': '--w-datasheet', 'w_part': '--w-part', 'climate': '--weight-climate'}
SEARCH = {'starts': '--starts', 'iter': '--iter'}
BOUNDS = {'cv': '--cv-range', 'pf': '--pf-range', 'e1_rel': '--e1-rel'}
SOURCES = ('all', 'keymark')
REMOVED = {'hzs': 'the fitted flow scale was removed (owner, 15 Dec 2026)', 'r0k': 'removed 13 Dec 2026'}


def load(path: str = PATH) -> dict:
    with open(path, encoding='utf-8') as f:
        doc = core.load_module('config').parse(f.read())
    if not isinstance(doc, dict):
        raise ValueError(f'{path}: not a mapping')
    return doc


def _merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        if k in ('base', 'note', 'overrides'):
            continue
        if k in MERGED:
            out[k] = {**(out.get(k) or {}), **(v or {})}
        elif k in ('free_add', 'free_drop') and 'free' not in out:     # kept until a part with a free list
            out[k] = list(out.get(k) or []) + list(v or [])
        elif k == 'free_add':
            out['free'] = list(out['free']) + [x for x in v or [] if x not in out['free']]
        elif k == 'free_drop':
            out['free'] = [x for x in out['free'] if x not in (v or [])]
        elif k == 'free':
            free = list(v or [])
            free += [x for x in out.pop('free_add', None) or [] if x not in free]
            drop = out.pop('free_drop', None) or []
            out['free'] = [x for x in free if x not in drop]
        else:
            out[k] = v
    return out


def _one(name: str, doc: dict, seen=()) -> dict:
    recs = doc.get('recipes') or {}
    if name not in recs:
        raise KeyError(f'unknown recipe {name!r}')
    if name in seen:
        raise ValueError(f'recipe {name!r}: a base cycle')
    r = recs[name]
    base = _one(r['base'], doc, seen + (name,)) if r.get('base') else {}
    out = _merge(base, r)
    out['overrides'] = list(base.get('overrides') or []) + list(r.get('overrides') or [])
    return out


def resolve(spec: str, series: str | None = None, doc: dict | None = None) -> dict:
    """The recipe spec ("a" or "a+b+...") resolved: bases followed, the parts merged left to right, and the Series'
    overrides applied (each Series override of every part, in order). Keys: those of KEYS but base/note/overrides,
    plus 'applied' (the overrides used: [{recipe part, hardware}])."""
    doc = doc or load()
    parts = [p.strip() for p in spec.split('+') if p.strip()]
    out: dict = {}
    overs = []
    for p in parts:
        r = _one(p, doc)
        out = _merge(out, r)
        overs += [(p, o) for o in r.get('overrides') or []]
    applied = []
    for p, o in overs:
        if series is not None and o.get('series') == series:
            out = _merge(out, {k: v for k, v in o.items() if k not in ('series', 'hardware')})
            applied.append({'recipe': p, 'hardware': o.get('hardware')})
    out['applied'] = applied
    out['spec'] = spec
    return out


def series_models(series: str, doc: dict | None = None) -> list[str]:
    doc = doc or load()
    ms = (doc.get('models') or {}).get(series)
    if not ms:
        raise KeyError(f'recipes.yaml models: no Series {series!r}')
    return list(ms)


def all_series(doc: dict | None = None) -> list[str]:
    return sorted((doc or load()).get('models') or {})


def verified_max(code: str) -> bool:
    """Whether the Model file's maximum is verified at every point of the Series grid (every frequency_max_steps step has
    a max_hz; without steps, every frequency_limits row). A maximum verified in part (the K 5 kW, 18 Dec 2026) keeps its fitted maximum: limits.resolve uses the
    verified value where there is one, the fitted one elsewhere."""
    mf = (core.load_module('hardware_config').load_models().get(code)) or {}
    rows = mf.get('frequency_max_steps') or mf.get('frequency_limits') or []
    return bool(rows) and all(r.get('max_hz') is not None for r in rows)


def fit_max_models(r: dict, models: list[str], verified=verified_max) -> list[str]:
    fm = r.get('fit_max') or 'none'
    if fm == 'none':
        return []
    if fm == 'unverified':
        return [c for c in models if not verified(c)]
    if isinstance(fm, list):
        return [c for c in fm if c in models]
    raise ValueError(f'fit_max: "none", "unverified" or a list of codes, not {fm!r}')


def _num(v) -> str:
    if isinstance(v, bool):
        return '1' if v else '0'
    if isinstance(v, float) and v.is_integer():
        return str(int(v)) if abs(v) >= 1000 else repr(v)
    return str(v)


def flags(spec: str, series: str, doc: dict | None = None, verified=verified_max) -> str:
    """The flag line of cycle_model.model for this recipe spec and Series (without the Series and --name)."""
    doc = doc or load()
    r = resolve(spec, series, doc)
    models = series_models(series, doc)
    out = ['--models', ','.join(models)]
    if r.get('sources') not in SOURCES:
        raise ValueError(f'{spec}: sources {r.get("sources")!r} (one of {SOURCES})')
    out += ['--sources', r['sources']]
    free = list(r.get('free') or []) + [x for x in r.get('free_add') or [] if x not in (r.get('free') or [])]
    bad =[n for n in free if n in REMOVED]
    if bad:
        raise ValueError(f'{spec}: {bad[0]}: {REMOVED[bad[0]]}')
    fm = fit_max_models(r, models, verified)
    if fm:
        free += [x for x in r.get('free_with_fit_max') or [] if x not in free]
    if free:
        out += ['--free', ','.join(free)]
    fix = r.get('fix') or {}
    if fix:
        out += ['--fix', ','.join(f'{k}={_num(v)}' for k, v in fix.items())]
    for k, (lo, hi) in (r.get('bounds') or {}).items():
        if k not in BOUNDS:
            raise ValueError(f'{spec}: bounds: unknown {k!r} (one of {", ".join(BOUNDS)})')
        out += [BOUNDS[k], f'{_num(lo)},{_num(hi)}']
    if fm:
        out += ['--fit-max-models', ','.join(fm)]
    for k, v in (r.get('options') or {}).items():
        if k not in OPTIONS:
            raise ValueError(f'{spec}: options: unknown {k!r}')
        fl, kind = OPTIONS[k]
        if kind == 'value':
            if k == 'fan_tie' and not v:
                continue
            out += [fl, _num(v)]
        elif kind == 'bool' and v:
            out.append(fl)
        elif kind == 'neg' and v is False:
            out.append(fl)
    for k, v in (r.get('weights') or {}).items():
        if k not in WEIGHTS:
            raise ValueError(f'{spec}: weights: unknown {k!r}')
        if v not in (None, ''):
            out += [WEIGHTS[k], _num(v)]
    for k, v in (r.get('search') or {}).items():
        if k not in SEARCH:
            raise ValueError(f'{spec}: search: unknown {k!r}')
        out += [SEARCH[k], _num(v)]
    return ' '.join(out)


def check(doc: dict | None = None, hardware: bool = True) -> list[str]:
    """Problems: unknown keys, an override without its hardware feature, a removed parameter, a recipe that does not
    resolve; with hardware, every Series' Models in the Model files and of that Series."""
    doc = doc or load()
    bad = []
    recs = doc.get('recipes') or {}
    for name, r in recs.items():
        if not isinstance(r, dict):
            bad.append(f'{name}: not a mapping')
            continue
        unk = set(r) - set(KEYS)
        if unk:
            bad.append(f'{name}: unknown keys {sorted(unk)}')
        for o in r.get('overrides') or []:
            if not o.get('series'):
                bad.append(f'{name}: an override without its series')
            if not str(o.get('hardware') or '').strip():
                bad.append(f'{name}: override for {o.get("series")}: no hardware feature named (ADR-0011 decision 6)')
            unk = set(o) - set(KEYS) - {'series', 'hardware'}
            if unk:
                bad.append(f'{name}: override for {o.get("series")}: unknown keys {sorted(unk)}')
        for k in ('free', 'free_add'):
            for n in r.get(k) or []:
                if n in REMOVED:
                    bad.append(f'{name}: {k} {n}: {REMOVED[n]}')
        try:
            _one(name, doc)
        except (KeyError, ValueError) as e:
            bad.append(f'{name}: {e}')
    if hardware:
        models = core.load_module('hardware_config').load_models()
        seen = {}
        for s, ms in (doc.get('models') or {}).items():
            for c in ms or []:
                if c not in models:
                    bad.append(f'models {s}: {c} has no Model file')
                elif models[c].get('series') != s:
                    bad.append(f'models {s}: {c} is a Model of Series {models[c].get("series")}')
                if c in seen:
                    bad.append(f'models: {c} listed twice ({seen[c]}, {s})')
                seen[c] = s
    return bad


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('spec', nargs='?')
    ap.add_argument('series', nargs='?')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()
    if a.check:
        b = check()
        print('\n'.join(b) or 'recipes ok')
        raise SystemExit(1 if b else 0)
    if a.list or not a.spec:
        for n, r in (load().get('recipes') or {}).items():
            print(f"{n:14s} {(r.get('note') or '')[:110]}")
        return
    if not a.series:
        raise SystemExit('give a Series')
    print(flags(a.spec, a.series))


if __name__ == '__main__':
    main()
