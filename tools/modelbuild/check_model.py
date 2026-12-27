"""What a Model still needs before HeishaOpt can support it: one checklist per Model, from the files only.

    python -m tools.modelbuild.check_model MDC05J3E5      one Model: every check with what to do when it fails;
                                                          exit 0 when it is ready, else 1
    python -m tools.modelbuild.check_model --series J     every Model of a Series as a table
    python -m tools.modelbuild.check_model --all          every Model file

Needed:
  model file       tools/modelbuild/hw/hardware/models/<code>.yaml
  valid            hardware_config.validate() reports nothing for the Model or its Series file
  operating range  the Series file's operating_range.heating: outdoor_c, outlet_c, flow_lpm (min and max)
  frequency range  a minimum and a maximum frequency a Unit uses (limits.resolve: Verified in the Model file or a
                   Proposal in the Frequency log)
  table points     Panasonic and/or HP KEYMARK points (hw/data; ADR-0011)
  fitted model     the shipped fitted model knows the Model (fitted/fit.py, ADR-0013)
  max frequency    map_manifest.has_frequency_limits: frequency_max_steps, or max_hz at 3 grid points or more
  HeishaMon name   heishamon_models.yaml (outdoor_code / same_as, or aliases)
  standby power    KEYMARK P_SB, or a stand-in
Information only: already supported, verified limits (Steerable: the minimum and maximum verified at every grid point,
ADR-0011), validated."""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import core
from .map_manifest import OUT as MANIFEST, VALIDATION

NEEDED = ('model file', 'valid', 'operating range', 'frequency range', 'table points', 'fitted model', 'max frequency',
          'HeishaMon name', 'standby power')


def _hc():
    return core.load_module('hardware_config')


def series_codes(series: str) -> list[str]:
    """The Model codes of a Series (its Model files)."""
    return sorted(c for c, m in _hc().load_models().items() if m.get('series') == series)


def _heishamon_names(code: str, m: dict) -> list[str]:
    HC, cfg = _hc(), core.load_module('config')
    hm = [h for h in cfg.load(os.path.join(HC.DIR, 'heishamon_models.yaml')).get('models') or [] if isinstance(h, dict)]
    names = [h.get('top92_label') or h.get('outdoor_code') for h in hm
             if code in (h.get('outdoor_code'), h.get('same_as'))]
    return names + HC.aliases().get(code, [])


def check(code: str) -> list[tuple[str, bool, str]]:
    """[(check, ok, detail or what to do)] for one Model, in the order of NEEDED, then information."""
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
    from . import limits as LIM
    res = LIM.resolve(code)
    lo = [r['min_hz'] for r in res['rows'] if isinstance(r.get('min_hz'), (int, float))]
    hi = [r['max_hz'] for r in res['rows'] if isinstance(r.get('max_hz'), (int, float))]
    out.append(('frequency range', bool(lo and hi), f'{min(lo):g}–{max(hi):g} Hz' if lo and hi else
                f'add a Proposal with min_hz and max_hz to frequency_log/{sid}.yaml (service manual / HeishaMon logs)'))
    pts = (m.get('table_points') or {}).get('points') or []
    kinds = sorted({x.get('kind') for x in (m.get('table_points') or {}).get('sources') or []})
    out.append(('table points', bool(pts), f'{len(pts)} points ({", ".join(kinds)})' if pts else
                'add its Panasonic table (tools/extract_*_tables.py → hw/data/panasonic) or its KEYMARK subtype (hw/data/keymark/subtypes.yaml + the CSV)'))
    from .fitted import fit as FIT
    known = code in FIT.FU._MODEL["units"]
    out.append(('fitted model', known, 'in models/fitted_model.json' if known else
                'python -m tools.modelbuild.fitted.fit --version YYYY.M.D-n'))
    known = LIM.has_maximum(res)
    out.append(('max frequency', known, 'known' if known else
                'add frequency_max_steps, or max_hz at 3 or more points of the Series grid (a Proposal)'))
    names = _heishamon_names(code, m)
    out.append(('HeishaMon name', bool(names), ', '.join(names[:3]) if names else
                'add an entry with outdoor_code / same_as to hw/hardware/heishamon_models.yaml'))
    sb = any(x.get('kind') == 'keymark' and x.get('p_sb_w') is not None
             for x in (m.get('table_points') or {}).get('sources') or [])
    stand_in = not sb and m.get('standby_power_w') is not None
    out.append(('standby power', sb or stand_in, 'KEYMARK P_SB' if sb else
                'a stand-in (standby_power_w, low confidence; ADR-0010 amendment)' if stand_in else
                'not declared (ADR-0010)'))
    with open(MANIFEST, encoding='utf-8') as f:
        ship = {e['code']: e for e in json.load(f).get('maps') or []}
    e = ship.get(code)
    out.append(('supported now', bool(e), e['state'] if e else
                f'not in maps/manifest.json yet: python -m tools.modelbuild.map_manifest --add {code} (the owner decides)'))
    kinds = sorted({(r['origin'].get(k) or {}).get('origin') for r in res['rows'] for k in ('min_hz', 'max_hz')} - {None})
    out.append(('verified limits', res['steerable'], 'steerable: the minimum and maximum verified at every grid point'
                if res['steerable'] else 'not steerable (shadow only): the limits are ' + (', '.join(kinds) or 'unknown')
                + '; the owner verifies them in the Model file (frequency reports help)'))
    val = core.load_module('config').load(VALIDATION) or {}
    v = val.get(code) or {}
    out.append(('validated', bool(v.get('oem_validated') or v.get('user_validated')),
                ', '.join(k for k in ('oem_validated', 'user_validated') if v.get(k)) or 'not yet'))
    return out


def ready(code: str) -> bool:
    """Every needed check passes: the Model can be supported."""
    ok = {k: v for k, v, _ in check(code)}
    return all(ok.get(k) for k in NEEDED)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('code', nargs='?')
    ap.add_argument('--series')
    ap.add_argument('--all', action='store_true')
    a = ap.parse_args(argv)
    if a.code:
        rows = check(a.code)
        for k, ok, d in rows:
            tag = 'ok  ' if ok else ('info' if k not in NEEDED else 'TODO')
            print(f'{tag} {k:16s} {d}')
        r = all(ok for k, ok, _ in rows if k in NEEDED)
        print(f"\n{a.code}: {'ready' if r else 'not ready'}")
        return 0 if r else 1
    codes = series_codes(a.series) if a.series else sorted(_hc().load_models()) if a.all else None
    if codes is None:
        ap.error('a Model code, --series or --all')
    cols = NEEDED + ('supported now',)
    print('| Model | ' + ' | '.join(cols) + ' | ready |')
    print('|---|' + '---|' * (len(cols) + 1))
    for c in codes:
        ok = {k: v for k, v, _ in check(c)}
        print(f'| {c} | ' + ' | '.join('✅' if ok.get(k) else '—' for k in cols)
              + f" | {'✅' if all(ok.get(k) for k in NEEDED) else '—'} |")
    return 0


if __name__ == '__main__':
    sys.exit(main())
