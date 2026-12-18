"""Fitted maxima: a Fit round's maximum frequency per outdoor band of one Model (ADR-0011 decisions 7 and 11).

A fit with --fit-max-models fits the maximum per outdoor band (fm_<code>_c / _m / _w: outdoor <= -7 / -7..5 / >= 5 C).
bands() turns a set's values into the round's Fitted maxima, which the round keeps in its round.yaml (fitted_max,
written by `python -m tools.modelbuild.current --fitted-max ROUND`); limits.py uses them where a Model has no Verified
maximum. Nothing is written into the Model files any more (ADR-0011: a Model file holds Verified limits only).

Rules: to 0.5 Hz; the maximum never rises with the outdoor temperature (mid <= cold, warm <= mid: the J family's steps,
R32), the cold band not above a known colder step (an owner's step below -10 C, as the split J 7 / 9 kW: the fit keeps
it, limits.known_cold_steps). check(): every Proposal maximum that names a fit (the maxima fitted_max.py wrote into the
Model files before ADR-0011, moved into the Frequency logs unchanged) agrees with the set it names (tests)."""
from __future__ import annotations

import json
import os
import re

from . import limits as LIM

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PARAMS_DIR = os.path.join(ROOT, 'tools/modelbuild/studies/params')
TAG = LIM.FIT_TAG
BANDS = (('c', None, -7.0), ('m', -7.0, 5.0), ('w', 5.0, None))     # the fit's bands (cycle_model/model.py fm_<code>_c/m/w)


def band_of(outdoor_c: float) -> str:
    """The fit band of a grid row: <= -7 cold, -7..5 mid, >= 5 warm (as model.py assigns a point to fm_*)."""
    return LIM.band_of(outdoor_c)


def bands(par: dict, code: str, cap: float | None = None) -> dict | None:
    """The maxima per band of one Model from a parameter set: rounded to 0.5 Hz, never rising with the outdoor
    temperature, the cold band not above cap (a known colder step). None: the set did not fit this Model's maximum."""
    raw = {b: par.get(f'fm_{code}_{b}') for b, _lo, _hi in BANDS}
    if None in raw.values():
        return None
    c = round(raw['c'] * 2) / 2
    if cap is not None:
        c = min(c, cap)
    m = min(round(raw['m'] * 2) / 2, c)
    w = min(round(raw['w'] * 2) / 2, m)
    return {'c': c, 'm': m, 'w': w, 'raw': raw}


def known_cap(steps) -> float | None:
    """The lowest known (not fitted) step's max_hz among the steps of the cold band (up to -7 C, BANDS), before the first
    fitted or unknown step; None without one. A warmer step is no cap on the cold band: with all steps known (the K
    5 kW, 18 Dec 2026) the warmest step would cap it at the mild-weather maximum.
    steps: a Model's frequency_max_steps as the fit reads them (limits.inputs)."""
    cap = None
    for st in steps or []:
        if LIM.FIT_TAG in str(st.get('source') or '') or st.get('max_hz') is None:
            break
        if st.get('up_to_c') is None or float(st['up_to_c']) > BANDS[0][2]:
            break
        cap = float(st['max_hz']) if cap is None else min(cap, float(st['max_hz']))
    return cap


def model_cap(code: str) -> float | None:
    """known_cap of a Model's steps (Verified limits, else its Proposal)."""
    return known_cap(LIM.inputs(code)['frequency_max_steps'])


def fitted_models(par: dict) -> list:
    return sorted({k[3:-2] for k in par if k.startswith('fm_') and k[-2:] in ('_c', '_m', '_w')})


def check() -> list:
    """Problems: a Proposal maximum that names a fit and differs from what that set gives (or whose set is missing)."""
    from . import frequency_log as FLOG
    bad = []
    for series, doc in FLOG.load_all().items():
        for p in doc.get('proposals') or []:
            code = p['model']
            cap = known_cap(p.get('frequency_max_steps'))
            entries = [(r, band_of(r['outdoor_c']), f"{r['outdoor_c']:+.0f} C") for r in p.get('frequency_limits') or []]
            entries += [(s, 'w' if s.get('up_to_c') is None else band_of(s['up_to_c']), f"step up to {s.get('up_to_c')}")
                        for s in p.get('frequency_max_steps') or []]
            for e, band, where in entries:
                src = str(e.get('source') or '')
                if TAG not in src:
                    continue
                m = re.search(r'set (\w+)', src[src.index(TAG):])
                path = os.path.join(PARAMS_DIR, f'{m.group(1)}.json') if m else ''
                if not m or not os.path.exists(path):
                    bad.append(f'{series} {code} {where}: the set its fitted maximum names is missing')
                    continue
                with open(path, encoding='utf-8') as f:
                    b = bands(json.load(f)['params'], code, cap)
                want = b[band] if b else None
                if want != e.get('max_hz'):
                    bad.append(f"{series} {code} {where}: max_hz {e.get('max_hz')}, set {m.group(1)} gives {want}")
    return bad


if __name__ == '__main__':
    print('\n'.join(check()) or 'every fitted Proposal maximum agrees with its set')
