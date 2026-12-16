"""Fitted maxima into the Model files (owner, 15 Dec 2026: "fitted maximums should be updated with each fitting round").

Where no owner or manual states a Model's maximum frequency, its Model file holds the fit's estimate (max_hz_confidence
"low", the source "maximum: estimated from the fit (round R, set S: ...)"). A fit with --fit-max-models fits it per
outdoor band (fm_<code>_c / _m / _w: outdoor <= -7 / -7..5 / >= 5 C). This tool writes a set's bands into those rows,
so every fit round that refits the maximum updates the files in the same commit:

  python -m tools.modelbuild.fitted_max --params tools/modelbuild/studies/params/nh1_k.json --round NH1          # show
  python -m tools.modelbuild.fitted_max --params tools/modelbuild/studies/params/nh1_k.json --round NH1 --write  # write

Rules: to 0.5 Hz; the maximum never rises with the outdoor temperature (mid <= cold, warm <= mid: the J family's steps,
R32), the cold band not above a known colder step (an owner's step below -10 C, as the split J 7 / 9 kW: the fit keeps
it, simple/model.py known_cold_steps); only rows and frequency_max_steps whose maximum is the fit's own are written: an
owner's or a manual's maximum is never overwritten (the tool refuses a Model with none). check(): every fitted row and
step agrees with the set its source names (tests)."""
from __future__ import annotations

import argparse
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODELS_DIR = os.path.join(ROOT, 'tools/modelbuild/hw/hardware/models')
PARAMS_DIR = os.path.join(ROOT, 'tools/modelbuild/studies/params')
TAG = 'maximum: estimated from the fit ('
BANDS = (('c', None, -7.0), ('m', -7.0, 5.0), ('w', 5.0, None))     # the fit's bands (simple/model.py fm_<code>_c/m/w)


def band_of(outdoor_c: float) -> str:
    """The fit band of a grid row: <= -7 cold, -7..5 mid, >= 5 warm (as model.py assigns a point to fm_*)."""
    return 'c' if outdoor_c <= -7.0 else ('m' if outdoor_c < 5.0 else 'w')


def bands(par: dict, code: str, cap: float | None = None) -> dict | None:
    """The written maxima per band of one Model from a parameter set: rounded to 0.5 Hz, never rising with the outdoor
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


def _source_tail(round_name: str, set_name: str, b: dict, par: dict, code: str) -> str:
    raw = b['raw']
    lowered = ''
    if par.get('kw') is not None and par.get('t0') is not None:
        lowered = f", lowered in the cold at high water by kw {par['kw']:.3f}, t0 {par['t0']:.1f} C"
    return (f"{TAG}round {round_name}, set {set_name}: the Panasonic full-load cells below 0.98 x nominal run at a fitted "
            f"maximum per band, outdoor <= -7 / -7..5 / >= 5 C: {raw['c']:.1f} / {raw['m']:.1f} / {raw['w']:.1f} Hz"
            f"{lowered}; written by fitted_max.py: to 0.5 Hz, never rising with the outdoor temperature)")


def _close(s: str, start: int) -> int:
    """Index just past the parenthesis that closes the one opening at start - 1 (nested parentheses allowed)."""
    depth = 1
    for i in range(start, len(s)):
        depth += {'(': 1, ')': -1}.get(s[i], 0)
        if depth == 0:
            return i + 1
    raise ValueError('unbalanced parentheses in a source')


def _rows(text: str):
    """(start, end, outdoor_c) of each frequency_limits row in a Model file's text."""
    blk = re.search(r'^frequency_limits:\n((?:  .*\n|\n)*)', text, re.M)
    if not blk:
        return
    starts = [m.start() + blk.start(1) for m in re.finditer(r'^  - outdoor_c: ', blk.group(1), re.M)]
    ends = starts[1:] + [blk.end(1)]
    for a, e in zip(starts, ends):
        yield a, e, float(re.match(r'  - outdoor_c: (-?[\d.]+)', text[a:e]).group(1))


def _steps(text: str):
    """(start, end, up_to_c or None) of each frequency_max_steps entry in a Model file's text."""
    blk = re.search(r'^frequency_max_steps:\n((?:  .*\n|\n)*)', text, re.M)
    if not blk:
        return
    starts = [m.start() + blk.start(1) for m in re.finditer(r'^  - up_to_c: ', blk.group(1), re.M)]
    ends = starts[1:] + [blk.end(1)]
    for a, e in zip(starts, ends):
        t = re.match(r'  - up_to_c: (\S+)', text[a:e]).group(1)
        yield a, e, None if t == 'null' else float(t)


def _fitted(entry: str, conf_key: str):
    src = re.search(r'^    source: "(.*)"$', entry, re.M)
    ok = src and TAG in src.group(1) and re.search(rf'^    {conf_key}: "low"$', entry, re.M)
    return src if ok else None


def known_cap(text: str) -> float | None:
    """The lowest known (not fitted) colder step's max_hz, before the first fitted step; None without one."""
    cap = None
    for a, e, _t in _steps(text):
        st = text[a:e]
        hz = re.search(r'^    max_hz: (\S+)$', st, re.M).group(1)
        if _fitted(st, 'confidence') or hz == 'null':
            break
        cap = float(hz) if cap is None else min(cap, float(hz))
    return cap


def _entries(text: str):
    """(start, end, band, conf_key) of every grid row and step whose band a set writes."""
    for a, e, oc in _rows(text):
        yield a, e, band_of(oc), 'max_hz_confidence', oc
    for a, e, t in _steps(text):
        yield a, e, 'w' if t is None else band_of(t), 'confidence', t


def update_text(text: str, code: str, par: dict, round_name: str, set_name: str) -> tuple[str, list]:
    """The Model file's text with the set's maxima in its fitted rows; and the changes [(outdoor, old, new)]."""
    b = bands(par, code, known_cap(text))
    if b is None:
        raise SystemExit(f'{set_name}: no fitted maximum for {code} (fit it with --fit-max-models)')
    out, pos, changes = [], 0, []
    for a, e, band, ck, oc in sorted(_entries(text)):
        row = text[a:e]
        src = _fitted(row, ck)
        if not src:
            continue
        new = b[band]
        old = float(re.search(r'^    max_hz: (-?[\d.]+)$', row, re.M).group(1))
        s = src.group(1)
        i = s.index(TAG)
        j = _close(s, i + len(TAG))
        s = s[:i] + _source_tail(round_name, set_name, b, par, code) + s[j:]
        row = re.sub(r'^    max_hz: .*$', f'    max_hz: {new}', row, count=1, flags=re.M)
        row = row[:row.index('    source: "')] + f'    source: "{s}"' + row[row.index('    source: "') + len(src.group(0)):]
        out += [text[pos:a], row]
        pos = e
        if ck == 'max_hz_confidence':
            changes.append((oc, old, new))
    if not changes:
        raise SystemExit(f'{code}: no row with a fitted maximum (an owner\'s or a manual\'s maximum is never overwritten)')
    out.append(text[pos:])
    return ''.join(out), changes


def fitted_models(par: dict) -> list:
    return sorted({k[3:-2] for k in par if k.startswith('fm_') and k[-2:] in ('_c', '_m', '_w')})


def check() -> list:
    """Problems: a fitted row whose maximum differs from what its named set gives (or whose set is missing)."""
    bad = []
    for fn in sorted(os.listdir(MODELS_DIR)):
        text = open(os.path.join(MODELS_DIR, fn), encoding='utf-8').read()
        code = fn[:-5]
        cap = known_cap(text)
        for a, e, band, _ck, oc in _entries(text):
            row = text[a:e]
            src = re.search(r'^    source: "(.*)"$', row, re.M)
            if not (src and TAG in src.group(1)):
                continue
            where = f'{oc:+.0f} C' if _ck == 'max_hz_confidence' else f'step up to {oc}'
            m = re.search(r'set (\w+)', src.group(1)[src.group(1).index(TAG):])
            path = os.path.join(PARAMS_DIR, f'{m.group(1)}.json') if m else ''
            if not m or not os.path.exists(path):
                bad.append(f'{code} {where}: the set its fitted maximum names is missing')
                continue
            b = bands(json.load(open(path))['params'], code, cap)
            want = b[band] if b else None
            got = float(re.search(r'^    max_hz: (-?[\d.]+)$', row, re.M).group(1))
            if want != got:
                bad.append(f'{code} {where}: max_hz {got}, set {m.group(1)} gives {want}')
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--params', required=True, help='the round\'s kept set (studies/params/<set>.json)')
    ap.add_argument('--round', required=True, help='the round that fitted it (its studies/rounds/<NAME>.yaml)')
    ap.add_argument('--models', default='', help='Models to write (default: every Model the set fitted a maximum for)')
    ap.add_argument('--write', action='store_true', help='write the Model files (else only show the changes)')
    a = ap.parse_args()
    par = json.load(open(a.params))['params']
    set_name = os.path.splitext(os.path.basename(a.params))[0]
    for code in [c for c in a.models.split(',') if c] or fitted_models(par):
        fn = os.path.join(MODELS_DIR, f'{code}.yaml')
        text, changes = update_text(open(fn, encoding='utf-8').read(), code, par, a.round, set_name)
        print(f'{code}: ' + ', '.join(f'{oc:+.0f} C {old:g} -> {new:g}' for oc, old, new in changes))
        if a.write:
            open(fn, 'w', encoding='utf-8', newline='\n').write(text)
    if not a.write:
        print('(not written: add --write)')


if __name__ == '__main__':
    main()
