"""The frequency limits a Model's Units use, each value with its origin (ADR-0011 decisions 1, 11-13): one call for the
build, the manifest, check_model and the unit pages.

Where the limits live:
  Verified limits   the Model file (hw/hardware/models/<code>.yaml): frequency_limits rows on the Series grid and
                    frequency_max_steps, every row and step with `verified: <date>` (hardware_config.validate refuses
                    one without). With steps, the maximum lives only there: the rows hold the minimum (owner, 21 Dec
                    2026; a row max_hz next to steps is refused) and each row's max_hz is its step's, with its origin
  Proposals         the Series' Frequency log (hw/hardware/frequency_log/<SERIES>.yaml, `proposals`): per Model at most
                    one Proposal with its date, the same rows and steps with their sources and confidences
  Fitted maxima     the Fit round (rounds/<ROUND>/round.yaml fitted_max: per Model the cold / mid / warm band,
                    fitted_max.BANDS); the current round by default

Which value a Unit uses, per grid point of the Series (decision 11):
  maximum   verified; else the round's Fitted maximum of the point's band; else the Proposal. A Proposal's known
            colder step (not itself the fit's estimate) stays where the fit kept it as its ceiling
            (known_cold_steps: the split J's step below -10 C), as the fit does
  minimum   verified; else the Proposal; else fitted (no round fits a minimum yet)
  min_stable_hz as the minimum
The steps (frequency_max_steps) follow the same rule per step (a step's band: its up_to_c, the warmest step 'w');
where the Model file or the Proposal has steps, each grid point's maximum is the step that covers it (step_at).
A Model without steps of its own takes Panasonic's step pattern (pattern_steps, owner 18 Dec 2026): the maximum
steps at a reading of -4 and +4 C (as every J, L and K with known steps), at -11 C when the grid is higher at -15 C
than at -7 C, at +9 C (the L) when lower at +12 C than at +7 C, each step the value of the grid point it covers;
not when the grid does not fit that pattern (the warmer grid point's value between points, as before).

    resolve(code, round_name=None) -> {code, series, grid, round, rows, max_steps, steerable}
        rows       [{outdoor_c, min_hz, max_hz, min_stable_hz, <confidence keys>, origin: {min_hz, max_hz,
                   min_stable_hz}}]; an origin is {origin: verified, date} | {origin: proposal, date, source} |
                   {origin: fitted, round}, None for a null value
        max_steps  [{up_to_c, max_hz, confidence, origin}] or None
        steerable  the minimum and the maximum verified at every grid point (and every step verified)
    header(code)   the map header's frequency_limits / frequency_max_steps, with the origins (decision 12)
    inputs(code)   what the fit reads: per grid point the Verified limit, else the Proposal, Model-file shaped; never
                   a fitted value (the fit's own output is not its input)
    state(res, has_map) -> unsupported | supported | steerable (decision 13)

    python -m tools.modelbuild.limits MDC05J3E5 [--round R0]     the resolved limits with their origins
"""
from __future__ import annotations

import argparse
import functools
import os

from . import core

HARDWARE = core.HARDWARE
VALUES = ('min_hz', 'max_hz', 'min_stable_hz')
CONF_KEYS = ('confidence', 'min_hz_confidence', 'max_hz_confidence', 'min_stable_hz_confidence')
FIT_TAG = 'maximum: estimated from the fit ('      # a maximum a fit wrote (before ADR-0011: fitted_max.py)
VERIFIED, PROPOSAL, FITTED = 'verified', 'proposal', 'fitted'
UNSUPPORTED, SUPPORTED, STEERABLE = 'unsupported', 'supported', 'steerable'
STATES = (UNSUPPORTED, SUPPORTED, STEERABLE)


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
    """Forget the files read (after writing a Model file, a Frequency log or a round)."""
    for f in (_series_files, _model_file, _log, _round_fitted):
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
    """{frequency_limits, frequency_max_steps}: what the fit reads, shaped as the Model file was before ADR-0011. Per
    grid point the Verified row, its null values taken from the Proposal; the Proposal's steps unless the Model file
    has verified steps. No fitted value."""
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


def _is_fitted(entry: dict) -> bool:
    return FIT_TAG in str(entry.get('source') or '')


def known_cold_steps(steps) -> list | None:
    """[(up_to_c, max_hz)]: the colder steps that are not a fit's estimate (an owner's or a manual's maximum, e.g. the
    split J's step below -10 C), up to the first fitted or unknown step; None without one. A fit of the maximum keeps
    them as its ceiling: its bands apply only warmer (owner, 15 Dec 2026)."""
    out = []
    for st in steps or []:
        t, hz = st.get('up_to_c'), st.get('max_hz')
        if t is None or hz is None or _is_fitted(st):
            break
        out.append((float(t), float(hz)))
    return out or None


def band_of(outdoor_c) -> str:
    """The fit's band of an outdoor temperature (cycle_model/model.py fm_<code>_c/m/w): <= -7 cold, -7..5 mid, >= 5 warm;
    None (the warmest step) is warm."""
    if outdoor_c is None:
        return 'w'
    return 'c' if outdoor_c <= -7.0 else ('m' if outdoor_c < 5.0 else 'w')


@functools.lru_cache(maxsize=None)
def _round_fitted(name: str | None) -> tuple[str | None, dict]:
    """(round spec, {Model: {c, m, w}}) of a round's (or variant's: 'R1/A') stored Fitted maxima (round.yaml
    fitted_max; current.check keeps them equal to the round's sets); the current round and variant by default."""
    from . import current as CUR
    try:
        name = CUR.resolve_spec(name)
        doc = CUR.variant_doc(name)
    except (OSError, KeyError, ValueError):
        return name, {}
    return name, {r['model']: {'c': r['max_hz_c'], 'm': r['max_hz_m'], 'w': r['max_hz_w']}
                  for r in doc.get('fitted_max') or [] if isinstance(r, dict)}


def _origin(kind: str, src: dict | None = None, prop: dict | None = None, series: str | None = None,
            round_name: str | None = None) -> dict:
    if kind == VERIFIED:
        return {'origin': VERIFIED, 'date': src.get('verified')}
    if kind == PROPOSAL:
        return {'origin': PROPOSAL, 'date': prop.get('date'), 'source': f'frequency_log/{series}.yaml'}
    return {'origin': FITTED, 'round': round_name}


def _confidence(src: dict | None, key: str) -> str | None:
    if src is None:
        return None
    return src.get(f'{key}_confidence') or src.get('confidence')


def resolve(code: str, round_name: str | None = None, hardware: str = HARDWARE, fitted: dict | None = None) -> dict:
    """The limits a Unit of this Model uses, per grid point and step, each value with its origin (module docstring).
    fitted: {c, m, w} to use instead of the round's (a round being built); round_name: the round (default current)."""
    mf = _model_file(code, hardware) or {}
    series = mf.get('series')
    grid = list((_series_files(hardware).get(series) or {}).get('frequency_grid_outdoor_c') or [])
    pr = proposal(code, hardware, series) or {}
    rname, fm = _round_fitted(round_name)
    fit = fitted if fitted is not None else fm.get(code)
    ver, pro = _by_point(mf.get('frequency_limits')), _by_point(pr.get('frequency_limits'))
    cold = known_cold_steps(mf.get('frequency_max_steps') or pr.get('frequency_max_steps'))

    # a Proposal with every step known (none a fit's estimate) keeps the warmest too: nothing is left to the fit
    all_known = bool(pr.get('frequency_max_steps')) and all(
        s.get('max_hz') is not None and not _is_fitted(s) for s in pr['frequency_max_steps'])

    def under_known(t) -> bool:
        return all_known or any(t is not None and t <= th for th, _hz in cold or ())

    steps = None
    vsteps, psteps = mf.get('frequency_max_steps'), pr.get('frequency_max_steps')
    if vsteps:
        steps = [{'up_to_c': s.get('up_to_c'), 'max_hz': s.get('max_hz'), 'confidence': s.get('confidence'),
                  'origin': _origin(VERIFIED, s) if s.get('max_hz') is not None else None} for s in vsteps]
    elif psteps:
        steps = []
        for s in psteps:
            t = s.get('up_to_c')
            if fit and not under_known(t):
                steps.append({'up_to_c': t, 'max_hz': fit[step_band(t)], 'confidence': 'low',
                              'origin': _origin(FITTED, round_name=rname)})
            else:
                steps.append({'up_to_c': t, 'max_hz': s.get('max_hz'), 'confidence': s.get('confidence'),
                              'origin': _origin(PROPOSAL, s, pr, series) if s.get('max_hz') is not None else None})
    rows = []
    for t in sorted(set(grid) | set(ver) | set(pro)):
        v, p = ver.get(t), pro.get(t)
        out, origin, srcs = {'outdoor_c': t}, {}, {}
        for k in VALUES:
            val, kind, src = None, None, None
            if k == 'max_hz' and steps:                # the maximum lives in the steps (verified or the Proposal's)
                st = step_at(steps, t)
                out[k] = st.get('max_hz') if st else None
                origin[k] = dict(st['origin']) if st and out[k] is not None and st.get('origin') else None
                if out[k] is not None:
                    srcs[k] = {'confidence': st.get('confidence') or 'low'}
                continue
            if v is not None and v.get(k) is not None:
                val, kind, src = v[k], VERIFIED, v
            elif k == 'max_hz' and fit and not under_known(t):
                val, kind = fit[band_of(t)], FITTED
            elif p is not None and p.get(k) is not None:
                val, kind, src = p[k], PROPOSAL, p
            elif k == 'max_hz' and fit:
                val, kind = fit[band_of(t)], FITTED
            out[k] = val
            origin[k] = None if kind is None else _origin(kind, src, pr, series, rname)
            if kind is not None:
                srcs[k] = src
        used = [s for s in srcs.values()]
        if used and all(s is not None and s is used[0] for s in used):
            out.update({ck: used[0][ck] for ck in CONF_KEYS if ck in used[0]})     # one source row: as written
        else:
            for k, s in srcs.items():                                             # per value; a fitted one is low
                c = 'low' if s is None else _confidence(s, k)
                if c:
                    out[f'{k}_confidence'] = c
        out['origin'] = origin
        rows.append(out)

    if not steps:
        steps = pattern_steps(rows, grid)
    for s in steps or []:
        if s['confidence'] is None:
            del s['confidence']
    return {'code': code, 'series': series, 'grid': grid, 'round': rname, 'rows': rows, 'max_steps': steps,
            'steerable': is_steerable(rows, steps)}


PATTERN = 'panasonic step pattern'      # a step placed by pattern_steps (its value: the grid point's, with its origin)


def step_band(up_to_c) -> str:
    """The fit band a step's maximum comes from, by the grid points it covers at Panasonic's step points: up to -4 C the
    cold band (it covers -7 C), up to +4 C the mid band (-2 and +2 C), warmer the warm band."""
    if up_to_c is None:
        return 'w'
    return 'c' if up_to_c <= -4 else 'm' if up_to_c <= 4 else 'w'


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


def state(res: dict | None, has_map: bool) -> str:
    """unsupported (no map) | supported (a map: shadow only) | steerable (a map, the minimum and maximum verified:
    mode on allowed)."""
    if not has_map:
        return UNSUPPORTED
    return STEERABLE if res and res.get('steerable') else SUPPORTED


def header(code: str, round_name: str | None = None, hardware: str = HARDWARE, fitted: dict | None = None,
           res: dict | None = None) -> dict:
    """The map header's limits (decision 12): every value with its origin. frequency_limits [{outdoor_c, min_hz,
    max_hz, min_stable_hz, origin}], frequency_max_steps [{up_to_c, max_hz, origin}] or None."""
    res = res or resolve(code, round_name, hardware, fitted)
    return {'frequency_limits': [{k: r.get(k) for k in ('outdoor_c',) + VALUES + ('origin',)} for r in res['rows']],
            'frequency_max_steps': [{k: s.get(k) for k in ('up_to_c', 'max_hz', 'origin')}
                                    for s in res['max_steps']] if res['max_steps'] else None}


def round_of_header(head: dict) -> str | None:
    """The round a map header's fitted values name (None: none fitted)."""
    for r in (head.get('frequency_limits') or []) + (head.get('frequency_max_steps') or []):
        for o in ((r.get('origin') or {}).values() if 'outdoor_c' in r else [r.get('origin')]):
            if isinstance(o, dict) and o.get('origin') == FITTED:
                return o.get('round')
    return None


def describe(o: dict | None) -> str:
    if not o:
        return '-'
    if o['origin'] == VERIFIED:
        return f"verified {o.get('date')}"
    if o['origin'] == PROPOSAL:
        return f"proposal {o.get('date')} ({o.get('source')})"
    return f"fitted ({o.get('round')})"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('code')
    ap.add_argument('--round', default=None)
    a = ap.parse_args(argv)
    res = resolve(a.code, a.round)
    print(f"{a.code} (Series {res['series']}, round {res['round']}): "
          f"{'steerable' if res['steerable'] else 'not steerable (minimum and maximum not all verified)'}")
    for r in res['rows']:
        print(f"  {r['outdoor_c']:>5g} C  " + '  '.join(
            f"{k} {'-' if r[k] is None else format(r[k], 'g')} [{describe(r['origin'][k])}]" for k in VALUES))
    for s in res['max_steps'] or []:
        print(f"  step up to {s['up_to_c']}: {s['max_hz']} [{describe(s.get('origin'))}]")


if __name__ == '__main__':
    main()
