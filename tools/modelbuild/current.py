"""Fit rounds and the current round (ADR-0011).

    tools/modelbuild/config/current_round.yaml   the round the owner accepted: round, variant, date, why
    tools/modelbuild/rounds/<ROUND>/round.yaml   one Fit round: its parameter sets (one per Series), each with
                                                 where it came from, and its fitted maxima
    tools/modelbuild/rounds/<ROUND>/params/      the round's parameter sets (<SERIES>.json, as simple/model.py
                                                 writes them)
    tools/modelbuild/studies/                    partial and experimental fits (the rounds and sets before
                                                 ADR-0011): never current, never the source of a map

A round fits every Fittable Model; nothing of it is copied into the Model or Series files. Accepting a round is one
line in current_round.yaml.

    python -m tools.modelbuild.current                 the current round, its sets and the Models each covers
    python -m tools.modelbuild.current --check         the problems (also run by the tests)
    python -m tools.modelbuild.current --fitted-max R  write round R's fitted maxima from its sets (round.yaml)
"""
from __future__ import annotations

import argparse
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


def _load(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        doc = _cfg().parse(f.read())
    if not isinstance(doc, dict):
        raise ValueError(f'{path}: not a mapping')
    return doc


def rel(path: str) -> str:
    return os.path.relpath(path, ROOT).replace(os.sep, '/')


def current() -> dict:
    """{round, variant, date, why} of config/current_round.yaml."""
    return _load(CURRENT)


def round_doc(name: str | None = None) -> dict:
    """rounds/<name>/round.yaml (default: the current round)."""
    name = name or current()['round']
    return _load(os.path.join(ROUNDS, name, 'round.yaml'))


def sets(name: str | None = None) -> dict[str, str]:
    """{Series: absolute path of its parameter set} of a round (default: the current one)."""
    name = name or current()['round']
    return {s['series']: os.path.join(ROUNDS, name, s['params']) for s in round_doc(name).get('sets') or []}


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
    outdoor temperature, the cold band not above a known colder step of the Model file)."""
    from . import fitted_max as FM
    out = {}
    for series, p in sorted(sets(name).items()):
        with open(p, encoding='utf-8') as f:
            par = json.load(f)['params']
        for code in FM.fitted_models(par):
            fn = os.path.join(FM.MODELS_DIR, f'{code}.yaml')
            cap = FM.known_cap(open(fn, encoding='utf-8').read()) if os.path.exists(fn) else None
            b = FM.bands(par, code, cap)
            if b:
                out[code] = {'c': b['c'], 'm': b['m'], 'w': b['w'], 'series': series}
    return out


def write_fitted_max(name: str) -> dict:
    """Write a round's fitted maxima into its round.yaml (fitted_max: one row per Model)."""
    path = os.path.join(ROUNDS, name, 'round.yaml')
    doc = _load(path)
    fm = fitted_maxima(name)
    doc['fitted_max'] = [{'model': c, 'series': v['series'], 'max_hz_c': v['c'], 'max_hz_m': v['m'],
                          'max_hz_w': v['w']} for c, v in sorted(fm.items())]
    text = open(path, encoding='utf-8').read()
    header = ''.join(line for line in text.splitlines(True) if line.startswith('#'))
    body = _cfg().dump(doc)
    if _cfg().parse(body) != doc:
        raise ValueError(f'{path}: does not round-trip through the YAML subset')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(header + body)
    return fm


def check() -> list[str]:
    """Problems: the current round or its variant missing; a set file missing; a set fitting a Model of another Series
    or a Model fitted twice; a stored fitted maximum that differs from its set."""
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
    for rnd in sorted(os.listdir(ROUNDS)):
        if not os.path.exists(os.path.join(ROUNDS, rnd, 'round.yaml')):
            continue
        seen = {}
        for series, p in sets(rnd).items():
            if not os.path.exists(p):
                bad.append(f'round {rnd}: {series}: no file {rel(p)}')
                continue
            for c in set_models(p):
                if (models.get(c) or {}).get('series') != series:
                    bad.append(f'round {rnd}: {series}: {c} is not a Model of Series {series}')
                if c in seen:
                    bad.append(f'round {rnd}: {c} fitted twice ({seen[c]}, {series})')
                seen[c] = series
        stored = {r['model']: r for r in round_doc(rnd).get('fitted_max') or []}
        want = fitted_maxima(rnd)
        for c in sorted(set(stored) | set(want)):
            s, w = stored.get(c), want.get(c)
            got = (s['max_hz_c'], s['max_hz_m'], s['max_hz_w']) if s else None
            exp = (w['c'], w['m'], w['w']) if w else None
            if got != exp:
                bad.append(f'round {rnd}: {c} fitted maximum {got}, its set gives {exp} (current --fitted-max {rnd})')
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
