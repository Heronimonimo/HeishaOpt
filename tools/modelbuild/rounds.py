"""Fit rounds (Q26, ADR-0001): what a model-build run on GitHub Actions does, in YAML.

    tools/modelbuild/config/base.yaml          the defaults every round starts from (rows, rounds of the outer loop,
                                               seed, data months and interval, test start, the standard flags, unit sets)
    tools/modelbuild/config/rounds/<name>.yaml one fit round: only what differs from base.yaml (its jobs, units, free
                                               parameters and bounds, flags); a historical round (historical: true)
                                               records a past run in full and ignores base.yaml
    tools/modelbuild/config/run.yaml           round: "<name>" — the round a push to the branch modelbuild (or
                                               modelbuild-*) runs

The files use the integration's strict YAML subset (custom_components/wp_optimizer/config.py: identifier keys,
double-quoted strings, inline flat lists, block lists of mappings), so they read the same with and without PyYAML.

A job's units: a list of unit ids (ints) and/or names: a build label of units.py ("J", "TC", "L", "L9": that label's
public units) or a unit set of base.yaml ("joint"). Free parameters: `bounds`, a list of {name, range: [lo, hi]}
(readable names or the old short ones; lo == hi pins), turned into joint_fit's --extra.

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
ROUNDS = os.path.join(DIR, 'rounds')
RENAMED = {'stage2': 'joint_fit', 'stage1': 'start_values', 'props': 'refrigerant_props', 'oem': 'oem_data'}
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
    """A job's module: old names still accepted; one-off studies live in tools/modelbuild/studies."""
    m = RENAMED.get(m, m)
    here = os.path.dirname(os.path.abspath(__file__))
    return 'studies.' + m if os.path.exists(os.path.join(here, 'studies', f'{m}.py')) else m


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
    d = {'series': 'J', 'rows': 600, 'outer': 3, 'seed': 0, 'interval': 300, 'python': 'pypy3.10',
         'module': 'joint_fit', 'days': 0, **{k: v for k, v in d.items() if v is not None}}
    base_flags = list(b.get('flags') or []) + [x for x in (r.get('add_flags') or [])]
    if d.get('test_from'):
        base_flags += ['--test-from', d['test_from']]
    if d.get('start'):
        base_flags += ['--start', d['start']]
    base_flags = _flags(base_flags, {'drop_flags': r.get('drop_flags')}).split()
    jobs = []
    for j in r['jobs']:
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


def ci_outputs(name: str | None = None) -> str:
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
