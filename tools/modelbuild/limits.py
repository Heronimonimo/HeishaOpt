"""The frequency limits a Model's Units use, each value with its origin (ADR-0011 decisions 1, 11-13): one call for the
manifest, check_model and the fitted model.

Where the limits live:
  Verified limits   the Model file (hw/hardware/models/<code>.yaml): frequency_limits rows on the Series grid and
                    frequency_max_steps, every row and step with `verified: <date>` (hardware_config.validate refuses
                    one without). With steps, the maximum lives only there: the rows hold the minimum (owner, 21 Dec
                    2026; a row max_hz next to steps is refused) and each row's max_hz is its step's, with its origin
  Proposals         the Series' Frequency log (hw/hardware/frequency_log/<SERIES>.yaml, `proposals`): per Model at most
                    one Proposal with its date, the same rows and steps with their sources and confidences

A Unit uses, per grid point of the Series and per step, the verified value, else the Proposal's.
A Model without steps of its own takes Panasonic's step pattern (pattern_steps, owner 18 Dec 2026): the maximum
steps at a reading of -4 and +4 C (as every J, L and K with known steps), at -11 C when the grid is higher at -15 C
than at -7 C, at +9 C (the L) when lower at +12 C than at +7 C, each step the value of the grid point it covers;
not when the grid does not fit that pattern (the warmer grid point's value between points, as before).

    resolve(code) -> {code, series, grid, rows, max_steps, steerable}
        rows       [{outdoor_c, min_hz, max_hz, min_stable_hz, <confidence keys>, origin: {min_hz, max_hz,
                   min_stable_hz}}]; an origin is {origin: verified, date} | {origin: proposal, date, source},
                   None for a null value
        max_steps  [{up_to_c, max_hz, confidence, origin}] or None
        steerable  the minimum and the maximum verified at every grid point (and every step verified)
    inputs(code)   the same limits shaped as the Model file: what the fit of the heat pump model reads (fitted/data.py)
    state(res)     supported | steerable (decision 13)

    python -m tools.modelbuild.limits MDC05J3E5     the resolved limits with their origins
"""
from __future__ import annotations

import argparse
import functools
import os

from . import core

HARDWARE = core.HARDWARE
VALUES = ('min_hz', 'max_hz', 'min_stable_hz')
CONF_KEYS = ('confidence', 'min_hz_confidence', 'max_hz_confidence', 'min_stable_hz_confidence')
VERIFIED, PROPOSAL = 'verified', 'proposal'
SUPPORTED, STEERABLE = 'supported', 'steerable'


def _cfg():
    return core.load_module('config')


def _hc():
    return core.load_module('hardware_config')


@functools.lru_cache(maxsize=None)
def _series_files(hardware: str) -> dict:
    return _hc().load_series(hardware) if os.path.isdir(os.path.join(hardware, 'series')) else {}


@functools.lru_cache(maxsize=None)
def _model_file(code: str, hardware: str) -> dict | None:
    p = os.path.join(hardware, 'models', f'{code}.yaml')
    return _cfg().load(p) if os.path.exists(p) else None


@functools.lru_cache(maxsize=None)
def _log(series: str, hardware: str) -> dict:
    p = os.path.join(hardware, 'frequency_log', f'{series}.yaml')
    return (_cfg().load(p) or {}) if os.path.exists(p) else {}


def clear_cache() -> None:
    """Forget the files read (after writing a Model file or a Frequency log)."""
    for f in (_series_files, _model_file, _log):
        f.cache_clear()


def proposal(code: str, hardware: str = HARDWARE, series: str | None = None) -> dict | None:
    """The Model's Proposal in its Series' Frequency log ({model, date, frequency_limits, frequency_max_steps, ...}),
    None without one."""
    series = series or (_model_file(code, hardware) or {}).get('series')
    if not series:
        return None
    return next((p for p in _log(series, hardware).get('proposals') or []
                 if isinstance(p, dict) and p.get('model') == code), None)


def step_at(steps, t):
    """The step covering an outdoor reading t (a reading up to and including up_to_c takes its max_hz; the last step,
    up_to_c None, everything warmer); None without steps."""
    return next((s for s in steps or [] if s.get('up_to_c') is None or t <= s['up_to_c']), None)


def _by_point(rows) -> dict:
    return {r.get('outdoor_c'): r for r in rows or [] if isinstance(r, dict)}


def inputs(code: str, hardware: str = HARDWARE) -> dict:
    """{frequency_limits, frequency_max_steps}: what the fit reads, shaped as the Model file. Per
    grid point the Verified row, its null values taken from the Proposal; the Proposal's steps unless the Model file
    has verified steps."""
    mf = _model_file(code, hardware) or {}
    pr = proposal(code, hardware, mf.get('series')) or {}
    ver, pro = _by_point(mf.get('frequency_limits')), _by_point(pr.get('frequency_limits'))
    rows = []
    for t in sorted(set(ver) | set(pro)):
        v, p = ver.get(t), pro.get(t)
        if v is None or p is None:
            rows.append(dict(v or p))
            continue
        r = dict(p)
        r.update({k: x for k, x in v.items() if x is not None})
        rows.append(r)
    steps = mf.get('frequency_max_steps') or pr.get('frequency_max_steps') or None
    if steps:                                          # the maximum lives in the steps: each row's is its step's
        for r in rows:
            st = step_at(steps, r.get('outdoor_c'))
            r['max_hz'] = st.get('max_hz') if st else None
            r.pop('max_hz_confidence', None)
            if st and st.get('max_hz') is not None and st.get('confidence'):
                r['max_hz_confidence'] = st['confidence']
    return {'frequency_limits': rows, 'frequency_max_steps': [dict(s) for s in steps] if steps else None}


def _origin(kind: str, src: dict, prop: dict | None = None, series: str | None = None) -> dict:
    if kind == VERIFIED:
        return {'origin': VERIFIED, 'date': src.get('verified')}
    return {'origin': PROPOSAL, 'date': prop.get('date'), 'source': f'frequency_log/{series}.yaml'}


def _confidence(src: dict, key: str) -> str | None:
    return src.get(f'{key}_confidence') or src.get('confidence')


def _steps(verified, proposed, pr: dict, series: str) -> list | None:
    """The maximum's steps with their origin: the Model file's, else the Proposal's, else None."""
    kind, steps = (VERIFIED, verified) if verified else (PROPOSAL, proposed)
    return [{'up_to_c': s.get('up_to_c'), 'max_hz': s.get('max_hz'), 'confidence': s.get('confidence'),
             'origin': None if s.get('max_hz') is None else _origin(kind, s, pr, series)} for s in steps or []] or None


def resolve(code: str, hardware: str = HARDWARE) -> dict:
    """The limits a Unit of this Model uses, per grid point and step, each value with its origin (module docstring)."""
    mf = _model_file(code, hardware) or {}
    series = mf.get('series')
    grid = list((_series_files(hardware).get(series) or {}).get('frequency_grid_outdoor_c') or [])
    pr = proposal(code, hardware, series) or {}
    ver, pro = _by_point(mf.get('frequency_limits')), _by_point(pr.get('frequency_limits'))
    steps = _steps(mf.get('frequency_max_steps'), pr.get('frequency_max_steps'), pr, series)
    rows = []
    for t in sorted(set(grid) | set(ver) | set(pro)):
        out, origin, srcs = {'outdoor_c': t}, {}, {}
        for k in VALUES:
            if k == 'max_hz' and steps:                # the maximum lives in the steps (verified or the Proposal's)
                st = step_at(steps, t) or {}
                out[k], origin[k] = st.get('max_hz'), dict(st['origin']) if st.get('origin') else None
                if out[k] is not None:
                    srcs[k] = {'confidence': st.get('confidence') or 'low'}
                continue
            kind, src = next(((n, r[t]) for n, r in ((VERIFIED, ver), (PROPOSAL, pro))
                              if (r.get(t) or {}).get(k) is not None), (None, None))
            out[k] = src[k] if src else None
            origin[k] = _origin(kind, src, pr, series) if src else None
            if src:
                srcs[k] = src
        used = list(srcs.values())
        if used and all(s is used[0] for s in used):
            out.update({ck: used[0][ck] for ck in CONF_KEYS if ck in used[0]})     # one source row: as written
        else:
            out.update({f'{k}_confidence': c for k, s in srcs.items() if (c := _confidence(s, k))})      # per value
        out['origin'] = origin
        rows.append(out)

    steps = steps or pattern_steps(rows, grid)
    for s in steps or []:
        if s['confidence'] is None:
            del s['confidence']
    return {'code': code, 'series': series, 'grid': grid, 'rows': rows, 'max_steps': steps,
            'steerable': is_steerable(rows, steps)}


PATTERN = 'panasonic step pattern'      # a step placed by pattern_steps (its value: the grid point's, with its origin)


def pattern_steps(rows: list, grid: list) -> list | None:
    """Panasonic's step pattern from the grid maxima (module docstring): [{up_to_c, max_hz, confidence, origin, at}]
    with the origin of the grid point the value comes from; None when a value is missing or the grid does not fit."""
    by = {r['outdoor_c']: r for r in rows}
    need = (-15.0, -7.0, 2.0, 7.0, 12.0)
    if not all(t in grid and by.get(t, {}).get('max_hz') is not None for t in need):
        return None
    mx = {t: by[t]['max_hz'] for t in grid if by.get(t, {}).get('max_hz') is not None}
    plan = ([(-11, -15.0)] if mx[-15.0] != mx[-7.0] else []) + [(-4, -7.0), (4, 2.0)]
    plan += [(9, 7.0), (None, 12.0)] if mx[12.0] != mx[7.0] else [(None, 7.0)]
    steps = [{'up_to_c': up, 'max_hz': mx[g], 'confidence': by[g].get('max_hz_confidence') or by[g].get('confidence'),
              'origin': dict(by[g]['origin'].get('max_hz') or {}, placed=PATTERN)} for up, g in plan]

    def at(t):
        return next(s['max_hz'] for s in steps if s['up_to_c'] is None or t <= s['up_to_c'])
    if any(at(t) != v for t, v in mx.items()):                 # a grid point the pattern would change: not this Model
        return None
    return steps


def is_steerable(rows: list, steps: list | None = None) -> bool:
    """The minimum and the maximum verified at every grid point, and every known step verified (decision 13)."""
    if not rows:
        return False
    for r in rows:
        for k in ('min_hz', 'max_hz'):
            if r.get(k) is None or (r['origin'].get(k) or {}).get('origin') != VERIFIED:
                return False
    return all((s.get('origin') or {}).get('origin') == VERIFIED for s in steps or [] if s.get('max_hz') is not None)


def has_maximum(res: dict, min_points: int = 3) -> bool:
    """The maximum frequency is known: steps, or max_hz at min_points grid points or more (the rule for a Model in the
    manifest; docs/supported-models.md shows it)."""
    return bool(res.get('max_steps')) or sum(1 for r in res['rows'] if r.get('max_hz') is not None) >= min_points


def state(res: dict) -> str:
    """supported (shadow only) | steerable (the minimum and maximum verified: mode on allowed) of a Model in the
    manifest; one that is not in it is unsupported."""
    return STEERABLE if res['steerable'] else SUPPORTED


def describe(o: dict | None) -> str:
    if not o:
        return '-'
    if o['origin'] == VERIFIED:
        return f"verified {o.get('date')}"
    return f"proposal {o.get('date')} ({o.get('source')})"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('code')
    a = ap.parse_args(argv)
    res = resolve(a.code)
    print(f"{a.code} (Series {res['series']}): "
          f"{'steerable' if res['steerable'] else 'not steerable (minimum and maximum not all verified)'}")
    for r in res['rows']:
        print(f"  {r['outdoor_c']:>5g} C  " + '  '.join(
            f"{k} {'-' if r[k] is None else format(r[k], 'g')} [{describe(r['origin'][k])}]" for k in VALUES))
    for s in res['max_steps'] or []:
        print(f"  step up to {s['up_to_c']}: {s['max_hz']} [{describe(s.get('origin'))}]")


if __name__ == '__main__':
    main()
