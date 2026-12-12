"""What a Model still needs before its Unit map can be built and shipped: one checklist per Model, from the files only.

    python -m tools.modelbuild.check_model MDC05J3E5      one Model: every check with what to do when it fails;
                                                          exit 0 when it is ready (build + ship), else 1
    python -m tools.modelbuild.check_model --series J     every Model of a Series as a table
    python -m tools.modelbuild.check_model --all          every Model file

Build (build_maps.py can solve the map):
  model file       tools/modelbuild/hw/hardware/models/<code>.yaml
  valid            hardware_config.validate() reports nothing for the Model or its Series file
  operating range  the Series file's operating_range.heating: outdoor_c, outlet_c, flow_lpm (min and max)
  frequency range  frequency_limits rows with min_hz and max_hz (the map's frequency axis)
  table points     Panasonic and/or HP KEYMARK points in the Model file (table_points.py / keymark.py)
  fitted           a parameter set in simple/params/ whose fit included the Model (its "models")
Ship (map_manifest.py puts it in the integration's manifest, so HeishaOpt steers it):
  max frequency    map_manifest.has_frequency_limits: frequency_max_steps, or max_hz at 3 grid points or more
  HeishaMon name   heishamon_models.yaml (outdoor_code / same_as) or the Model file's heishamon_codes
Information only: the standby power (KEYMARK P_SB: the electronics in the values), already supported, validated."""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

from . import core
from .map_manifest import OUT as MANIFEST, VALIDATION, has_frequency_limits

HERE = os.path.dirname(os.path.abspath(__file__))
PARAMS = os.path.join(HERE, 'simple', 'params')
BUILD = ('model file', 'valid', 'operating range', 'frequency range', 'table points', 'fitted')
SHIP = ('max frequency', 'HeishaMon name')


def _hc():
    return core.load_module('hardware_config')


def series_codes(series: str) -> list[str]:
    """The Model codes of a Series (its Model files)."""
    return sorted(c for c, m in _hc().load_models().items() if m.get('series') == series)


def fitted_codes() -> dict[str, str]:
    """Model code → the parameter file (simple/params/*.json) whose fit included it."""
    out = {}
    for fn in sorted(glob.glob(os.path.join(PARAMS, '*.json'))):
        with open(fn, encoding='utf-8') as f:
            for c in json.load(f).get('models') or []:
                out.setdefault(c, os.path.relpath(fn, os.path.join(HERE, '..', '..')))
    return out


def _heishamon_names(code: str, m: dict) -> list[str]:
    HC, cfg = _hc(), core.load_module('config')
    hm = [h for h in cfg.load(os.path.join(HC.DIR, 'heishamon_models.yaml')).get('models') or [] if isinstance(h, dict)]
    names = [h.get('top92_label') or h.get('outdoor_code') for h in hm
             if code in (h.get('outdoor_code'), h.get('same_as'))]
    return names + [c for c in (HC.value(m.get('heishamon_codes')) or []) if c]


def check(code: str) -> list[tuple[str, bool, str]]:
    """[(check, ok, detail or what to do)] for one Model, in the order of BUILD then SHIP then information."""
    HC = _hc()
    models, series = HC.load_models(), HC.load_series()
    m = models.get(code)
    if m is None:
        return [('model file', False, f'add tools/modelbuild/hw/hardware/models/{code}.yaml (copy a Model of the same '
                                      'Series; every value with its source) and list it in its Series file')]
    sid = m.get('series')
    s = series.get(sid) or {}
    out = [('model file', True, f'models/{code}.yaml, Series {sid}')]
    errs = [e for e in HC.validate() if e.startswith((f'models/{code}.yaml', f'series/{sid}.yaml'))
            and 'warning' not in e]
    out.append(('valid', not errs, '; '.join(errs[:3]) + (' …' if len(errs) > 3 else '') if errs
                else 'hardware_config.validate(): no errors'))
    rng = (s.get('operating_range') or {}).get('heating') or {}
    miss = [f'{k}.{x}' for k in ('outdoor_c', 'outlet_c', 'flow_lpm') for x in ('min', 'max')
            if (rng.get(k) or {}).get(x) is None]
    out.append(('operating range', not miss, f'add to series/{sid}.yaml operating_range.heating: ' + ', '.join(miss)
                if miss else 'heating: outdoor, outlet and flow ranges'))
    lim = [r for r in m.get('frequency_limits') or [] if isinstance(r, dict)]
    lo = [r['min_hz'] for r in lim if isinstance(r.get('min_hz'), (int, float))]
    hi = [r['max_hz'] for r in lim if isinstance(r.get('max_hz'), (int, float))]
    out.append(('frequency range', bool(lo and hi), f'{min(lo):g}–{max(hi):g} Hz' if lo and hi else
                'add frequency_limits rows with min_hz and max_hz (service manual / HeishaMon logs)'))
    pts = (m.get('table_points') or {}).get('points') or []
    kinds = sorted({x.get('kind') for x in (m.get('table_points') or {}).get('sources') or []})
    out.append(('table points', bool(pts), f'{len(pts)} points ({", ".join(kinds)})' if pts else
                'add table_points: python -m tools.modelbuild.table_points / python -m tools.modelbuild.keymark'))
    fit = fitted_codes().get(code)
    out.append(('fitted', bool(fit), fit or f'fit the Simple model with {code} (a round like SVA19: module '
                                            f'simple.model, --models incl. {code}) and add the result to simple/params/'))
    out.append(('max frequency', has_frequency_limits(m), 'known' if has_frequency_limits(m) else
                'add frequency_max_steps, or max_hz at 3 or more points of the Series grid'))
    names = _heishamon_names(code, m)
    out.append(('HeishaMon name', bool(names), ', '.join(names[:3]) if names else
                'add an entry with outdoor_code / same_as to hw/hardware/heishamon_models.yaml'))
    sb = any(x.get('kind') == 'keymark' and x.get('p_sb_w') is not None
             for x in (m.get('table_points') or {}).get('sources') or [])
    out.append(('standby power', sb, 'KEYMARK P_SB' if sb else 'not declared: the map has no electronics in it'))
    with open(MANIFEST, encoding='utf-8') as f:
        ship = {e['code']: e for e in json.load(f).get('maps') or []}
    e = ship.get(code)
    out.append(('supported now', bool(e), f"map {e['map']['version']}" if e else 'not in maps/manifest.json yet'))
    val = core.load_module('config').load(VALIDATION) or {}
    v = val.get(code) or {}
    out.append(('validated', bool(v.get('oem_validated') or v.get('user_validated')),
                ', '.join(k for k in ('oem_validated', 'user_validated') if v.get(k)) or 'not yet'))
    return out


def ready(code: str) -> bool:
    """Every build and ship check passes: the Model's map can be built and shipped."""
    ok = {k: v for k, v, _ in check(code)}
    return all(ok.get(k) for k in BUILD + SHIP)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('code', nargs='?')
    ap.add_argument('--series')
    ap.add_argument('--all', action='store_true')
    a = ap.parse_args(argv)
    if a.code:
        rows = check(a.code)
        for k, ok, d in rows:
            tag = 'ok  ' if ok else ('info' if k not in BUILD + SHIP else 'TODO')
            print(f'{tag} {k:16s} {d}')
        r = all(ok for k, ok, _ in rows if k in BUILD + SHIP)
        print(f"\n{a.code}: {'ready to build and ship' if r else 'not ready'}")
        return 0 if r else 1
    codes = series_codes(a.series) if a.series else sorted(_hc().load_models()) if a.all else None
    if codes is None:
        ap.error('a Model code, --series or --all')
    cols = BUILD + SHIP + ('supported now',)
    print('| Model | ' + ' | '.join(cols) + ' | ready |')
    print('|---|' + '---|' * (len(cols) + 1))
    for c in codes:
        ok = {k: v for k, v, _ in check(c)}
        print(f'| {c} | ' + ' | '.join('✅' if ok.get(k) else '—' for k in cols)
              + f" | {'✅' if all(ok.get(k) for k in BUILD + SHIP) else '—'} |")
    return 0


if __name__ == '__main__':
    sys.exit(main())
