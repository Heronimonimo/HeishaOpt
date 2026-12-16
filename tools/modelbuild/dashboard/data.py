"""The model-build dashboard's data (ADR-0011 decision 16): plain functions, no Streamlit, read-only on the repository.

    sources()                      every Fit round (rounds/*/round.yaml; the current one marked from
                                   config/current_round.yaml), then every study set (studies/params/*.json)
    score_set(path)                one parameter set scored on its own Models and options, the way
                                   `simple.model --score-only` scores it (simple/model.py residuals, climate_scores
                                   and the build's MAPE/bias aggregation fan_curve._grp): per Model the KEYMARK and
                                   Panasonic table-electricity error and the EN 14825 weather-weighted error
    scores(keys, series=None)      rows per source and Model, with the change against the current round
    parameters(series, keys)       rows per source and fitted parameter of a Series: value, bounds, at / near a bound
    frequency_limits(code, round)  per grid point the minimum, maximum and minimum stable frequency a Unit uses, each
                                   with its origin (verified / proposal / fitted: limits.resolve)

A source key is 'round:<NAME>' or 'study:<stem>'. Scores are cached on disk under the git-ignored
tools/modelbuild/.cache/dashboard/, keyed by the set file's SHA-256 (and SCORE_VERSION): a change to the set gives a
new key. A change to the model code or to the Model files does not: delete the cache folder then. Nothing else is
written.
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

HERE = os.path.dirname(os.path.abspath(__file__))
MB = os.path.dirname(HERE)                                   # tools/modelbuild
ROOT = os.path.dirname(os.path.dirname(MB))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.modelbuild import current as CUR                  # noqa: E402

CACHE = os.environ.get('HEISHAOPT_DASHBOARD_CACHE') or os.path.join(MB, '.cache', 'dashboard')
STUDY_PARAMS = os.path.join(CUR.STUDIES, 'params')
SCORE_VERSION = 1            # bump when the scoring below changes: old cache files are then ignored
NEAR = 0.02                  # a parameter within 2 % of its bound range from a bound is "near"; within 0.1 % "at"
AT = 0.001
_LOCK = threading.Lock()     # simple.model keeps its options and the Series in module state: one scoring at a time


# ---------------------------------------------------------------------------------------------------- sources

def _series_of_set(doc: dict) -> str | None:
    if doc.get('series'):
        return str(doc['series'])
    try:
        from tools.modelbuild.simple import cycle
        return cycle.series_of(doc.get('models') or [])
    except BaseException:                    # series_of raises SystemExit for an unknown Model
        return None


def current_round() -> str | None:
    try:
        return CUR.current().get('round')
    except FileNotFoundError:
        return None


def list_rounds() -> list[dict]:
    """[{key, name, kind 'round', current, date, label, sets: {Series: path}}] of rounds/*/round.yaml, by name."""
    cur = current_round()
    out = []
    for fn in sorted(glob.glob(os.path.join(CUR.ROUNDS, '*', 'round.yaml'))):
        name = os.path.basename(os.path.dirname(fn))
        doc = CUR.round_doc(name)
        out.append({'key': f'round:{name}', 'name': name, 'kind': 'round', 'current': name == cur,
                    'date': str(doc.get('date') or ''), 'label': name + (' (current)' if name == cur else ''),
                    'sets': CUR.sets(name)})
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
    """simple.model's options as `--score-only` sets them: main()'s argparse defaults, then the options a set predates
    off, then the set's own opt (simple/model.py main, the `sdoc is not None` branch)."""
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
    """The set scored as `simple.model --score-only` does: its Models' table points (load_points), the residuals at the
    set's parameters, the plain MAPE/bias per Model and source group with the build's aggregation (fan_curve._grp) and
    the EN 14825 weighting (climate_scores). Groups as climate_scores makes them: KEYMARK = kmod/kmin/kmax points,
    Panasonic = pan points and Panasonic cells pinned at the maximum (was pan)."""
    from tools.modelbuild.simple import model as SM
    from tools.modelbuild.simple import fan_curve as v9c
    with open(path, encoding='utf-8') as f:
        sdoc = json.load(f)
    models = list(sdoc['models'])
    xref = sdoc.get('xref', 5.0)
    t0 = time.time()
    with _LOCK:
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
    """{name: (lo, hi)} of the set's fitted parameters, read from simple.model.make_unpack, the one place the fit
    clamps them (min/max per parameter, some from the set itself: cv_range, pf_range, e1_rel): each parameter is
    set far above, far below and to 0 with the others at the set's values; None on a side the fit leaves open."""
    from tools.modelbuild.simple import model as SM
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


def set_parameters(path: str) -> list[dict]:
    """[{param, value, lo, hi, flag}] of one set's fitted parameters (its free_final, else free)."""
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
    for n in sorted(sdoc.get('free_final') or sdoc.get('free') or []):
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
