"""Fit rounds and the current round (ADR-0011).

    tools/modelbuild/config/current_round.yaml   the round the owner accepted: round, variant, date, why
    tools/modelbuild/rounds/<ROUND>/round.yaml   one Fit round: its parameter sets (one per Series), each with
                                                 where it came from, and its fitted maxima; or its variants, each
                                                 with its sets (each with the recipe it was fitted with) and fitted
                                                 maxima
    tools/modelbuild/rounds/<ROUND>/params/      the round's parameter sets (<SERIES>.json, as cycle_model/model.py
                                                 writes them; params/<VARIANT>/<SERIES>.json in a round with variants)
    tools/modelbuild/studies/                    partial and experimental fits (the rounds and sets before
                                                 ADR-0011): never current, never the source of a map

A round fits every Fittable Model; nothing of it is copied into the Model or Series files. Accepting a round is one
line in current_round.yaml.

Variants (ADR-0011 decision 7): a round may hold variants, `variants: [{name, recipe, note, partial, sets: [{series,
params, recipe, flags, ...}], fitted_max}]`. A variant's sets name the recipe spec (config/recipes.yaml, recipes.py)
each was fitted with, and the flag line it resolved to. A full variant covers every Series of the round; a partial
one (partial: true; e.g. a study of one Series' options) covers some and can never be the kept one. A round or variant
is named by a spec: "R0" (a round without variants), "R1/A" (a variant); "R1" alone means the kept variant when R1 is
the current round, else its first full variant.

    python -m tools.modelbuild.current                 the current round, its sets and the Models each covers
    python -m tools.modelbuild.current --check         the problems (also run by the tests)
    python -m tools.modelbuild.current --fitted-max R  write round R's fitted maxima from its sets (round.yaml)
"""
from __future__ import annotations

import argparse
import copy
import json
import os

from . import core

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
ROUNDS = os.path.join(HERE, 'rounds')
STUDIES = os.path.join(HERE, 'studies')
CURRENT = os.path.join(HERE, 'config', 'current_round.yaml')


def _cfg():
    return core.load_module('config')


_CACHE: dict[str, tuple] = {}


def _load(path: str) -> dict:
    """A YAML file of the subset, parsed once per change of the file (a round with variants is read many times)."""
    st = os.stat(path)
    key = (st.st_mtime_ns, st.st_size)
    hit = _CACHE.get(path)
    if hit and hit[0] == key:
        return copy.deepcopy(hit[1])
    with open(path, encoding='utf-8') as f:
        doc = _cfg().parse(f.read())
    if not isinstance(doc, dict):
        raise ValueError(f'{path}: not a mapping')
    _CACHE[path] = (key, doc)
    return copy.deepcopy(doc)


def rel(path: str) -> str:
    return os.path.relpath(path, ROOT).replace(os.sep, '/')


def current() -> dict:
    """{round, variant, date, why} of config/current_round.yaml."""
    return _load(CURRENT)


def split(spec: str) -> tuple[str, str | None]:
    """'R1/A' -> ('R1', 'A'); 'R0' -> ('R0', None)."""
    name, _, var = str(spec).partition('/')
    return name, (var or None)


def current_spec() -> str:
    """The current round and its kept variant as a spec ('R0', 'R1/A')."""
    cur = current()
    return cur['round'] + (f"/{cur['variant']}" if cur.get('variant') else '')


def round_doc(name: str | None = None) -> dict:
    """rounds/<name>/round.yaml (default: the current round); a spec's variant part is ignored."""
    name = split(name)[0] if name else current()['round']
    return _load(os.path.join(ROUNDS, name, 'round.yaml'))


def variants(name: str) -> list[str]:
    """The variant names of a round, in its order ([] for a round without variants)."""
    return [str(v['name']) for v in round_doc(name).get('variants') or []]


def default_variant(name: str) -> str | None:
    """The variant a bare round name means: the kept one when it is the current round, else its first full one."""
    doc = round_doc(name)
    vs = doc.get('variants') or []
    if not vs:
        return None
    try:
        cur = current()
    except FileNotFoundError:
        cur = {}
    if cur.get('round') == split(name)[0] and cur.get('variant'):
        return str(cur['variant'])
    full = [v for v in vs if not v.get('partial')]
    return str((full or vs)[0]['name'])


def resolve_spec(spec: str | None = None) -> str:
    """A spec with its variant spelled out where the round has variants ('R1' -> 'R1/A'); default: the current."""
    if not spec:
        return current_spec()
    name, var = split(spec)
    if var is None:
        var = default_variant(name)
    return name + (f'/{var}' if var else '')


def variant_doc(spec: str | None = None) -> dict:
    """The mapping holding a spec's sets and fitted_max: the round document itself for a round without variants,
    else the variant's entry (resolve_spec). KeyError for an unknown variant."""
    spec = resolve_spec(spec)
    name, var = split(spec)
    doc = round_doc(name)
    if var is None:
        if doc.get('variants'):
            raise KeyError(f'round {name} has variants ({", ".join(variants(name))}): name one, {name}/<variant>')
        return doc
    for v in doc.get('variants') or []:
        if str(v.get('name')) == var:
            return v
    raise KeyError(f'round {name}: no variant {var!r} ({", ".join(variants(name)) or "it has none"})')


def sets(name: str | None = None) -> dict[str, str]:
    """{Series: absolute path of its parameter set} of a round or variant spec (default: the current one)."""
    spec = resolve_spec(name)
    rnd = split(spec)[0]
    return {s['series']: os.path.join(ROUNDS, rnd, s['params']) for s in variant_doc(spec).get('sets') or []}


def set_models(path: str) -> list[str]:
    with open(path, encoding='utf-8') as f:
        return list(json.load(f).get('models') or [])


def series_set(series: str, name: str | None = None) -> str | None:
    """The Series' parameter set in a round (default: the current one), relative to the repository; None without."""
    p = sets(name).get(series)
    return rel(p) if p and os.path.exists(p) else None


def model_set(code: str, name: str | None = None) -> str | None:
    """The parameter set of a round (default: the current one) that fitted this Model, relative to the repository."""
    for p in sets(name).values():
        if os.path.exists(p) and code in set_models(p):
            return rel(p)
    return None


def fitted_maxima(name: str | None = None) -> dict[str, dict]:
    """{Model: {c, m, w, series}} of a round's sets, computed as fitted_max.bands does (0.5 Hz, never rising with the
    outdoor temperature, the cold band not above a known colder step: Verified, else Proposed, limits.inputs)."""
    from . import fitted_max as FM
    out = {}
    for series, p in sorted(sets(name).items()):
        with open(p, encoding='utf-8') as f:
            par = json.load(f)['params']
        for code in FM.fitted_models(par):
            b = FM.bands(par, code, FM.model_cap(code))
            if b:
                out[code] = {'c': b['c'], 'm': b['m'], 'w': b['w'], 'series': series}
    return out


def write_fitted_max(name: str) -> dict:
    """Write a round's (or variant's: 'R1/A') fitted maxima into its round.yaml (fitted_max: one row per Model)."""
    spec = resolve_spec(name)
    rnd, var = split(spec)
    path = os.path.join(ROUNDS, rnd, 'round.yaml')
    doc = _load(path)
    fm = fitted_maxima(spec)
    rows = [{'model': c, 'series': v['series'], 'max_hz_c': v['c'], 'max_hz_m': v['m'],
             'max_hz_w': v['w']} for c, v in sorted(fm.items())]
    target = doc if var is None else next(v for v in doc['variants'] if str(v.get('name')) == var)
    if rows:
        target['fitted_max'] = rows
    else:
        target.pop('fitted_max', None)
    text = open(path, encoding='utf-8').read()
    header = ''.join(line for line in text.splitlines(True) if line.startswith('#'))
    body = _cfg().dump(doc)
    if _cfg().parse(body) != doc:
        raise ValueError(f'{path}: does not round-trip through the YAML subset')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(header + body)
    from . import limits as LIM
    LIM.clear_cache()
    return fm


def specs(name: str) -> list[str]:
    """Every spec of a round: the round itself, or one per variant."""
    vs = variants(name)
    return [f'{name}/{v}' for v in vs] if vs else [name]


def check() -> list[str]:
    """Problems: the current round or its variant missing (or partial); a set file missing; a set fitting a Model of
    another Series or a Model fitted twice; a variant's set without its recipe, a recipe that does not resolve, a
    full variant that leaves out a Series of the recipes' models list; a stored fitted maximum that differs from its
    set."""
    hc = core.load_module('hardware_config')
    models = hc.load_models()
    bad = []
    try:
        cur = current()
    except FileNotFoundError:
        return [f'{rel(CURRENT)} missing']
    name = cur.get('round')
    if not name or not os.path.exists(os.path.join(ROUNDS, str(name), 'round.yaml')):
        return [f'current round {name!r}: no rounds/{name}/round.yaml']
    for k in ('date', 'why'):
        if not cur.get(k):
            bad.append(f'current_round.yaml: no {k}')
    vs = variants(str(name))
    if vs and cur.get('variant') not in vs:
        bad.append(f'current round {name} has variants {vs}: current_round.yaml must name one, not '
                   f'{cur.get("variant")!r}')
    elif not vs and cur.get('variant'):
        bad.append(f'current round {name} has no variants, current_round.yaml names {cur.get("variant")!r}')
    elif vs and variant_doc(f"{name}/{cur['variant']}").get('partial'):
        bad.append(f'current variant {name}/{cur["variant"]} is partial: only a full variant can be kept')
    from . import recipes as RC
    rdoc = RC.load()
    for rnd in sorted(os.listdir(ROUNDS)):
        if not os.path.exists(os.path.join(ROUNDS, rnd, 'round.yaml')):
            continue
        names = variants(rnd)
        if len(set(names)) != len(names):
            bad.append(f'round {rnd}: variant names repeat: {names}')
        for spec in specs(rnd):
            bad += _check_spec(spec, models, rdoc, RC)
    return bad


def _check_spec(spec: str, models: dict, rdoc: dict, RC) -> list[str]:
    bad = []
    var = split(spec)[1]
    vd = variant_doc(spec)
    if var is not None:
        for s in vd.get('sets') or []:
            if not s.get('recipe'):
                bad.append(f'round {spec}: {s.get("series")}: no recipe')
                continue
            try:
                RC.resolve(s['recipe'], s.get('series'), rdoc)
            except (KeyError, ValueError) as e:
                bad.append(f'round {spec}: {s.get("series")}: recipe {s["recipe"]!r}: {e}')
        if not vd.get('partial'):
            missing = set(rdoc.get('models') or {}) - {s.get('series') for s in vd.get('sets') or []}
            if missing:
                bad.append(f'round {spec}: a full variant without {sorted(missing)} (or mark it partial: true)')
    seen = {}
    for series, p in sets(spec).items():
        if not os.path.exists(p):
            bad.append(f'round {spec}: {series}: no file {rel(p)}')
            continue
        for c in set_models(p):
            if (models.get(c) or {}).get('series') != series:
                bad.append(f'round {spec}: {series}: {c} is not a Model of Series {series}')
            if c in seen:
                bad.append(f'round {spec}: {c} fitted twice ({seen[c]}, {series})')
            seen[c] = series
    stored = {r['model']: r for r in vd.get('fitted_max') or []}
    want = fitted_maxima(spec)
    for c in sorted(set(stored) | set(want)):
        s, w = stored.get(c), want.get(c)
        got = (s['max_hz_c'], s['max_hz_m'], s['max_hz_w']) if s else None
        exp = (w['c'], w['m'], w['w']) if w else None
        if got != exp:
            bad.append(f'round {spec}: {c} fitted maximum {got}, its set gives {exp} (current --fitted-max {spec})')
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--fitted-max', metavar='ROUND')
    a = ap.parse_args()
    if a.fitted_max:
        fm = write_fitted_max(a.fitted_max)
        print(f'round {a.fitted_max}: {len(fm)} fitted maxima written')
        return
    if a.check:
        bad = check()
        print('\n'.join(bad) or 'current round ok')
        raise SystemExit(1 if bad else 0)
    cur = current()
    print(f"current round {cur['round']}{(' variant ' + cur['variant']) if cur.get('variant') else ''} "
          f"({cur.get('date')}): {cur.get('why')}")
    for series, p in sorted(sets().items()):
        print(f'  {series:7s} {rel(p)}  {", ".join(set_models(p))}')


if __name__ == '__main__':
    main()
