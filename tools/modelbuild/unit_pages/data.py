"""The unit pages' data (ADR-0011 decision 16, amended 16 Dec 2026): plain functions, read-only on the repository.

    sources()                      every Fit round (rounds/*/round.yaml; the current one marked from
                                   config/current_round.yaml), then every study set (studies/params/*.json)
    score_set(path)                one parameter set scored on its own Models and options, the way
                                   `cycle_model.model --score-only` scores it (cycle_model/model.py residuals, climate_scores
                                   and the build's MAPE/bias aggregation fan_curve._grp): per Model the KEYMARK and
                                   Panasonic table-electricity error and the EN 14825 weather-weighted error
    scores(keys, series=None)      rows per source and Model, with the change against the current round
    parameters(series, keys)       rows per source and fitted parameter of a Series: value, bounds, at / near a bound
    frequency_limits(code, round)  per grid point the minimum, maximum and minimum stable frequency a Unit uses, each
                                   with its origin (verified / proposal / fitted: limits.resolve)
    frequency_view(code, round)    those limits with the steps, the Model's state, its Proposal and log readings
    points(code, key)              each public heating point of a Model against a source's model (set_points)
    model_grid(code, key)          a Model's map of a source on an outdoor x flow grid: heat, electricity and COP at the
                                   maximum and the minimum frequency (solved from the set, or read from a development
                                   map in .cache/maps/<folder>/)
    grid_diff(a, b), diff_summary(key_a, key_b)   B - A of two grids; per Model across the Models both cover

A source key is 'round:<NAME>', 'study:<stem>' or (map views) 'devmap:<folder>'. Scores, points and grids are
cached on disk under the git-ignored tools/modelbuild/.cache/unit-pages/data/, keyed by the set's (or map's) SHA-256 and a
version: a change to the set gives a new key (a grid also by its frequency limits). A change to the model code or to the Model files does not: delete the
cache folder then. Nothing else is written.
"""
from __future__ import annotations

import glob
import hashlib
import json
import math
import os
import sys
import threading
import time
from contextlib import contextmanager

HERE = os.path.dirname(os.path.abspath(__file__))
MB = os.path.dirname(HERE)                                   # tools/modelbuild
ROOT = os.path.dirname(os.path.dirname(MB))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.modelbuild import current as CUR                  # noqa: E402

CACHE = os.environ.get('HEISHAOPT_UNIT_PAGES_CACHE') or os.path.join(MB, '.cache', 'unit-pages', 'data')
STUDY_PARAMS = os.path.join(CUR.STUDIES, 'params')
SCORE_VERSION = 1            # bump when the scoring below changes: old cache files are then ignored
NEAR = 0.02                  # a parameter within 2 % of its bound range from a bound is "near"; within 0.1 % "at"
AT = 0.001
_LOCK = threading.Lock()     # cycle_model.model keeps its options and the Series in module state: one scoring at a time


# ---------------------------------------------------------------------------------------------------- sources

@contextmanager
def _models_once(SM):
    """cycle_model.model reads every Model file (with its KEYMARK and Panasonic data) again on each _models() call, a few
    per point: within one scoring the files do not change, so they are read once (minutes become seconds). Hold
    _LOCK."""
    orig = SM._models
    models = orig()
    SM._models = lambda: models
    try:
        yield
    finally:
        SM._models = orig


def _series_of_set(doc: dict) -> str | None:
    if doc.get('series'):
        return str(doc['series'])
    try:
        from tools.modelbuild.cycle_model import cycle
        return cycle.series_of(doc.get('models') or [])
    except BaseException:                    # series_of raises SystemExit for an unknown Model
        return None


def current_round() -> str | None:
    try:
        return CUR.current().get('round')
    except FileNotFoundError:
        return None


def list_rounds() -> list[dict]:
    """[{key, name, kind 'round', current, date, label, sets: {Series: path}}] of rounds/*/round.yaml, by name. A round
    with variants gives one entry per variant ('round:R1/A', label 'R1/A'), after an entry for the round's name
    ('round:R1': the kept variant when it is the current round, else its first full variant; label 'R1 (A)')."""
    cur = current_round()
    try:
        cur_spec = CUR.current_spec()
    except (FileNotFoundError, KeyError):
        cur_spec = None
    out = []
    for fn in sorted(glob.glob(os.path.join(CUR.ROUNDS, '*', 'round.yaml'))):
        name = os.path.basename(os.path.dirname(fn))
        doc = CUR.round_doc(name)
        date = str(doc.get('date') or '')
        vs = CUR.variants(name)
        if not vs:
            out.append({'key': f'round:{name}', 'name': name, 'kind': 'round', 'current': name == cur,
                        'date': date, 'label': name + (' (current)' if name == cur else ''), 'sets': CUR.sets(name)})
            continue
        dv = CUR.default_variant(name)
        out.append({'key': f'round:{name}', 'name': name, 'kind': 'round', 'current': name == cur, 'date': date,
                    'variant': dv, 'label': f'{name} ({dv}{", current" if name == cur else ""})',
                    'sets': CUR.sets(f'{name}/{dv}')})
        for v in vs:
            spec = f'{name}/{v}'
            part = CUR.variant_doc(spec).get('partial')
            out.append({'key': f'round:{spec}', 'name': spec, 'kind': 'round', 'current': spec == cur_spec,
                        'date': date, 'variant': v, 'partial': bool(part),
                        'label': spec + (' (current)' if spec == cur_spec else '') + (' (partial)' if part else ''),
                        'sets': CUR.sets(spec)})
    return out


def list_studies() -> list[dict]:
    """[{key, name, kind 'study', current False, label, sets: {Series: path}}] of studies/params/*.json, by name."""
    out = []
    for fn in sorted(glob.glob(os.path.join(STUDY_PARAMS, '*.json'))):
        with open(fn, encoding='utf-8') as f:
            doc = json.load(f)
        stem = os.path.basename(fn)[:-5]
        s = _series_of_set(doc)
        out.append({'key': f'study:{stem}', 'name': stem, 'kind': 'study', 'current': False, 'date': '',
                    'label': f'{stem} ({s or "?"})', 'sets': {s or '?': fn}})
    return out


def sources() -> list[dict]:
    """The rounds, then the study sets."""
    return list_rounds() + list_studies()


def _by_key(keys) -> list[dict]:
    allsrc = {s['key']: s for s in sources()}
    missing = [k for k in keys if k not in allsrc]
    if missing:
        raise KeyError(f'unknown sources: {", ".join(missing)}')
    return [allsrc[k] for k in keys]


def all_series() -> list[str]:
    """The Series of the rounds' sets and the study sets."""
    return sorted({s for src in sources() for s in src['sets'] if s != '?'})


# ---------------------------------------------------------------------------------------------------- scoring

def file_hash(path: str) -> str:
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def _score_opt(sdoc: dict) -> dict:
    """cycle_model.model's options as `--score-only` sets them: main()'s argparse defaults, then the options a set predates
    off, then the set's own opt (cycle_model/model.py main, the `sdoc is not None` branch)."""
    opt = {'pmax': False, 'skip_low': False, 'pin_above': -99.0, 'pin_plaus': 0.0, 'cool': False, 'w_cool': 1.0,
           'dedupe': False, 'pan_nofrost': False, 'pin_max': 'none', 'with25': False, 'max_steps': 'grid',
           'min_floor': True, 'max_ceiling': True, 'max_penalty': True, 'fit_max_models': [], 'pin_max_models': [],
           'w_voleff': 0.0, 'pan_flow': 'dt5', 'cert': False, 'cert_nofrost': False, 'km_fix': False,
           'coil_phys': False, 'props': 'coolprop'}
    opt.update({'min_floor': False, 'max_ceiling': False, 'max_penalty': False, 'fit_max_models': [],
                'pin_max_models': [], 'coil_phys': False})
    opt.update(sdoc.get('opt') or {})
    return opt


def _score_uncached(path: str) -> dict:
    """The set scored as `cycle_model.model --score-only` does: its Models' table points (load_points), the residuals at the
    set's parameters, the plain MAPE/bias per Model and source group with the build's aggregation (fan_curve._grp) and
    the EN 14825 weighting (climate_scores). Groups as climate_scores makes them: KEYMARK = kmod/kmin/kmax points,
    Panasonic = pan points and Panasonic cells pinned at the maximum (was pan)."""
    from tools.modelbuild.cycle_model import model as SM
    from tools.modelbuild.cycle_model import fan_curve as v9c
    with open(path, encoding='utf-8') as f:
        sdoc = json.load(f)
    models = list(sdoc['models'])
    xref = sdoc.get('xref', 5.0)
    t0 = time.time()
    with _LOCK, _models_once(SM):
        saved = dict(SM.OPT)
        try:
            SM.apply_series(SM.series_of(models))
            SM.OPT.clear()
            SM.OPT.update(_score_opt(sdoc))
            par = SM.load_params(path)
            pts = SM.load_points(models)
            res = SM.residuals(par, pts, xref)
            cs = SM.climate_scores(res)
        finally:
            SM.OPT.clear()
            SM.OPT.update(saved)
    errs: dict[str, dict[str, list]] = {m: {'keymark': [], 'pan': [], 'all': []} for m in models}
    unsolved = {m: 0 for m in models}
    for x, p, _f, _qq in res:
        if x['src'] == 'cool':
            continue
        if p is None:
            unsolved[x['model']] += 1
            continue
        g = 'pan' if x['src'] == 'pan' or x.get('was') == 'pan' else 'keymark'
        e = 100 * (p / x['p'] - 1)                   # as summarize / climate_scores: model vs table, %
        errs[x['model']][g].append(e)
        errs[x['model']]['all'].append(e)
    per = {}
    for m in models:
        per[m] = {k: v9c._grp(v) or None for k, v in errs[m].items()}
        per[m]['unsolved'] = unsolved[m]
        per[m]['weighted_hours'] = (cs['hours'].get(m) or None)
        per[m]['weighted_energy'] = (cs['energy'].get(m) or None)
    return {'version': SCORE_VERSION, 'path': CUR.rel(path), 'hash': file_hash(path), 'series': SM.series_of(models),
            'models': models, 'climate': cs['climate'], 'per_model': per, 'seconds': round(time.time() - t0, 2),
            'props_note': None if (sdoc.get('opt') or {}).get('props') == 'coolprop' else
            'fitted with the polynomial property fits (before 13 Dec 2026), scored with CoolProp states'}


def score_set(path: str, cache_dir: str | None = None, use_cache: bool = True) -> dict:
    """One parameter set's scores (see _score_uncached), from the disk cache when its hash is there. A set that does not
    score (an old option, a Model without a file) gives {'error': ...} and is not cached."""
    cache_dir = cache_dir or CACHE
    h = file_hash(path)
    cfn = os.path.join(cache_dir, f'score-{h[:32]}.json')
    if use_cache and os.path.exists(cfn):
        try:
            with open(cfn, encoding='utf-8') as f:
                doc = json.load(f)
            if doc.get('version') == SCORE_VERSION and doc.get('hash') == h:
                doc['cached'] = True
                return doc
        except (OSError, ValueError):
            pass
    try:
        doc = _score_uncached(path)
    except BaseException as e:                       # SystemExit from an old set's option, ValueError from a point
        if isinstance(e, KeyboardInterrupt):
            raise
        return {'error': f'{type(e).__name__}: {e}', 'path': CUR.rel(path), 'hash': h}
    if use_cache:
        os.makedirs(cache_dir, exist_ok=True)
        tmp = cfn + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(doc, f, indent=1)
        os.replace(tmp, cfn)
    doc['cached'] = False
    return doc


def _m(g):
    return g.get('mape') if g else None


def scores(keys, series=None, models=None, score=score_set) -> tuple[list[dict], list[str]]:
    """(rows, problems). One row per source and Model of the chosen sources (keys), optionally only the Series in
    `series` and the Models in `models`: KEYMARK, Panasonic, all and weather-weighted MAPE (%) with n, and each
    MAPE's change against the current round (points; None where the current round does not cover the Model).
    `score` is score_set or a cached wrapper of it."""
    series = set(series) if series else None
    models = set(models) if models else None
    cur = current_round()
    srcs = _by_key(keys)
    cur_src = next((s for s in list_rounds() if s['name'] == cur), None)
    if cur_src and cur_src['key'] not in keys:
        srcs = srcs + [cur_src]

    def want(s, m=None):
        return (series is None or s in series) and (m is None or models is None or m in models)

    got, problems = {}, []
    for src in srcs:
        for s, p in sorted(src['sets'].items()):
            if not want(s) or not os.path.exists(p):
                continue
            if models is not None:
                with open(p, encoding='utf-8') as f:
                    if not set(json.load(f).get('models') or []) & models:
                        continue
            doc = score(p)
            if doc.get('error'):
                problems.append(f"{src['label']} {s}: {doc['error']}")
                continue
            for m, v in doc['per_model'].items():
                if want(doc['series'], m):
                    got[(src['key'], m)] = (src, doc, v)
    base = {m: v for (k, m), (_s, _d, v) in got.items() if cur_src and k == cur_src['key']}
    rows = []
    for (k, m), (src, doc, v) in got.items():
        if k not in keys:
            continue
        b = base.get(m)
        row = {'source': src['label'], 'kind': src['kind'], 'current': src['current'], 'series': doc['series'],
               'model': m,
               'keymark_mape': _m(v['keymark']), 'keymark_n': (v['keymark'] or {}).get('n', 0),
               'keymark_bias': (v['keymark'] or {}).get('bias'),
               'pan_mape': _m(v['pan']), 'pan_n': (v['pan'] or {}).get('n', 0), 'pan_bias': (v['pan'] or {}).get('bias'),
               'all_mape': _m(v['all']),
               'weighted_mape': _m(v['weighted_hours']), 'weighted_energy_mape': _m(v['weighted_energy']),
               'unsolved': v['unsolved'], 'set': doc['path']}
        for c, g in (('keymark', 'keymark'), ('pan', 'pan'), ('weighted', 'weighted_hours')):
            a, bb = row[f'{c}_mape'], _m(b[g]) if b else None
            row[f'd_{c}'] = round(a - bb, 2) if a is not None and bb is not None else None
        rows.append(row)
    order = {k: i for i, k in enumerate(keys)}
    rows.sort(key=lambda r: (r['series'], r['model'], order.get(next(
        (s['key'] for s in srcs if s['label'] == r['source']), ''), 0)))
    return rows, problems


# ---------------------------------------------------------------------------------------------------- parameters

def _probe_bounds(sdoc: dict, par: dict) -> dict[str, tuple]:
    """{name: (lo, hi)} of the set's fitted parameters, read from cycle_model.model.make_unpack, the one place the fit
    clamps them (min/max per parameter, some from the set itself: cv_range, pf_range, e1_rel): each parameter is
    set far above, far below and to 0 with the others at the set's values; None on a side the fit leaves open."""
    from tools.modelbuild.cycle_model import model as SM
    free = set(sdoc.get('free_final') or sdoc.get('free') or [])
    out = {}
    with _LOCK:
        saved = dict(SM.OPT)
        try:
            SM.OPT.clear()
            SM.OPT.update(_score_opt(sdoc))
            try:
                SM.apply_series(SM.series_of(sdoc['models']))
            except BaseException:
                pass
            names, unpack = SM.make_unpack(free, dict(par))
            th = [par.get(n, SM.START.get(n, 0.0)) for n in names]
            for i, n in enumerate(names):
                vals = []
                for probe in (1e6, -1e6, 0.0):
                    t = list(th)
                    t[i] = probe
                    try:
                        vals.append(unpack(t)[n])
                    except Exception:
                        vals.append(None)
                ok = [v for v in vals if isinstance(v, (int, float)) and math.isfinite(v)]
                if not ok:
                    continue
                hi, lo = max(ok), min(ok)
                out[n] = (None if abs(lo) >= 1e5 else lo, None if abs(hi) >= 1e5 else hi)
        finally:
            SM.OPT.clear()
            SM.OPT.update(saved)
    return out


def bound_flag(v, lo, hi) -> str:
    """'at lower' / 'at upper' (within AT of the range), 'near lower' / 'near upper' (within NEAR), else ''."""
    if not isinstance(v, (int, float)) or (lo is None and hi is None):
        return ''
    span = (hi - lo) if lo is not None and hi is not None and hi > lo else max(abs(v), abs(lo or 0), abs(hi or 0), 1e-9)
    best = ''
    for side, b in (('lower', lo), ('upper', hi)):
        if b is None:
            continue
        d = abs(v - b) / span
        if d <= AT:
            return f'at {side}'
        if d <= NEAR and not best:
            best = f'near {side}'
    return best


def fitted_names(sdoc: dict) -> list[str]:
    """The parameters a set fitted: cycle_model.model's base parameters (BASE: cv, e0, e1, g, d) less those the set fixed
    (_fixed), then its free_final (else free)."""
    from tools.modelbuild.cycle_model import model as SM
    fixed = set((sdoc.get('params') or {}).get('_fixed') or ())
    base = [n for n in SM.BASE if n not in fixed]
    return base + [n for n in sdoc.get('free_final') or sdoc.get('free') or [] if n not in base]


def set_parameters(path: str) -> list[dict]:
    """[{param, value, lo, hi, flag}] of one set's fitted parameters (fitted_names), by name."""
    with open(path, encoding='utf-8') as f:
        sdoc = json.load(f)
    par = sdoc.get('params') or {}
    if isinstance(par.get('cv_range'), list):
        par['cv_range'] = tuple(par['cv_range'])
    try:
        bounds = _probe_bounds(sdoc, par)
    except BaseException as e:
        if isinstance(e, KeyboardInterrupt):
            raise
        bounds = {}
    rows = []
    for n in sorted(fitted_names(sdoc)):
        v = par.get(n)
        lo, hi = bounds.get(n, (None, None))
        rows.append({'param': n, 'value': v, 'lo': lo, 'hi': hi, 'flag': bound_flag(v, lo, hi)})
    return rows


def parameters(series: str, keys) -> list[dict]:
    """One row per chosen source that has a set for the Series and per fitted parameter: source, set, param, value,
    lo, hi, flag ('at lower', 'near upper', ...), pos (the value's place in [lo, hi], 0..1; None without both)."""
    rows = []
    for src in _by_key(keys):
        p = src['sets'].get(series)
        if not p or not os.path.exists(p):
            continue
        for r in set_parameters(p):
            lo, hi, v = r['lo'], r['hi'], r['value']
            pos = (v - lo) / (hi - lo) if (isinstance(v, (int, float)) and lo is not None and hi is not None
                                           and hi > lo) else None
            rows.append({'source': src['label'], 'kind': src['kind'], 'set': CUR.rel(p), **r,
                         'pos': None if pos is None else round(pos, 4)})
    return rows


# ---------------------------------------------------------------------------------------------------- frequency limits

def frequency_limits(code: str, round_name: str | None = None) -> list[dict]:
    """The limits a Unit of this Model uses per grid point (limits.resolve, the one source the build and the manifest
    use too): outdoor_c, min_hz, max_hz, min_stable_hz and each value's origin as text ('verified 2026-12-16',
    'proposal 2026-12-15 (frequency_log/L.yaml)', 'fitted (R0)'); round_name: whose Fitted maxima (default current)."""
    from tools.modelbuild import limits as LIM
    res = LIM.resolve(code, round_name)
    return [{'outdoor_c': r['outdoor_c'], **{k: r[k] for k in LIM.VALUES},
             **{f'{k}_origin': LIM.describe(r['origin'][k]) for k in LIM.VALUES}} for r in res['rows']]


MANIFEST = os.path.join(ROOT, 'custom_components', 'wp_optimizer', 'maps', 'manifest.json')


def all_models() -> list[str]:
    """Every Model with a Model file (hw/hardware/models), Fittable or not."""
    return sorted(n[:-5] for n in os.listdir(os.path.join(MB, 'hw', 'hardware', 'models')) if n.endswith('.yaml'))


def _kind(o) -> str | None:
    return (o or {}).get('origin')


def frequency_view(code: str, round_name: str | None = None, manifest: str | None = None) -> dict:
    """Everything the Frequency limits view shows of one Model (limits.resolve with a round's Fitted maxima):
        rows       per grid point min_hz, max_hz, min_stable_hz, each with '<k>_origin' (text, limits.describe) and
                   '<k>_kind' (verified / proposal / fitted / None)
        steps      frequency_max_steps [{up_to_c, max_hz, origin, kind}] or []
        state      unsupported / supported / steerable (limits.state: a map in the integration's maps manifest, the
                   minimum and maximum verified); manifest_state: the state the shipped manifest records
        proposal   {date, note} of the Model's Proposal in its Series' Frequency log, or None
        readings   the Frequency log's readings of this Model (kind, Hz, outdoor, water, status, round, source, who,
                   date, summary) and rounds {id: note} of the log (imported Frequency reports are research rounds)"""
    from tools.modelbuild import frequency_log as FL
    from tools.modelbuild import limits as LIM
    res = LIM.resolve(code, round_name)
    with open(manifest or MANIFEST, encoding='utf-8') as f:
        entry = next((e for e in json.load(f).get('maps') or [] if e.get('code') == code), None)
    rows = [{'outdoor_c': r['outdoor_c'], **{k: r[k] for k in LIM.VALUES},
             **{f'{k}_origin': LIM.describe(r['origin'][k]) for k in LIM.VALUES},
             **{f'{k}_kind': _kind(r['origin'][k]) for k in LIM.VALUES}} for r in res['rows']]
    steps = [{'up_to_c': s.get('up_to_c'), 'max_hz': s.get('max_hz'), 'origin': LIM.describe(s.get('origin')),
              'kind': _kind(s.get('origin'))} for s in res['max_steps'] or []]
    log = FL.load(res['series']) if res['series'] else {}
    pr = LIM.proposal(code) or None
    return {'code': code, 'series': res['series'], 'round': res['round'], 'rows': rows, 'steps': steps,
            'steerable': res['steerable'], 'state': LIM.state(res, entry is not None),
            'manifest_state': (entry or {}).get('state'),
            'proposal': {'date': pr.get('date'), 'note': pr.get('note')} if pr else None,
            'readings': [{k: x.get(k) for k in FL.KEYS} for x in log.get('readings') or [] if x.get('model') == code],
            'rounds': {r.get('id'): r.get('note') for r in log.get('rounds') or []}}


# ---------------------------------------------------------------------------------------------------- shared helpers

def _cache_json(cache_dir: str, name: str, version: int, build, use_cache: bool = True) -> dict:
    """A JSON document from the disk cache (cache_dir/name, when its version matches), else build() written there.
    A document with an 'error' is returned, not cached."""
    cfn = os.path.join(cache_dir, name)
    if use_cache and os.path.exists(cfn):
        try:
            with open(cfn, encoding='utf-8') as f:
                doc = json.load(f)
            if doc.get('version') == version:
                doc['cached'] = True
                return doc
        except (OSError, ValueError):
            pass
    doc = build()
    if use_cache and not doc.get('error'):
        os.makedirs(cache_dir, exist_ok=True)
        tmp = cfn + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(doc, f, indent=1)
        os.replace(tmp, cfn)
    doc['cached'] = False
    return doc


def _set_doc(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def set_for(key: str, code: str) -> str | None:
    """The parameter set of a round or study set (source key) that fits this Model; None without one."""
    for p in (_by_key([key])[0]['sets'] or {}).values():
        if os.path.exists(p) and code in (_set_doc(p).get('models') or []):
            return p
    return None


def source_models(key: str) -> list[str]:
    """The Models a source covers: a round's or study set's fitted Models, a development-map folder's maps."""
    if key.startswith('devmap:'):
        return sorted((dev_maps().get(key[7:]) or {}).keys())
    out = []
    for p in _by_key([key])[0]['sets'].values():
        if os.path.exists(p):
            out += _set_doc(p).get('models') or []
    return sorted(set(out))


# ---------------------------------------------------------------------------------------------------- points vs model

POINTS_VERSION = 1


def _table_index(code: str) -> tuple[dict, list[dict]]:
    """({source id: source}, heating points) of a Model's public data (hardware_config: hw/data/panasonic and the
    KEYMARK CSVs of hw/data/keymark)."""
    from tools.modelbuild import core
    m = core.load_module('hardware_config').load_model(code) or {}
    tp = m.get('table_points') or {}
    return {s['id']: s for s in tp.get('sources') or []}, [p for p in tp.get('points') or []
                                                            if p.get('mode', 'heating') == 'heating']


def _pct(a, b):
    return round(100.0 * (a / b - 1.0), 3) if a is not None and b else None


def _point_rows_uncached(path: str) -> dict:
    """Every public heating point of the set's Models against the set's model, as `cycle_model.model --score-only` sees it
    (load_points with the set's options, residuals): the electricity the model needs at the point's heat (at a fixed
    frequency for KEYMARK min-load points and points pinned at or beyond the maximum or below the minimum: then also
    the heat it makes there). A public point the score leaves out (above 15 °C, a keymark_exclusions entry) is listed
    without a prediction."""
    from tools.modelbuild.cycle_model import model as SM
    sdoc = _set_doc(path)
    models = list(sdoc['models'])
    with _LOCK, _models_once(SM):
        saved = dict(SM.OPT)
        try:
            SM.apply_series(SM.series_of(models))
            SM.OPT.clear()
            SM.OPT.update(_score_opt(sdoc))
            par = SM.load_params(path)
            res = SM.residuals(par, SM.load_points(models), sdoc.get('xref', 5.0))
            models_doc = SM._models()
        finally:
            SM.OPT.clear()
            SM.OPT.update(saved)
    rows = []
    for m in models:
        srcs, table = _table_index(m)
        left = list(table)

        def match(x):
            for i, p in enumerate(left):
                if (abs(float(p['outdoor_c']) - x['ta']) < 1e-6 and abs(float(p['water_c']) - x['tw']) < 1e-6
                        and abs(float(p['heat_kw']) - x['q']) < 1e-4):
                    return left.pop(i)
            return {}

        for x, p, f, qq in res:
            if x['model'] != m or x['src'] == 'cool':
                continue
            tp = match(x)
            s = srcs.get(tp.get('src')) or {}
            kind = s.get('kind') or ('panasonic' if x['src'] == 'pan' or x.get('was') == 'pan' else 'keymark')
            extra = x.get('p_printed', x['p']) - x['p']           # the Auxiliary loads the score took off (KEYMARK)
            q_meas, p_print = x['q'], x.get('p_printed', x['p'])
            q_pred = qq if qq is not None else (q_meas if p is not None else None)
            cop_meas = q_meas / p_print if p_print else None
            cop_pred = q_pred / (p + extra) if p is not None and q_pred is not None and p + extra > 0 else None
            fixed = qq is not None
            rows.append({
                'model': m, 'source': 'KEYMARK' if kind == 'keymark' else 'Panasonic', 'src': tp.get('src'),
                'subtype': s.get('subtype'), 'climate': x.get('climate') or tp.get('climate'),
                'application': x.get('application') or tp.get('application'), 'bin': tp.get('bin'),
                'min_load': bool(tp.get('min_load')), 'fit_kind': x['src'] + (f" (was {x['was']})" if x.get('was') else ''),
                'scored': True, 'outdoor_c': x['ta'], 'flow_c': x['tw'],
                'heat_kw': round(q_meas, 4), 'heat_pred_kw': None if q_pred is None else round(q_pred, 4),
                'elec_kw': round(x['p'], 4), 'elec_pred_kw': None if p is None else round(p, 4),
                'cop': None if cop_meas is None else round(cop_meas, 3),
                'cop_pred': None if cop_pred is None else round(cop_pred, 3),
                'err_elec_pct': _pct(p, x['p']), 'err_cop_pct': _pct(cop_pred, cop_meas),
                'err_heat_pct': _pct(q_pred, q_meas) if fixed else None,
                'hz': None if f is None else round(f, 2),
                'regime': ('min-load (at the minimum)' if x['src'] == 'kmin' else
                           'at the maximum' if x['src'] == 'kmax' else
                           'capped at the maximum' if x.get('ceil') else
                           'floored at the minimum' if x.get('floor') else 'at the point\'s heat'),
                'note': '' if p is not None else 'did not solve'})
        excl = (models_doc.get(m) or {}).get('keymark_exclusions') or []
        excluded = lambda tp: any(tp.get('climate') == r.get('climate') and tp.get('application') == r.get('application')
                                  for r in excl)
        for tp in left:                                           # public points the score does not use
            s = srcs.get(tp.get('src')) or {}
            t = float(tp['outdoor_c'])
            rows.append({
                'model': m, 'source': 'KEYMARK' if s.get('kind') == 'keymark' else 'Panasonic', 'src': tp.get('src'),
                'subtype': s.get('subtype'), 'climate': tp.get('climate'), 'application': tp.get('application'),
                'bin': tp.get('bin'), 'min_load': bool(tp.get('min_load')), 'fit_kind': '', 'scored': False,
                'outdoor_c': t, 'flow_c': float(tp['water_c']), 'heat_kw': float(tp['heat_kw']), 'heat_pred_kw': None,
                'elec_kw': float(tp['elec_kw']), 'elec_pred_kw': None,
                'cop': round(float(tp['heat_kw']) / float(tp['elec_kw']), 3) if tp.get('elec_kw') else None,
                'cop_pred': None, 'err_elec_pct': None, 'err_cop_pct': None, 'err_heat_pct': None, 'hz': None,
                'regime': '', 'note': 'not scored: ' + ('above 15 °C' if t > 15 else
                                                        'keymark_exclusions (subtypes.yaml)' if excluded(tp)
                                                        else 'left out by the fit\'s options')})
    return {'version': POINTS_VERSION, 'path': CUR.rel(path), 'hash': file_hash(path),
            'series': SM.series_of(models), 'models': models, 'points': rows}


def set_points(path: str, cache_dir: str | None = None, use_cache: bool = True) -> dict:
    """The set's points against its model (see _point_rows_uncached), cached on disk by the set's hash."""
    h = file_hash(path)

    def build():
        try:
            return _point_rows_uncached(path)
        except BaseException as e:
            if isinstance(e, KeyboardInterrupt):
                raise
            return {'error': f'{type(e).__name__}: {e}', 'path': CUR.rel(path), 'hash': h}
    return _cache_json(cache_dir or CACHE, f'points-{h[:32]}.json', POINTS_VERSION, build, use_cache)


def mark_worst(rows: list[dict], n: int = 10, by: str = 'err_elec_pct') -> list[dict]:
    """The rows with 'worst' set: the rank (1 = largest |error|) of the n points with the largest |by|, else None."""
    ranked = sorted((i for i, r in enumerate(rows) if r.get(by) is not None), key=lambda i: -abs(rows[i][by]))
    rank = {i: k + 1 for k, i in enumerate(ranked[:n])}
    return [{**r, 'worst': rank.get(i)} for i, r in enumerate(rows)]


def points(code: str, key: str, cache_dir: str | None = None, pts=set_points) -> tuple[list[dict], str | None]:
    """(rows, problem) of one Model's public points against the source's model (round or study set). `pts` is
    set_points or a cached wrapper of it."""
    p = set_for(key, code)
    if not p:
        return [], f'{key} has no parameter set with {code}'
    doc = pts(p) if cache_dir is None else pts(p, cache_dir=cache_dir)
    if doc.get('error'):
        return [], doc['error']
    return [r for r in doc['points'] if r['model'] == code], None


# ---------------------------------------------------------------------------------------------------- maps: slices, difference

GRID_VERSION = 2
GRID_AIR = [float(t) for t in range(-20, 21, 2)]       # outdoor °C
GRID_FLOW = [float(t) for t in range(25, 61, 5)]       # flow (outlet) °C
DT_K = 5.0                                             # the water's ΔT (EN 14511, the tables'), at least the minimum flow
MAPS_DIR = os.environ.get('HEISHAOPT_DEV_MAPS') or os.path.join(MB, '.cache', 'maps')


def dev_maps(directory: str | None = None) -> dict[str, dict[str, str]]:
    """{folder: {Model: path}} of the development maps (ADR-0011 decision 15: tools/modelbuild/.cache/maps/<ROUND>/,
    git-ignored, never shipped): <code>-<version>.map.gz, the newest file per Model."""
    directory = directory or MAPS_DIR
    out: dict[str, dict[str, str]] = {}
    for fn in sorted(glob.glob(os.path.join(directory, '*', '*.map.gz')), key=os.path.getmtime):
        out.setdefault(os.path.basename(os.path.dirname(fn)), {})[os.path.basename(fn).split('-')[0]] = fn
    return out


def map_sources(directory: str | None = None) -> list[dict]:
    """The sources a map view can show: the rounds and study sets (solved from their parameter sets) and the
    development-map folders ({key 'devmap:<folder>', kind 'devmap', label, maps})."""
    dm = [{'key': f'devmap:{k}', 'name': k, 'kind': 'devmap', 'current': False, 'date': '',
           'label': f'{k} (development maps)', 'sets': {}, 'maps': v} for k, v in sorted(dev_maps(directory).items())]
    return sources() + dm


def _hz_at(rows: list[dict], steps, ta: float) -> tuple[float | None, float | None]:
    """(min_hz, max_hz) at an outdoor temperature: the row of the warmest grid point at or below it (the coldest row
    below the grid), the maximum capped by the first frequency_max_steps step that covers it."""
    rows = sorted((r for r in rows if r.get('outdoor_c') is not None), key=lambda r: r['outdoor_c'])
    if not rows:
        return None, None
    best = rows[0]
    for r in rows:
        if r['outdoor_c'] <= ta:
            best = r
    mn, mx = best.get('min_hz'), best.get('max_hz')
    if mx is None:                                         # an unknown maximum there: the nearest colder known one
        known = [r['max_hz'] for r in rows if r.get('max_hz') is not None and r['outdoor_c'] <= ta]
        mx = known[-1] if known else next((r['max_hz'] for r in rows if r.get('max_hz') is not None), None)
    for s in steps or []:
        t = s.get('up_to_c')
        if t is None or ta <= t:
            if s.get('max_hz') is not None and mx is not None:
                mx = min(mx, s['max_hz'])
            break
    return mn, mx


def source_limits(code: str, key: str) -> dict:
    """{rows, max_steps, basis} of the frequency limits a map of this source uses: a development map's header; for a
    round limits.resolve with that round's Fitted maxima, for a study set with the current round's (where
    tools/modelbuild/limits.py exists; else the Model file's frequency_limits)."""
    if key.startswith('devmap:'):
        head = _map(dev_maps()[key[7:]][code])[0]
        return {'rows': head.get('frequency_limits') or [], 'max_steps': head.get('frequency_max_steps'),
                'basis': 'the map header'}
    try:
        from tools.modelbuild import limits as LIM
    except ImportError:
        LIM = None
    if LIM is not None:
        rnd = key[6:] if key.startswith('round:') else None
        res = LIM.resolve(code, rnd)
        return {'rows': res['rows'], 'max_steps': res['max_steps'],
                'basis': f"limits.resolve (round {res['round']})"}
    from tools.modelbuild import core
    mf = core.load_module('hardware_config').load_model_files().get(code) or {}
    return {'rows': [dict(r) for r in mf.get('frequency_limits') or [] if isinstance(r, dict)],
            'max_steps': mf.get('frequency_max_steps'), 'basis': 'the Model file'}


_MAPS: dict = {}


def _map(path: str):
    """(header, values) of a map file, kept in memory by path and modification time."""
    from tools.modelbuild import core
    k = (path, os.path.getmtime(path))
    if k not in _MAPS:
        _MAPS.clear()
        with open(path, 'rb') as f:
            _MAPS[k] = core.load_module('models.map_file').parse(f.read())
    return _MAPS[k]


def _in_range(rng: dict, ta: float, tw: float) -> bool:
    """Inside the Series' heating operating range: outdoor min..max, flow up to the outlet maximum at that outdoor
    temperature (a list of {outdoor_c, max}: linear between, flat beyond)."""
    oc, wo = rng.get('outdoor_c') or {}, rng.get('outlet_c') or {}
    if oc.get('min') is not None and ta < oc['min'] or oc.get('max') is not None and ta > oc['max']:
        return False
    if wo.get('min') is not None and tw < wo['min']:
        return False
    mx = wo.get('max')
    if isinstance(mx, list) and mx:
        pts = sorted((float(r['outdoor_c']), float(r['max'])) for r in mx)
        if ta <= pts[0][0]:
            mx = pts[0][1]
        elif ta >= pts[-1][0]:
            mx = pts[-1][1]
        else:
            for (t0, m0), (t1, m1) in zip(pts, pts[1:]):
                if t0 <= ta <= t1:
                    mx = m0 + (m1 - m0) * (ta - t0) / (t1 - t0)
                    break
    return not isinstance(mx, (int, float)) or tw <= mx + 1e-9


def _solver_params(code: str, path: str):
    """cell(hz, ta, tw) -> (heat, Map electricity) kW or None, from a parameter set as build_maps solves a map cell
    (cycle_model.model.power at a fixed frequency, no Auxiliary load, the maps.yaml COP cap, the current limit as the map's
    column end: heat where the electricity reaches the limit less the Electronics). Call it under _LOCK."""
    from tools.modelbuild import aux_loads as AUX
    from tools.modelbuild import core
    from tools.modelbuild.cycle_model import cycle
    from tools.modelbuild.cycle_model import model as SM
    cfg = core.load_module('config').load(os.path.join(MB, 'config', 'maps.yaml'))
    sdoc = _set_doc(path)
    par = SM.load_params(path)
    SM.OPT.update(sdoc.get('opt') or {})
    SM.apply_series(SM.series_of([code]))
    xref, cap = sdoc.get('xref', 5.0), cfg.get('cop_cap')
    mf = core.load_module('hardware_config').load_model_files().get(code) or {}
    sf = core.load_module('hardware_config').load_series().get(mf.get('series')) or {}
    lpm_min = (((sf.get('operating_range') or {}).get('heating') or {}).get('flow_lpm') or {}).get('min') or 0.0
    cw = core.load_module('models.physics').CW
    v = lambda k: (mf.get(k) or {}).get('value') if isinstance(mf.get(k), dict) else mf.get(k)
    x, kw, amp = v('current_limit_a'), v('max_input_kw'), v('max_current_a')
    plim = None
    if all(isinstance(t, (int, float)) and t > 0 for t in (x, kw, amp)):
        try:
            plim = x * kw / amp - AUX.standby_kw(code)
        except ValueError:
            plim = None

    def raw(hz, ta, tw):
        q = max(0.3, hz * 0.13)
        e = math.nan
        for _ in range(10):
            try:
                ret = tw - q / (cw * max(lpm_min, q / (cw * DT_K)))
                e, qq, _te = SM.power(par, q, ta, tw, cycle.rh_test(ta), xref, f_fixed=hz, model=code, tret=ret)
            except (ValueError, ZeroDivisionError, OverflowError):
                return None
            if not (math.isfinite(qq) and qq > 0 and math.isfinite(e) and e > 0):
                return None
            done = abs(qq - q) < 1e-3
            q = qq
            if done:
                break
        return q, e

    def cell(hz, ta, tw, hz_lo=None):
        r = raw(hz, ta, tw)
        if r and plim and r[1] > plim:                      # the current limit: the heat where it is reached
            lo, hi = (hz_lo or 15.0), hz
            rl = raw(lo, ta, tw)
            if not rl or rl[1] > plim:
                return None
            for _ in range(10):
                mid = 0.5 * (lo + hi)
                rm = raw(mid, ta, tw)
                if rm and rm[1] <= plim:
                    lo, rl = mid, rm
                else:
                    hi = mid
            r = (rl[0], plim)
        if r and cap and r[0] > cap * r[1]:
            r = (r[0], r[0] / cap)
        return r
    return cell


def _solver_map(path: str):
    """cell(hz, ta, tw) -> (heat, Map electricity) kW or None from a map file (map_file.MapUnit.at_return) at flow
    (outlet) tw: the pump flow that carries the heat at DT_K, not below the map's lowest flow (the Series' minimum),
    the return from the heat and that flow."""
    from tools.modelbuild import core
    from tools.modelbuild.cycle_model import cycle
    MF = core.load_module('models.map_file')
    cw = core.load_module('models.physics').CW
    head, vals = _map(path)
    mu = MF.MapUnit(head, vals)
    lo, hi = mu.lpm_ax[0], mu.lpm_ax[-1]

    def cell(hz, ta, tw, hz_lo=None):
        q, r = max(0.3, hz * 0.13), None
        rh = 100.0 * cycle.rh_test(ta)
        for _ in range(12):
            lpm = min(hi, max(lo, q / (cw * DT_K)))
            r = mu.at_return(hz, ta, tw - q / (cw * lpm), rh, lpm)
            if not r or not (r[0] > 0 and r[1] > 0):
                return None
            done = abs(r[0] - q) < 1e-3
            q = r[0]
            if done:
                break
        return r
    return cell


def _grid_uncached(code: str, key: str, lim: dict, basis: str, solver_of, airs, flows) -> dict:
    from tools.modelbuild import core
    mf = core.load_module('hardware_config').load_model_files().get(code) or {}
    sf = core.load_module('hardware_config').load_series().get(mf.get('series')) or {}
    rng = (sf.get('operating_range') or {}).get('heating') or {}
    rows = []
    t0 = time.time()
    from tools.modelbuild.cycle_model import model as SM
    with _LOCK, _models_once(SM):
        saved = dict(SM.OPT)
        try:
            cell = solver_of()
            for ta in airs:
                mn, mx = _hz_at(lim['rows'], lim['max_steps'], ta)
                for tw in flows:
                    row = {'outdoor_c': ta, 'flow_c': tw, 'in_range': _in_range(rng, ta, tw), 'min_hz': mn,
                           'max_hz': mx}
                    for tag, hz in (('max', mx), ('min', mn)):
                        r = cell(hz, ta, tw, mn) if row['in_range'] and hz else None
                        row[f'heat_{tag}_kw'] = None if not r else round(r[0], 4)
                        row[f'elec_{tag}_kw'] = None if not r else round(r[1], 4)
                        row[f'cop_{tag}'] = None if not r else round(r[0] / r[1], 4)
                    rows.append(row)
        finally:
            SM.OPT.clear()
            SM.OPT.update(saved)
    return {'version': GRID_VERSION, 'code': code, 'source': key, 'basis': basis, 'limits_basis': lim['basis'],
            'dt_k': DT_K, 'rows': rows, 'seconds': round(time.time() - t0, 2)}


def model_grid(code: str, key: str, cache_dir: str | None = None, use_cache: bool = True, airs=None,
               flows=None) -> dict:
    """One Model's map of a source on an outdoor × flow grid (GRID_AIR × GRID_FLOW by default): per cell the heat,
    Map electricity and COP at the maximum and at the minimum frequency of that outdoor temperature (source_limits),
    at the flow (outlet) temperature with the water's ΔT DT_K (a smaller ΔT where that would take less than the
    Series' minimum flow), the test humidity (cycle_model.cycle.rh_test). A development map is read
    (map_file.MapUnit); a round or study set is solved from its parameter set as build_maps solves a cell (without the
    map's interpolation). Cells outside the Series' operating range are None. Cached on disk by the set's or map's
    hash, the limits and the grid."""
    airs, flows = list(airs or GRID_AIR), list(flows or GRID_FLOW)
    try:
        lim = source_limits(code, key)
    except (KeyError, ValueError, OSError) as e:
        return {'error': f'{type(e).__name__}: {e}'}
    if key.startswith('devmap:'):
        path = dev_maps().get(key[7:], {}).get(code)
        if not path:
            return {'error': f'{key}: no map of {code}'}
        basis, solver_of = f'map file {CUR.rel(path)}', lambda: _solver_map(path)
    else:
        path = set_for(key, code)
        if not path:
            return {'error': f'{key}: no parameter set with {code}'}
        basis, solver_of = f'solved from {CUR.rel(path)}', lambda: _solver_params(code, path)
    h = hashlib.sha256(json.dumps([GRID_VERSION, code, file_hash(path), airs, flows, DT_K, lim['rows'],
                                   lim['max_steps'], lim['basis']], sort_keys=True, default=str).encode()).hexdigest()

    def build():
        try:
            return _grid_uncached(code, key, lim, basis, solver_of, airs, flows)
        except BaseException as e:
            if isinstance(e, KeyboardInterrupt):
                raise
            return {'error': f'{type(e).__name__}: {e}'}
    return _cache_json(cache_dir or CACHE, f'grid-{h[:32]}.json', GRID_VERSION, build, use_cache)


DIFF_VALUES = ('cop_max', 'cop_min', 'heat_max_kw', 'heat_min_kw')


def grid_diff(a: dict, b: dict) -> list[dict]:
    """Per cell of two grids of one Model (model_grid): B − A of the COP at the maximum and the minimum ('d_cop_max',
    'd_cop_min') and the heat there in % of A ('d_heat_max_pct', 'd_heat_min_pct'); None where either has no value."""
    idx = {(r['outdoor_c'], r['flow_c']): r for r in b['rows']}
    out = []
    for ra in a['rows']:
        rb = idx.get((ra['outdoor_c'], ra['flow_c']))
        if rb is None:
            continue
        row = {'outdoor_c': ra['outdoor_c'], 'flow_c': ra['flow_c']}
        for k in ('cop_max', 'cop_min'):
            row[f'd_{k}'] = (round(rb[k] - ra[k], 4) if ra.get(k) is not None and rb.get(k) is not None else None)
        for k in ('max', 'min'):
            row[f'd_heat_{k}_pct'] = _pct(rb.get(f'heat_{k}_kw'), ra.get(f'heat_{k}_kw'))
        out.append(row)
    return out


def _dev_map_set(key: str, code: str) -> str | None:
    """The parameter set a development map was built from (its header's source.params), when it is still there."""
    try:
        p = (_map(dev_maps()[key[7:]][code])[0].get('source') or {}).get('params')
    except (KeyError, OSError, ValueError):
        return None
    p = p and os.path.join(ROOT, p)
    return p if p and os.path.exists(p) else None


def diff_summary(key_a: str, key_b: str, models=None, grid=model_grid, score=score_set) -> list[dict]:
    """One row per Model both sources cover (or the Models given): the largest and the mean |ΔCOP| over the grid at
    the maximum and at the minimum frequency, the largest |Δheat| at the maximum (%), and the change of the
    weather-weighted score B − A (points; a development map scored with the set it was built from)."""
    models = models or sorted(set(source_models(key_a)) & set(source_models(key_b)))
    rows = []
    for code in models:
        ga, gb = grid(code, key_a), grid(code, key_b)
        row = {'model': code}
        if ga.get('error') or gb.get('error'):
            row['note'] = ga.get('error') or gb.get('error')
            rows.append(row)
            continue
        d = grid_diff(ga, gb)
        for k in ('max', 'min'):
            v = [abs(r[f'd_cop_{k}']) for r in d if r[f'd_cop_{k}'] is not None]
            row[f'max_abs_dcop_{k}'] = round(max(v), 4) if v else None
            row[f'mean_abs_dcop_{k}'] = round(sum(v) / len(v), 4) if v else None
        v = [abs(r['d_heat_max_pct']) for r in d if r['d_heat_max_pct'] is not None]
        row['max_abs_dheat_max_pct'] = round(max(v), 3) if v else None
        row['cells'] = len(d)
        ws = []
        for k in (key_a, key_b):
            p = _dev_map_set(k, code) if k.startswith('devmap:') else set_for(k, code)
            s = score(p) if p else {}
            ws.append(_m(((s.get('per_model') or {}).get(code) or {}).get('weighted_hours')) if not s.get('error')
                      else None)
        row['weighted_a'], row['weighted_b'] = ws
        row['d_weighted'] = round(ws[1] - ws[0], 2) if None not in ws else None
        row['note'] = ''
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------------------------------- tilt

TILT_CORNERS = ((-15.0, 55.0), (-7.0, 35.0), (7.0, 55.0), (12.0, 35.0))   # outdoor / flow °C where the trend is read
TILT_GROUPS = ('KEYMARK', 'Panasonic')


def _solve3(a: list[list[float]], b: list[float]) -> list[float] | None:
    """The 3 x 3 linear system a x = b (Gauss with partial pivoting); None when singular."""
    m = [row[:] + [v] for row, v in zip(a, b)]
    for c in range(3):
        p = max(range(c, 3), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-12:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(3):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    return [m[i][3] / m[i][i] for i in range(3)]


def tilt_fit(xs: list[tuple[float, float]], ys: list[float]) -> dict | None:
    """The least-squares plane y = c + a·outdoor + w·flow through (outdoor, flow) -> y: {n, intercept, outdoor (a,
    % per K), flow (w, % per K), r2 (the share of y's variance the plane explains)}; None with fewer than 4 points or
    when outdoor and flow do not vary independently."""
    n = len(ys)
    if n < 4 or len(xs) != n:
        return None
    X = [(1.0, float(t), float(w)) for t, w in xs]
    a = [[sum(r[i] * r[j] for r in X) for j in range(3)] for i in range(3)]
    b = [sum(r[i] * y for r, y in zip(X, ys)) for i in range(3)]
    c = _solve3(a, b)
    if c is None:
        return None
    mean = sum(ys) / n
    sst = sum((y - mean) ** 2 for y in ys)
    sse = sum((y - (c[0] + c[1] * r[1] + c[2] * r[2])) ** 2 for r, y in zip(X, ys))
    return {'n': n, 'intercept': c[0], 'outdoor': c[1], 'flow': c[2], 'r2': (1.0 - sse / sst) if sst > 0 else None}


def tilt(rows: list[dict], by: str = 'err_cop_pct', corners=TILT_CORNERS, groups=TILT_GROUPS) -> dict[str, dict]:
    """The tilt of a model's error over the table points (owner, 16 Dec 2026: does the error drift with the outdoor
    and the water temperature?): per source group (rows' 'source': KEYMARK, Panasonic) the plane `by` (default the
    COP error %, model against table) = c + a·outdoor + w·flow fitted by least squares over the scored points
    (set_points rows), with the slopes a and w in % per K, r2, and the trend's value at the corners (outdoor / flow
    °C, TILT_CORNERS: '-15/55' ...). {group: {n, outdoor, flow, intercept, r2, corners: {'-15/55': %, ...}}}; a
    group without enough points (tilt_fit) is left out. Rounded to 3 decimals."""
    out = {}
    for g in groups:
        rs = [r for r in rows if r.get('source') == g and r.get('scored', True) and r.get(by) is not None]
        f = tilt_fit([(r['outdoor_c'], r['flow_c']) for r in rs], [float(r[by]) for r in rs])
        if not f:
            continue
        rnd = lambda v: None if v is None else round(v, 3)
        out[g] = {'n': f['n'], 'outdoor': rnd(f['outdoor']), 'flow': rnd(f['flow']), 'intercept': rnd(f['intercept']),
                  'r2': rnd(f['r2']),
                  'corners': {f'{t:g}/{w:g}': rnd(f['intercept'] + f['outdoor'] * t + f['flow'] * w)
                              for t, w in corners}}
    return out


def model_tilt(code: str, key: str, cache_dir: str | None = None, pts=set_points) -> tuple[dict, str | None]:
    """(tilt, problem) of one Model in a source (round or study set): tilt() of its points (points())."""
    rows, problem = points(code, key, cache_dir, pts)
    return (tilt(rows) if rows else {}), problem


def set_tilt(path: str, cache_dir: str | None = None, pts=set_points) -> dict:
    """tilt() of all the Models' points of one parameter set (a Series pooled), or {'error': ...}."""
    doc = pts(path) if cache_dir is None else pts(path, cache_dir=cache_dir)
    if doc.get('error'):
        return {'error': doc['error']}
    return tilt(doc['points'])
