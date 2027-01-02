"""The Frequency log: every compressor-frequency reading behind a Series' frequency limits, and the Proposals made from
them; one file per Series (owner, 16 Dec 2026: "set up a structured way to log these per series"; ADR-0011).

hw/hardware/frequency_log/<SERIES>.yaml holds the Series' research rounds, its readings and its Proposals. A reading
is one fact from one source: an owner's HeishaMon / Service Cloud value, a manual's table, a forum post; the log keeps
all the evidence, also the weak and the contradicting, so a later round can weigh it again. Research rounds append
(FR0, FR1, ...), they do not rewrite earlier readings.

A unit HeishaOpt has no Model file for yet (owner, 20 Dec 2026: the Aquarea EcoFleX of #49 "as separate") gets its
own log under a name of its own, with a `unit:` line naming it: readings only, every one without a model, and no
Proposals, until a Series and Model file exist.

A Proposal (proposals: at most one per Model) is the limits proposed for a Model and not verified yet: model, date,
note, frequency_limits (rows on the Series grid) and frequency_max_steps, shaped and checked as the Model file's
(hardware_config.check_frequency_limits / check_max_steps), every value with its source. The owner
decides what becomes a Proposal or a Verified limit (the Model file, `verified: <date>`); tools/modelbuild/limits.py
decides which value a Unit uses.

  python -m tools.modelbuild.frequency_log summary [SERIES ...]        per Model and outdoor band: max / run / min
  python -m tools.modelbuild.frequency_log import FILE.json --round FR1 --date 2026-12-16 --note "..."

A reading: model (a Model code of the Series, or null for the Series / a size), size_kw, kind, hz, outdoor_c,
water_c, source (site, thread, post), who (a public forum handle or null), date, status, round, summary.
  kind    cap (a stated or clearly held maximum at that outdoor temperature) | step (a step table entry) |
          run (seen running at: the maximum is at least this) | min | dhw (hot water) | quiet (a quiet-mode cap) |
          powerful (a Powerful-mode cap) | defrost | start |
          cool_run, cool_min (run and min while cooling: kept apart, never evidence for a heating limit)
  outdoor_c  the unit's own outdoor reading where known (the steps follow it); null when faked or not stated
  status  verified (read in the source) | snippet (a search-result snippet only) | unverified (no findable source) |
          manual (a Panasonic document)
validate() checks the schema (tests/test_frequency_log.py)."""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DIR = os.path.join(ROOT, 'tools/modelbuild/hw/hardware/frequency_log')
MODELS_DIR = os.path.join(ROOT, 'tools/modelbuild/hw/hardware/models')
KINDS = ('cap', 'step', 'run', 'min', 'dhw', 'quiet', 'powerful', 'defrost', 'start', 'cool_run',
         'cool_min')
STATUSES = ('verified', 'snippet', 'unverified', 'manual')
KEYS = ('model', 'size_kw', 'kind', 'hz', 'outdoor_c', 'water_c', 'source', 'who', 'date', 'status', 'round', 'summary')
BANDS = ((None, -11.0, '<=-11'), (-11.0, -4.0, '-10..-4'), (-4.0, 4.0, '-3..+4'), (4.0, 9.0, '+5..+9'), (9.0, None, '>+9'))


def _load(path: str) -> dict:
    sys.path.insert(0, ROOT)
    from tools.modelbuild import core
    return core.load_module('config').load(path)


def series_models() -> dict:
    """{Series: [Model codes]} from the Model files."""
    out = {}
    for fn in sorted(os.listdir(MODELS_DIR)):
        if fn.endswith('.yaml'):
            for line in open(os.path.join(MODELS_DIR, fn), encoding='utf-8'):
                if line.startswith('series:'):
                    out.setdefault(line.split('"')[1], []).append(fn[:-5])
                    break
    return out


def load(series: str) -> dict:
    p = os.path.join(DIR, f'{series}.yaml')
    return _load(p) if os.path.exists(p) else {'series': series, 'rounds': [], 'readings': []}


def load_all() -> dict:
    return {fn[:-5]: _load(os.path.join(DIR, fn)) for fn in sorted(os.listdir(DIR)) if fn.endswith('.yaml')}


def validate() -> list[str]:
    errors, sm = [], series_models()
    for s, doc in load_all().items():
        w = f'frequency_log/{s}.yaml'
        if doc.get('series') != s:
            errors.append(f'{w}: series {doc.get("series")!r} differs from the file name')
        if s not in sm and not (doc.get('unit') and not doc.get('proposals')
                                and all(x.get('model') is None for x in doc.get('readings') or [])):
            errors.append(f'{w}: no Model file of Series {s} (a unit without one: a unit line, readings without a '
                          f'model, no Proposals)')
        ids = [r.get('id') for r in doc.get('rounds') or []]
        for r in doc.get('rounds') or []:
            if not r.get('id') or not r.get('date') or not r.get('note'):
                errors.append(f'{w}: a round needs id, date and note')
        for i, x in enumerate(doc.get('readings') or []):
            at = f'{w} readings[{i}]'
            if set(x) - set(KEYS):
                errors.append(f'{at}: unknown keys {sorted(set(x) - set(KEYS))}')
            if x.get('model') is not None and x['model'] not in sm.get(s, []):
                errors.append(f'{at}: model {x["model"]} is not a Model of Series {s}')
            if x.get('kind') not in KINDS:
                errors.append(f'{at}: kind {x.get("kind")!r} not in {KINDS}')
            if x.get('status') not in STATUSES:
                errors.append(f'{at}: status {x.get("status")!r} not in {STATUSES}')
            if not isinstance(x.get('hz'), (int, float)) or not 5 <= x['hz'] <= 200:
                errors.append(f'{at}: hz {x.get("hz")!r} not a frequency (5-200)')
            for k in ('outdoor_c', 'water_c', 'size_kw'):
                if x.get(k) is not None and not isinstance(x[k], (int, float)):
                    errors.append(f'{at}: {k} not a number')
            if not x.get('source'):
                errors.append(f'{at}: a source')
            if x.get('round') not in ids:
                errors.append(f'{at}: round {x.get("round")!r} not among the file\'s rounds')
        errors += check_proposals(s, doc.get('proposals'), sm.get(s, []))
    return errors


PROPOSAL_KEYS = ('model', 'date', 'note', 'frequency_limits', 'frequency_max_steps')


def check_proposals(series: str, proposals, codes: list) -> list[str]:
    """A Proposal: a Model of the Series, once; a date; rows and steps as the Model file's (one row per grid point,
    a source per value, the maximum never higher when colder for R410A / R32)."""
    sys.path.insert(0, ROOT)
    from tools.modelbuild import core
    HC = core.load_module('hardware_config')
    errors, seen, w = [], set(), f'frequency_log/{series}.yaml'
    if proposals is None:
        return errors
    if not isinstance(proposals, list):
        return [f'{w}: proposals: a list']
    s = HC.load_series().get(series) or {}
    for i, p in enumerate(proposals):
        at = f'{w} proposals[{i}]'
        if not isinstance(p, dict):
            errors.append(f'{at}: a mapping')
            continue
        if set(p) - set(PROPOSAL_KEYS):
            errors.append(f'{at}: unknown keys {sorted(set(p) - set(PROPOSAL_KEYS))}')
        if p.get('model') not in codes:
            errors.append(f'{at}: model {p.get("model")!r} is not a Model of Series {series}')
        if p.get('model') in seen:
            errors.append(f'{at}: a second Proposal for {p.get("model")} (one per Model: edit it)')
        seen.add(p.get('model'))
        if not p.get('date'):
            errors.append(f'{at}: a date')
        mono = HC.max_monotonic(HC.value(s.get('refrigerant')))
        HC.check_frequency_limits(p.get('frequency_limits'), s.get('frequency_grid_outdoor_c') or [], at, errors, mono,
                                  bool(p.get('frequency_max_steps')))
        HC.check_max_steps(p.get('frequency_max_steps'), p.get('frequency_limits'), at, errors, mono)
    return errors


def _q(v) -> str:
    if v is None:
        return 'null'
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (int, float)):
        return repr(float(v)) if isinstance(v, float) else str(v)
    return json.dumps(str(v), ensure_ascii=False)          # a YAML double-quoted scalar


HEADER = ('# The Frequency log of Series {s} (tools/modelbuild/frequency_log.py): every compressor-frequency reading\n'
          '# behind its frequency limits, also the weak and the contradicting, and the Proposals made from them (not\n'
          '# verified yet; a Verified limit lives in the Model file). Research rounds append.\n')


def dump(doc: dict) -> str:
    out = [HEADER.format(s=doc['series']), f'series: {_q(doc["series"])}']
    if doc.get('unit'):
        out.append(f'unit: {_q(doc["unit"])}')
    out.append('rounds:' if doc.get('rounds') else 'rounds: []')
    for r in doc.get('rounds') or []:
        out += [f'  - id: {_q(r["id"])}', f'    date: {_q(r["date"])}', f'    note: {_q(r["note"])}']
    if doc.get('proposals'):
        from tools.modelbuild import core
        out.append(core.load_module('config').dump({'proposals': doc['proposals']}).rstrip('\n'))
    out.append('readings:' if doc.get('readings') else 'readings: []')
    for x in doc.get('readings') or []:
        out.append(f'  - {KEYS[0]}: {_q(x.get(KEYS[0]))}')
        out += [f'    {k}: {_q(x.get(k))}' for k in KEYS[1:]]
    return '\n'.join(out) + '\n'


def _key(x: dict) -> tuple:
    return (x.get('model'), x.get('kind'), float(x.get('hz') or 0), x.get('outdoor_c'), (x.get('source') or '').lower())


def add(series: str, readings: list, round_id: str, date: str, note: str) -> int:
    """Append a round's readings to a Series' log (the same model, kind, Hz, outdoor and source only once)."""
    doc = load(series)
    doc['series'] = series
    if round_id not in [r.get('id') for r in doc.get('rounds') or []]:
        doc.setdefault('rounds', []).append({'id': round_id, 'date': date, 'note': note})
    seen = {_key(x) for x in doc.get('readings') or []}
    n = 0
    for x in readings:
        x = {k: x.get(k) for k in KEYS}
        x['round'] = round_id
        if _key(x) in seen:
            continue
        seen.add(_key(x))
        doc.setdefault('readings', []).append(x)
        n += 1
    os.makedirs(DIR, exist_ok=True)
    open(os.path.join(DIR, f'{series}.yaml'), 'w', encoding='utf-8', newline='\n').write(dump(doc))
    return n


def band(t) -> str:
    if t is None:
        return '?'
    for lo, hi, name in BANDS:
        if (lo is None or t > lo) and (hi is None or t <= hi):
            return name
    return '?'


def summary(series: str) -> str:
    """Per Model (and the Series-wide readings) and outdoor band: the highest cap/step, the highest run, the lowest
    min, with the count of verified or manual readings behind each."""
    doc = load(series)
    rows = {}
    for x in doc.get('readings') or []:
        k = (x.get('model') or f'({series}' + (f' {x["size_kw"]:g} kW)' if x.get('size_kw') else ')'), band(x.get('outdoor_c')))
        rows.setdefault(k, []).append(x)
    lines = [f'{series}: {len(doc.get("readings") or [])} readings, rounds ' + ', '.join(r['id'] for r in doc.get('rounds') or [])]
    for (m, b) in sorted(rows, key=lambda k: (k[0], [n for _l, _h, n in BANDS].index(k[1]) if k[1] != '?' else 9)):
        xs = rows[(m, b)]
        def pick(kinds, f):
            v = [x for x in xs if x['kind'] in kinds]
            if not v:
                return '-'
            best = f(x['hz'] for x in v)
            good = sum(1 for x in v if x['hz'] == best and x['status'] in ('verified', 'manual'))
            return f'{best:g} ({len(v)}, {good} sure)'
        lines.append(f'  {m:12s} {b:8s} max {pick(("cap", "step"), max):16s} run {pick(("run",), max):16s} '
                     f'min {pick(("min",), min):16s} dhw {pick(("dhw",), max):16s} quiet {pick(("quiet",), max):16s} '
                     f'powerful {pick(("powerful",), max)}')
    return '\n'.join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('summary')
    s.add_argument('series', nargs='*')
    i = sub.add_parser('import', help='a research round\'s JSON: {"readings": [{"series": ..., ...}]}')
    i.add_argument('file')
    i.add_argument('--round', required=True)
    i.add_argument('--date', required=True)
    i.add_argument('--note', required=True)
    a = ap.parse_args(argv)
    if a.cmd == 'summary':
        for sr in a.series or list(load_all()):
            print(summary(sr))
    else:
        rd = json.load(open(a.file, encoding='utf-8'))['readings']
        by = {}
        for x in rd:
            by.setdefault(x['series'], []).append(x)
        for sr, xs in sorted(by.items()):
            print(f'{sr}: {add(sr, xs, a.round, a.date, a.note)} of {len(xs)} added')
        err = validate()
        print('\n'.join(err) if err else 'log valid')


if __name__ == '__main__':
    main()
