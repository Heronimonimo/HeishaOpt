"""What a Model still needs before its Unit map can be built and shipped: one checklist per Model, from the files only.

    python -m tools.modelbuild.check_model MDC05J3E5      one Model: every check with what to do when it fails;
                                                          exit 0 when it is ready (build + ship), else 1
    python -m tools.modelbuild.check_model --series J     every Model of a Series as a table
    python -m tools.modelbuild.check_model --all          every Model file
    python -m tools.modelbuild.check_model MDC05J3E5 --round NAME
                                                          the fit round to write for it (new Series or one Model
                                                          added to a fitted Series: --base), as YAML

Build (build_maps.py can solve the map):
  model file       tools/modelbuild/hw/hardware/models/<code>.yaml
  valid            hardware_config.validate() reports nothing for the Model or its Series file
  operating range  the Series file's operating_range.heating: outdoor_c, outlet_c, flow_lpm (min and max)
  frequency range  a minimum and a maximum frequency a Unit uses (limits.resolve: Verified in the Model file, a
                   Proposal in the Frequency log, or the current round's Fitted maximum): the map's frequency axis
  table points     Panasonic and/or HP KEYMARK points (hw/data/panasonic, hw/data/keymark; ADR-0011)
  fitted           the current Fit round's set of the Model's Series includes it (config/current_round.yaml,
                   rounds/<ROUND>/round.yaml; ADR-0011)
Ship (map_manifest.py puts it in the integration's manifest, so HeishaOpt steers it):
  max frequency    map_manifest.has_frequency_limits: frequency_max_steps, or max_hz at 3 grid points or more
  HeishaMon name   heishamon_models.yaml (outdoor_code / same_as, or aliases)
Information only: the standby power (KEYMARK P_SB: the electronics in the values), already supported, verified
limits (Steerable: the minimum and maximum verified at every grid point, ADR-0011), validated."""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

from . import core
from .map_manifest import OUT as MANIFEST, VALIDATION

HERE = os.path.dirname(os.path.abspath(__file__))
PARAMS = os.path.join(HERE, 'studies', 'params')       # the parameter sets of studies (before ADR-0011)
ROUNDS = os.path.join(HERE, 'studies', 'rounds')
TEMPLATES = os.path.join(HERE, 'config', 'round_templates')
BUILD = ('model file', 'valid', 'operating range', 'frequency range', 'table points', 'fitted')
SHIP = ('max frequency', 'HeishaMon name')


def _hc():
    return core.load_module('hardware_config')


def series_codes(series: str) -> list[str]:
    """The Model codes of a Series (its Model files)."""
    return sorted(c for c, m in _hc().load_models().items() if m.get('series') == series)


def current_set(series: str) -> str | None:
    """The Series' parameter set in the current Fit round (ADR-0011), relative to the repository; None without."""
    return _cur().series_set(series)


def _cur():
    from . import current
    return current


def _set_models(rel: str) -> list[str]:
    with open(os.path.join(HERE, '..', '..', rel), encoding='utf-8') as f:
        return list(json.load(f).get('models') or [])


def fitted_set(code: str, series: str) -> str | None:
    """The current Fit round's parameter set that fitted this Model; None when the round does not cover it."""
    return _cur().model_set(code)


def fitted_codes() -> dict[str, str]:
    """Model code → the study parameter file (studies/params/*.json) whose fit included it."""
    out = {}
    for fn in sorted(glob.glob(os.path.join(PARAMS, '*.json'))):
        with open(fn, encoding='utf-8') as f:
            for c in json.load(f).get('models') or []:
                out.setdefault(c, os.path.relpath(fn, os.path.join(HERE, '..', '..')))
    return out


def _rel(path: str) -> str:
    return os.path.relpath(path, os.path.join(HERE, '..', '..')).replace(os.sep, '/')


def series_base(series: str, exclude: str | None = None) -> str | None:
    """The parameter set a new Model of this Series is added to (--base): the Series' set in the current Fit round when it
    covers Models of the Series other than `exclude`; else a studies/params file whose fit covered Models of the Series
    (other than `exclude`). Preferred: the one a map round builds from, then the one covering the most Models, then the
    name."""
    codes = set(series_codes(series)) - {exclude}
    cur = current_set(series)
    if cur and set(_set_models(cur)) & codes:
        return cur
    used = set()
    for fn in glob.glob(os.path.join(ROUNDS, '*.yaml')):
        r = core.load_module('config').load(fn) or {}
        used |= {str(j.get('params')) for j in [r] + list(r.get('jobs') or []) if isinstance(j, dict) and j.get('params')}
    best = None
    for fn in sorted(glob.glob(os.path.join(PARAMS, '*.json'))):
        with open(fn, encoding='utf-8') as f:
            ms = set(json.load(f).get('models') or [])
        if not ms or not ms <= codes | ({exclude} - {None}) or not ms & codes:
            continue
        key = (_rel(fn) in used, len(ms & codes))
        if best is None or key > best[0]:
            best = (key, fn)
    return _rel(best[1]) if best else None


def _study_of(base: str) -> str:
    """A Fit round's set (rounds/<R>/params/<SERIES>.json) → the study set it was taken from (its round.yaml "from"),
    whose round file holds the flags; any other path unchanged."""
    parts = base.replace(os.sep, '/').split('/')
    if 'rounds' in parts and parts[-2:-1] == ['params']:
        rnd = parts[parts.index('rounds') + 1]
        for e in _cur().round_doc(rnd).get('sets') or []:
            if e.get('params') == 'params/' + parts[-1] and e.get('from'):
                return e['from']
    return base


def _base_flags(base: str) -> str:
    """The fit flags of the round job that made a parameter set (params/<round>_<variant>.json ← rounds/<ROUND>.yaml job
    <ROUND>-<variant>), without --models / --fan-tie*; '' when not found."""
    base = _study_of(base)
    stem = os.path.basename(base)[:-5]
    rnd, _, var = stem.partition('_')
    fn = os.path.join(ROUNDS, rnd.upper() + '.yaml')
    if not os.path.exists(fn):
        return ''
    for j in (core.load_module('config').load(fn) or {}).get('jobs') or []:
        if j.get('name') == f'{rnd.upper()}-{var}':
            t, out, skip = j.get('flags', '').split(), [], 0
            for x in t:
                if skip:
                    skip -= 1
                elif x in ('--models', '--fan-tie', '--fan-tie-models', '--base'):
                    skip = 1
                else:
                    out.append(x)
            return ' '.join(out)
    return ''


def fit_plan(code: str, name: str = 'ROUND') -> tuple[str, str]:
    """(case, round YAML) for fitting this Model: 'new Series' (no fitted set of its Series yet: the Series' first fit,
    every Model of the Series with table points) or 'add Model' (--base the Series' set: only this Model's own
    parameters fitted)."""
    HC = _hc()
    models = HC.load_models()
    m = models.get(code) or {}
    sid = m.get('series')
    base = series_base(sid, exclude=code)
    unit = _unit(sid, code)
    with_pts = [c for c in series_codes(sid) if ((models[c].get('table_points') or {}).get('points'))]
    if base is None:
        order = with_pts + ([code] if code not in with_pts else [])   # the first: the reference Model
        txt = open(os.path.join(TEMPLATES, 'new_series.yaml'), encoding='utf-8').read()
        case = 'new Series'
        rep = {'MODELS': ','.join(order)}
    else:
        with open(os.path.join(HERE, '..', '..', base), encoding='utf-8') as f:
            bm = json.load(f)['models']
        flags = _base_flags(base) or ('--fan-slope 0 --b 3 --split 0.5 --w-datasheet 5 --skip-low-maxhz --pin-min-above 1.9 '
                                      '--pin-plaus 1.3 --cv-range 0.02,0.05 --dedupe --sc-mode ret --pin-max below '
                                      '--max-steps file --iter 4000 --starts 3 --defrost-form ramp --fix fw=3 --sources keymark')
        if '--model-fan' not in flags.split():
            flags += ' --model-fan'
        txt = open(os.path.join(TEMPLATES, 'add_model.yaml'), encoding='utf-8').read()
        case = 'add Model'
        rep = {'MODELS': ','.join([c for c in bm if c != code] + [code]), 'BASE': base, 'FLAGS': flags, 'MODEL': code}
    rep.update({'ROUND': name, 'SERIES': str(sid), 'units: [0]': f'units: [{unit or 0}]'})
    lines = txt.splitlines()
    while lines and lines[0].startswith('#'):        # the template's own comment: see config/round_templates
        lines.pop(0)
    head = (f'# Round {name}: the first Cycle-model fit of the Series {sid} (template config/round_templates/new_series.yaml).'
            if case == 'new Series' else
            f'# Round {name}: {code} added to the Series {sid} on {base} (template config/round_templates/add_model.yaml).')
    body = head + '\n' + '\n'.join(lines)
    for k in sorted(rep, key=len, reverse=True):      # longest first: MODELS before MODEL
        body = body.replace(k, rep[k])
    return case, body + '\n'


def _unit(series: str, code: str) -> int:
    """A public unit of the Series for the round's data job (the fit itself reads none): one of this Model if any."""
    from .registry import for_label
    try:
        use = for_label(series)[0]
    except (OSError, KeyError, ValueError):
        return 0
    mine = sorted(u for u, mdl in use.items() if code in str(mdl))
    return (mine or sorted(use) or [0])[0]


def _heishamon_names(code: str, m: dict) -> list[str]:
    HC, cfg = _hc(), core.load_module('config')
    hm = [h for h in cfg.load(os.path.join(HC.DIR, 'heishamon_models.yaml')).get('models') or [] if isinstance(h, dict)]
    names = [h.get('top92_label') or h.get('outdoor_code') for h in hm
             if code in (h.get('outdoor_code'), h.get('same_as'))]
    return names + HC.aliases().get(code, [])


def vol_eff(params_file: str, series: str) -> dict | None:
    """The fitted set's volumetric efficiency against the reference map of its refrigerant (cycle_model.model.VOL_EFF_CHECK;
    a check, not fit data), or None (no reference for the refrigerant, or the set does not load)."""
    try:
        from .cycle_model import model as SM
        SM.apply_series(series)
        return SM.vol_eff_check(SM.load_params(os.path.join(HERE, '..', '..', params_file)))
    except Exception:                                # information only: never blocks a check
        return None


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
    from . import limits as LIM
    res = LIM.resolve(code)
    lo = [r['min_hz'] for r in res['rows'] if isinstance(r.get('min_hz'), (int, float))]
    hi = [r['max_hz'] for r in res['rows'] if isinstance(r.get('max_hz'), (int, float))]
    out.append(('frequency range', bool(lo and hi), f'{min(lo):g}–{max(hi):g} Hz' if lo and hi else
                f'add a Proposal with min_hz and max_hz to frequency_log/{sid}.yaml (service manual / HeishaMon logs), '
                'or fit the maximum'))
    pts = (m.get('table_points') or {}).get('points') or []
    kinds = sorted({x.get('kind') for x in (m.get('table_points') or {}).get('sources') or []})
    out.append(('table points', bool(pts), f'{len(pts)} points ({", ".join(kinds)})' if pts else
                'add its Panasonic table (tools/extract_*_tables.py → hw/data/panasonic) or its KEYMARK subtype (hw/data/keymark/subtypes.yaml + the CSV)'))
    fit = fitted_set(code, sid)
    if fit:
        out.append(('fitted', True, fit))
    else:
        case = 'add Model' if series_base(sid, exclude=code) else 'new Series'
        out.append(('fitted', False, f'{case}: write the round with python -m tools.modelbuild.check_model {code} '
                                     f'--round NAME (README: How to add a ' + ('Model' if case == 'add Model' else 'Series') + ')'))
    if fit:
        vc = vol_eff(fit, sid)
        if vc is not None:
            out.append(('volumetric efficiency', vc['in_band'],
                        f"{fit}: {vc['model']} at pressure ratio {vc['ratio']} vs {vc['map']} ({vc['source']})"))
    if fit:
        try:
            with open(os.path.join(HERE, '..', '..', fit), encoding='utf-8') as f:
                cs = json.load(f).get('climate_scores')
        except (OSError, ValueError):
            cs = None
        out.append(('climate-weighted table score', True,
                    f"{fit}: EN 14825 {cs['climate']} MAPE/bias hours {cs['hours'][code]['mape']}/{cs['hours'][code]['bias']}, "
                    f"energy {cs['energy'][code]['mape']}/{cs['energy'][code]['bias']} %" if cs and code in cs['hours'] else
                    f'{fit}: not stored (python -m tools.modelbuild.cycle_model.model SERIES --score-only {fit})'))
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
                'not declared: the fit refuses the Model (ADR-0010)'))
    with open(MANIFEST, encoding='utf-8') as f:
        ship = {e['code']: e for e in json.load(f).get('maps') or []}
    e = ship.get(code)
    out.append(('supported now', bool(e), f"map {e['map']['version']}" if e else 'not in maps/manifest.json yet'))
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
    """Every build and ship check passes: the Model's map can be built and shipped."""
    ok = {k: v for k, v, _ in check(code)}
    return all(ok.get(k) for k in BUILD + SHIP)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('code', nargs='?')
    ap.add_argument('--series')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--round', metavar='NAME', help='with a code: print the fit round to write (studies/rounds/NAME.yaml)')
    a = ap.parse_args(argv)
    if a.code and a.round:
        case, body = fit_plan(a.code, a.round)
        print(f'# {a.code}: {case} -> tools/modelbuild/studies/rounds/{a.round}.yaml\n' + body, end='')
        return 0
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
