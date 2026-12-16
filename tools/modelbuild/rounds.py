"""Build rounds (Q26, ADR-0001): what a model-build run on GitHub Actions does, in YAML.

    tools/modelbuild/config/base.yaml          the defaults every round starts from (module, Python, rows, seed,
                                               data months and interval, unit sets)
    tools/modelbuild/studies/rounds/<name>.yaml one round: only what differs from base.yaml (its jobs, units, flags); a historical round (historical: true)
                                               records a past run in full and ignores base.yaml
    tools/modelbuild/config/run.yaml           round: "<name>" — the round a push to dev changing this file runs

The files use the integration's strict YAML subset (custom_components/wp_optimizer/config.py: identifier keys,
double-quoted strings, inline flat lists, block lists of mappings), so they read the same with and without PyYAML.

A maps round may state a `maps:` block instead of jobs: one build_maps job per Model (named <round>-<code>):

    maps:
      version: "2026.12.12-1"                                   the map version (CalVer YYYY.M.D-n)
      params: "tools/modelbuild/studies/params/sva19_kmA.json"   the validated parameter set (with the options it was
                                                                fitted with: no opts of its own)
      models: "supported"                                       "supported" (the integration's maps/manifest.json),
                                                                "ready" (every Model check_model.py calls ready to
                                                                build in the round's Series) or a list of codes

A job's units: a list of unit ids (ints) and/or names: a build label of units.py ("J", "TC", "L", "L9": that label's
public units) or a unit set of base.yaml. A job's `extra` / `bounds` are passed on as --extra.

    python -m tools.modelbuild.rounds [round]           the resolved jobs (JSON) of a round (default: run.yaml's)
    python -m tools.modelbuild.rounds --ci [round]      the GitHub Actions outputs (series=, data=, matrix=)
    python -m tools.modelbuild.rounds --list            the rounds
    python -m tools.modelbuild.rounds --from-json F --name X [--commit C]   a historical round file from an old
                                                        ci_run.json (back-fill)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import core

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config')
ROUNDS = os.path.join(os.path.dirname(DIR), 'studies', 'rounds')   # CI rounds are studies (ADR-0011); a Fit round is rounds/<R>/
RENAMED = {'props': 'refrigerant_props', 'oem': 'oem_data',     # older module names (historical rounds)
           'studies.build_maps': 'build_maps', 'studies.validate_oem': 'validate_oem', 'studies.simple_v9d': 'cycle_model.model',
           'simple_v9d': 'cycle_model.model', 'studies.eplus_defrost': 'cycle_model.defrost_eplus',
           'simple.model': 'cycle_model.model', 'simple.defrost_eplus': 'cycle_model.defrost_eplus'}   # 16 Dec 2026
JOB_KEYS = ('name', 'units', 'interval', 'python', 'rows', 'outer', 'seed', 'days', 'module', 'flags', 'add_flags',
            'drop_flags', 'bounds', 'extra', 'note')


def _cfg():
    return core.load_module('config')


def read(path: str) -> dict:
    C = _cfg()
    with open(path, encoding='utf-8') as f:
        doc = C.parse(f.read())        # always the subset parser: a file PyYAML reads differently is an error here
    if not isinstance(doc, dict):
        raise C.ConfigError(f'{path}: not a mapping')
    return doc


def write(path: str, doc: dict, header: str = '') -> None:
    text = _cfg().dump(doc)
    if read_text(text) != doc:
        raise ValueError(f'{path}: does not round-trip through the YAML subset')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(header + text)


def read_text(text: str):
    return _cfg().parse(text)


def module(m: str) -> str:
    """A job's module (python -m tools.modelbuild.<module>); older names still accepted."""
    return RENAMED.get(m, m)


def _units(spec, sets: dict) -> str:
    if isinstance(spec, str) and ',' in spec:                     # historical: "607,159,548"
        return ','.join(x.strip() for x in spec.split(','))
    if not isinstance(spec, list):
        spec = [spec]
    from .units import UNITS
    out: list[int] = []
    for s in spec:
        if isinstance(s, int):
            ids = [s]
        elif isinstance(s, str) and s.isdigit():
            ids = [int(s)]
        elif s in sets:
            ids = [int(x) for x in _units(sets[s], sets).split(',')]
        elif s in UNITS:
            ids = list(UNITS[s]['oem'])
        else:
            raise ValueError(f'unknown units {s!r} (a unit id, a label of units.py or a unit set of base.yaml)')
        out += [i for i in ids if i not in out]
    return ','.join(map(str, out))


def _flags(base: list, job: dict) -> str:
    if job.get('flags') is not None:                               # a full flag list replaces the base's
        f = job['flags'].split() if isinstance(job['flags'], str) else list(job['flags'])
    else:
        f = list(base)
    drop = job.get('drop_flags') or []
    out, skip = [], False
    for i, x in enumerate(f):                                      # drop a flag and its value(s)
        if skip and not x.startswith('--'):
            continue
        skip = x in drop
        if not skip:
            out.append(x)
    for x in job.get('add_flags') or []:
        out += x.split() if isinstance(x, str) else [str(x)]
    return ' '.join(out)


def _extra(job: dict) -> str:
    parts = [job['extra']] if job.get('extra') else []
    for b in job.get('bounds') or []:
        lo, hi = b['range']
        parts.append(f"{b['name']}={lo}:{hi}")
    return ','.join(parts)


def resolve(name: str | None = None) -> dict:
    """The round as the workflow runs it: series, data needs, and the job matrix."""
    if name is None:
        name = read(os.path.join(DIR, 'run.yaml'))['round']
    r = read(os.path.join(ROUNDS, f'{name}.yaml'))
    hist = bool(r.get('historical'))
    b = {} if hist else read(os.path.join(DIR, 'base.yaml'))
    sets = b.get('unit_sets') or {}
    d = {k: r.get(k, b.get(k)) for k in ('series', 'rows', 'outer', 'seed', 'interval', 'python', 'module', 'days',
                                          'test_from', 'start', 'refresh')}
    d = {'series': 'J', 'rows': 0, 'outer': 1, 'seed': 0, 'interval': 60, 'python': '3.12',
         'module': 'build_maps', 'days': 0, **{k: v for k, v in d.items() if v is not None}}
    base_flags = list(b.get('flags') or []) + [x for x in (r.get('add_flags') or [])]
    if d.get('test_from'):
        base_flags += ['--test-from', d['test_from']]
    if d.get('start'):
        base_flags += ['--start', d['start']]
    base_flags = _flags(base_flags, {'drop_flags': r.get('drop_flags')}).split()
    jobs = []
    for j in (r.get('jobs') or maps_jobs(name, r, d['series'])):
        bad = set(j) - set(JOB_KEYS)
        if bad:
            raise ValueError(f'{name}: job {j.get("name")}: unknown keys {sorted(bad)}')
        jj = {'name': j['name'], 'units': _units(j.get('units', r.get('units')), sets),
              'interval': str(j.get('interval', d['interval'])), 'python': j.get('python', d['python']),
              'rows': str(j.get('rows', d['rows'])), 'outer': str(j.get('outer', d['outer'])),
              'seed': str(j.get('seed', d['seed'])), 'days': str(j.get('days', d['days'])),
              'module': module(j.get('module', d['module'])), 'flags': _flags(base_flags, j),
              'extra': _extra({'extra': j.get('extra', r.get('extra')),
                               'bounds': list(r.get('bounds') or []) + list(j.get('bounds') or [])})}
        jobs.append(jj)
    data_from = {str(x['interval']): x['from'] for x in (r.get('data_from', b.get('data_from')) or [])}
    need: dict[str, set] = {}
    for j in jobs:
        need.setdefault(j['interval'], set()).update(j['units'].split(','))
    data = [{'interval': i, 'units': ','.join(sorted(u, key=int)), 'from': data_from.get(i),
             'refresh': bool(d.get('refresh'))} for i, u in sorted(need.items())]
    return {'round': name, 'historical': hist, 'note': r.get('note', ''), 'series': d['series'], 'data': data,
            'jobs': jobs}


MAPS_UNITS = [159]          # a maps job reads no monitoring data; the data job still needs a unit to restore


def maps_codes(spec, series: str) -> list[str]:
    """The Models of a maps block: a list of codes, "supported" or "ready" (see the module docstring)."""
    if isinstance(spec, list):
        return [str(c) for c in spec]
    if spec == 'supported':
        from .map_manifest import OUT
        with open(OUT, encoding='utf-8') as f:
            return [e['code'] for e in json.load(f).get('maps') or []]
    if spec == 'ready':
        from . import check_model
        return [c for c in check_model.series_codes(series) if check_model.ready(c)]
    raise ValueError(f'maps.models: a list of codes, "supported" or "ready", not {spec!r}')


def maps_jobs(name: str, r: dict, series: str) -> list[dict]:
    """One build_maps job per Model of the round's maps block."""
    mb = r.get('maps')
    if not mb:
        raise ValueError(f'{name}: no jobs and no maps block')
    for k in ('version', 'params'):
        if not mb.get(k):
            raise ValueError(f'{name}: maps.{k} missing')
    return [{'name': f'{name}-{c}', 'module': 'build_maps', 'units': mb.get('units') or MAPS_UNITS,
             'flags': f"--params {mb['params']} --models {c} --map-version {mb['version']}"}
            for c in maps_codes(mb.get('models', 'supported'), series)]


def from_json(c: dict, name: str, commit: str | None = None, when: str | None = None) -> dict:
    """A historical round file from an old tools/modelbuild/ci_run.json: everything spelled out, base.yaml unused."""
    jobs = []
    for j in c['jobs']:
        jj = {'name': j['name'], 'units': [int(u) for u in str(j['units']).split(',') if u.strip()]}
        for k in ('interval', 'python', 'rows', 'outer', 'seed', 'days'):
            if k in j:
                jj[k] = int(j[k]) if k != 'python' else j[k]
        if j.get('module'):
            jj['module'] = j['module']
        jj['flags'] = j.get('flags', '')
        if j.get('extra'):
            jj['extra'] = j['extra']
        jobs.append(jj)
    src = ' '.join(x for x in (f'tools/modelbuild/ci_run.json at {commit}' if commit else '', when or '') if x)
    doc = {'round': name, 'historical': True,
           'note': (c.get('note') or '') + (f' [from {src}; legacy short parameter names]' if src else ''),
           'series': c.get('series', 'J'), 'rows': int(c.get('rows', 600)), 'outer': int(c.get('outer', 3))}
    if c.get('refresh'):
        doc['refresh'] = True
    if c.get('data_from'):
        doc['data_from'] = [{'interval': int(k), 'from': v} for k, v in c['data_from'].items()]
    doc['jobs'] = jobs
    return doc


def props_gate(name: str | None = None) -> None:
    """A round whose jobs compute refrigerant states must say props: "coolprop": the rounds before 13 Dec 2026 ran on
    the polynomial property fits, which were removed; re-running one would silently give other results."""
    if name is None:
        name = read(os.path.join(DIR, 'run.yaml'))['round']
    r = read(os.path.join(ROUNDS, f'{name}.yaml'))
    mods = {module(j.get('module', r.get('module', 'build_maps'))) for j in (r.get('jobs') or [{}])}
    if r.get('props') != 'coolprop' and mods - {'refrigerant_props', 'oem_data'}:
        raise SystemExit(f'round {name} predates the CoolProp refrigerant states (13 Dec 2026): it ran on the polynomial '
                         f'property fits, which were removed. Write a new round (props: "coolprop") to run it again.')


def ci_outputs(name: str | None = None) -> str:
    props_gate(name)
    r = resolve(name)
    print(f"round {r['round']}{' (historical)' if r['historical'] else ''}: {len(r['jobs'])} jobs; {r['note'][:200]}",
          file=sys.stderr)
    return '\n'.join(['series=' + r['series'], 'data=' + json.dumps(r['data']),
                      'matrix=' + json.dumps({'include': r['jobs']})]) + '\n'


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('round', nargs='?')
    ap.add_argument('--ci', action='store_true', help='GitHub Actions outputs')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--from-json', help='an old ci_run.json → a historical round file')
    ap.add_argument('--name')
    ap.add_argument('--commit')
    ap.add_argument('--when')
    a = ap.parse_args()
    if a.list:
        for n in sorted(os.listdir(ROUNDS)):
            if n.endswith('.yaml'):
                r = read(os.path.join(ROUNDS, n))
                print(f"{n[:-5]:12s} {'hist ' if r.get('historical') else '     '}{(r.get('note') or '')[:100]}")
        return
    if a.from_json:
        with open(a.from_json) as f:
            doc = from_json(json.load(f), a.name, a.commit, a.when)
        path = os.path.join(ROUNDS, f'{a.name}.yaml')
        write(path, doc, f'# Historical fit round {a.name}: converted from the old ci_run.json; ran as recorded.\n')
        print(path)
        return
    if a.ci:
        sys.stdout.write(ci_outputs(a.round))
        return
    print(json.dumps(resolve(a.round), indent=1))


if __name__ == '__main__':
    main()
