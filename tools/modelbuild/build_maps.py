"""Unit maps (ADR-0009): the validated Cycle model of a Series solved on a fine grid per Model, one file per Model.

Axes (the ranges from the Series / Model files, the steps from tools/modelbuild/config/maps.yaml):
  rh   outdoor humidity %        maps.yaml rh_pct
  lpm  pump flow l/min           Series operating_range.heating.flow_lpm, geometric steps (flow_ratio)
  air  outdoor air °C            Series operating_range.outdoor_c, step air_step_k
  ret  return water °C           operating_range.outlet_c min − return_below_outlet_min_k .. the highest outlet max
  hz   compressor frequency      the limits a Unit uses (limits.resolve: Verified, Proposed or the round's Fitted
                                 maximum): lowest min_hz .. highest max_hz, step hz_step
Values per point: heat to the water (kW) and the Map electricity (kW, ADR-0010): compressor with its inverter, outdoor
fan and the defrosts on average, no Auxiliary load. The header declares the Auxiliary loads the integration adds (the
Electronics, the pump, the Unit heaters: aux_loads.py) and every frequency limit with its origin (limits.header:
verified with its date, proposal with its date and Frequency log, fitted with its round; ADR-0011). The
current limit (the whole unit's input) cuts the Map electricity at the limit less the Electronics.

The file format and the column-end rules are the integration's models/map_file.py (one module for writing and
reading): build_map() solves every column and lets map_file.column() end it. Also an interpolation-error report on
random off-grid points, interpolated by the integration's own MapUnit (what ships). The fit's own options come with
its parameter set (the "opt" of the params file). Writes the maps (<code>-<version>.map.gz) and the run's build
report (<name>.json and <name>_units.md: per map its file, size, hash and interpolation error).

  python -m tools.modelbuild.build_maps J --name MAPS --params tools/modelbuild/studies/params/svp3_j_a.json \
      --models MDC05J3E5,MDC07J3E5,MDC09J3E5 --map-version 2026.12.1
"""
from __future__ import annotations

import argparse
import array
import functools
import hashlib
import json
import math
import multiprocessing as mp
import os
import random
import time

from . import aux_loads as AUX
from . import core
from . import limits as LIM
from .cycle_model import model as M
from .cycle_model import physical as PHYS

_CFG = core.load_module('config')
MF = core.load_module('models.map_file')               # the map format, its column rules and its lookup (the integration's)


def read_yaml(path: str) -> dict:
    """PyYAML where installed, else the integration's subset parser (config.load)."""
    return _CFG.load(path)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
HW = os.path.join(ROOT, 'tools/modelbuild/hw/hardware')
CW = core.load_module('models.physics').CW       # kW per (l/min · K) (physics.yaml)
OUT = 'models'                        # the workflow uploads models/ (and models/*.map.gz)


def frange(lo: float, hi: float, step: float) -> list[float]:
    n = int(math.floor((hi - lo) / step + 1e-9))
    xs = [round(lo + k * step, 3) for k in range(n + 1)]
    if hi - xs[-1] > 1e-6:
        xs.append(round(hi, 3))       # the range's end is always a grid point
    return xs


def grange(lo: float, hi: float, ratio: float) -> list[float]:
    """lo, lo·ratio, lo·ratio², … up to hi (hi always a point): equal steps in 1/flow, i.e. in the water's ΔT."""
    xs, x = [], float(lo)
    while x < hi - 1e-6:
        xs.append(round(x, 2))
        x *= ratio
    if hi - xs[-1] < 0.25 * (xs[-1] - (xs[-2] if len(xs) > 1 else lo)):
        xs.pop()                      # a last step much shorter than the others is merged into the end
    return xs + [round(float(hi), 2)]


def axes_for(model: str, cfg: dict, round_name: str | None = None) -> tuple[dict, dict, dict]:
    mf = read_yaml(os.path.join(HW, 'models', f'{model}.yaml'))
    sf = read_yaml(os.path.join(HW, 'series', f"{mf['series']}.yaml"))
    rng = (sf.get('operating_range') or {}).get('heating') or {}       # the map is the heating map
    oc, wo, fl = rng.get('outdoor_c') or {}, rng.get('outlet_c') or {}, rng.get('flow_lpm') or {}
    if None in (oc.get('min'), oc.get('max'), wo.get('min'), wo.get('max'), fl.get('min'), fl.get('max')):
        raise SystemExit(f"{model}: the Series file's operating_range.heating is incomplete (outdoor_c, outlet_c, flow_lpm "
                         f"min/max): {rng}")
    wmax = wo['max'] if isinstance(wo['max'], (int, float)) else max(r['max'] for r in wo['max'])
    lim = LIM.resolve(model, round_name)['rows']
    lo = min(r['min_hz'] for r in lim if isinstance(r.get('min_hz'), (int, float)))
    hi = max(r['max_hz'] for r in lim if isinstance(r.get('max_hz'), (int, float)))
    rh = cfg['rh_pct']
    ax = {'rh': frange(rh['min'], rh['max'], rh['step']),
          'lpm': grange(fl['min'], fl['max'], cfg['flow_ratio']),
          'air': frange(oc['min'], oc['max'], cfg['air_step_k']),
          'ret': frange(wo['min'] - cfg['return_below_outlet_min_k'], wmax, cfg['return_step_k']),
          'hz': frange(lo, hi, cfg['hz_step'])}
    return ax, mf, rng


# ------------------------------------------------------------------------------------------------ the model
_PAR = None
_COP_CAP = None
_PHYS = None                          # a physical set (cycle_model/physical.py), solved a slab at a time


def _init(params_path: str, cop_cap: float | None = None, model: str | None = None) -> None:
    """This process's solver: the parameter set with the options it was fitted with, the COP cap and the Model's
    Series (refrigerant, displacement, fan)."""
    global _PAR, _COP_CAP, _PHYS
    _COP_CAP, _PHYS = cop_cap, None
    if PHYS.is_physical(params_path):
        _PHYS, _PAR = PHYS.load(params_path), {'dheat': 1}      # its defrosts are heat lost
        return
    _PAR = M.load_params(params_path)
    if abs(_PAR.get('hzs', 1.0) - 1.0) > 1e-9:      # the fitted flow scale was removed (owner, 15 Dec 2026)
        raise SystemExit(f'{params_path}: fitted with hzs {_PAR["hzs"]:.3f}, which the model no longer has: refit it')
    with open(params_path, encoding='utf-8') as f:
        M.OPT.update(json.load(f).get('opt') or {})
    _COP_CAP = cop_cap
    if model:
        M.apply_series(M.series_of([model]))


def point(model: str, hz: float, air: float, ret: float, rh: float, lpm: float) -> tuple[float, float]:
    """(heat kW, Map electricity kW) at a frequency, the air, the return water, humidity % and flow; NaN: none."""
    if _PHYS:
        return PHYS.grid(_PHYS, model, [hz], air, [ret], rh / 100.0, lpm, _COP_CAP)[ret, hz]
    q = max(0.3, hz * 0.13)
    try:
        for _ in range(12):
            tw = ret + q / (CW * lpm)
            p, qq, _te = M.power(_PAR, q, air, tw, rh / 100.0, 5.0, f_fixed=hz, model=model, tret=ret)
            if not (math.isfinite(qq) and qq > 0):
                return math.nan, math.nan
            done = abs(qq - q) < 1e-4
            q = qq
            if done:
                break
        e = p                                     # the Map electricity: no Auxiliary load
        if not (math.isfinite(e) and e > 0):
            return math.nan, math.nan
        if _COP_CAP and q > _COP_CAP * e:         # maps.yaml cop_cap: the heat kept, the electricity raised to
            e = q / _COP_CAP                      # heat / cap (air warmer than the water: the lift goes to 0)
        return q, e
    except (ValueError, ZeroDivisionError, OverflowError):
        return math.nan, math.nan


def build_map(ax: dict, plim: float | None, solve, pmap=map) -> array.array:
    """The map's values: every column of the axes ax (rh, lpm, air, ret, hz; hz fastest) solved by
    solve(hz, air, ret, rh, lpm) -> (heat kW, electricity kW) (NaN: none) and ended by map_file.column() at the
    current limit plim (kW, or None). pmap: map, or a process pool's map (solve then picklable)."""
    slab = functools.partial(_slab, solve=solve, rets=ax['ret'], hzs=ax['hz'], plim=plim)
    slabs = pmap(slab, [(rh, lpm, air) for rh in ax['rh'] for lpm in ax['lpm'] for air in ax['air']])
    return array.array('f', [v for s in slabs for v in s])


def _slab(job, solve, rets, hzs, plim) -> list[float]:
    """All return × Hz columns of one (rh, lpm, air)."""
    rh, lpm, air = job
    out: list[float] = []
    if _PHYS and getattr(solve, 'func', None) is point:           # the whole slab at once
        slab = PHYS.grid(_PHYS, solve.args[0], hzs, air, rets, rh / 100.0, lpm, _COP_CAP)
        solve = lambda hz, _air, ret, _rh, _lpm: slab[ret, hz]
    for ret in rets:
        out += MF.column(hzs, lambda hz: solve(hz, air, ret, rh, lpm), plim)
    return out


# ------------------------------------------------------------------------------------------------ main
def current_limit(mf: dict) -> tuple[float | None, dict]:
    """(kW, header block) of the Model's heating current limit: the Total Running Current Control threshold X (A,
    current_limit_a) × the service manual's kW per A (max_input_kw / max_current_a, the same specification line), all
    from the Model file (owner, 13 Dec 2026; no fitted factor). A value missing: no cut (None) and the block says why."""
    v = lambda k: (mf.get(k) or {}).get('value') if isinstance(mf.get(k), dict) else mf.get(k)
    src = lambda k: (mf.get(k) or {}).get('source') if isinstance(mf.get(k), dict) else None
    x, kw, amp = v('current_limit_a'), v('max_input_kw'), v('max_current_a')
    info = {'current_limit_a': x, 'max_input_kw': kw, 'max_current_a': amp,
            'sources': {k: src(k) for k in ('current_limit_a', 'max_input_kw', 'max_current_a')}}
    if not all(isinstance(t, (int, float)) and t > 0 for t in (x, kw, amp)):
        info['warning'] = 'no current-limit cut: ' + ', '.join(k for k, t in (('current_limit_a', x), ('max_input_kw', kw),
                                                                           ('max_current_a', amp)) if not t) + ' missing'
        return None, info
    info['kw_per_a'] = round(kw / amp, 5)
    return round(x * kw / amp, 4), info


def build(model: str, a, cfg: dict) -> dict:
    """Build one Model's map from the run's arguments a and maps.yaml cfg; write it and return its build-report entry."""
    ax, mf, rng = axes_for(model, cfg, a.round)
    M.apply_series(M.series_of([model]))               # this process too: the interpolation check below runs here
    plim, plim_info = current_limit(mf)
    aux = AUX.header(model)                            # refuses a Model without its Electronics or pump data (ADR-0010)
    plim_map = None if plim is None else round(plim - aux['electronics_kw'], 4)   # the limit on the Map electricity
    if plim is None:
        print(f'{model}: warning: {plim_info["warning"]}', flush=True)
    solve = functools.partial(point, model)
    t0 = time.time()
    if a.workers == 1:
        vals = build_map(ax, plim_map, solve)      # serial (no process pool where semaphores are not allowed)
    else:
        with mp.Pool(a.workers or os.cpu_count(), initializer=_init,
                     initargs=(a.params, cfg.get('cop_cap'), model)) as pool:
            vals = build_map(ax, plim_map, solve, lambda f, xs: pool.map(f, xs, chunksize=8))
    build_s = time.time() - t0
    order = ['rh', 'lpm', 'air', 'ret', 'hz']
    npts = len(vals) // 2
    nan = sum(1 for k in range(0, len(vals), 2) if not math.isfinite(vals[k]))
    cap = cfg.get('cop_cap')
    capped = sum(1 for k in range(0, len(vals), 2) if cap and math.isfinite(vals[k]) and vals[k] >= cap * vals[k + 1] * (1 - 1e-5))
    at_lim = sum(1 for k in range(0, len(vals), 2)
                 if plim_map and math.isfinite(vals[k]) and abs(vals[k + 1] - plim_map) < 1e-5)
    label = (core.load_module('hardware_config').top92_labels(model) or [mf['model']])[0]
    head = {'format': MF.FORMAT, 'name': label, 'model': mf['model'], 'code': model, 'series': mf['series'],
            'map_version': a.map_version, 'built_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'source': {'params': os.path.relpath(a.params, ROOT), 'study': 'physical' if _PHYS else 'simple_v9d',
                       'maps_config_version': cfg.get('version')},
            'order': order, 'axes': ax, 'values': ['heat_kw', 'elec_kw'],
            'elec': ('Map electricity: compressor with inverter + outdoor fan, defrosts on average in the heat; no '
                     'Auxiliary load (the integration adds aux_loads)') if _PAR.get('dheat') else
                    ('Map electricity: compressor with inverter + outdoor fan + defrosts on average; no Auxiliary load '
                     '(the integration adds aux_loads)'),
            'aux_loads': aux, 'column_end': MF.COLUMN_END,
            'defrost': 'included on average' + (': as heat lost (the heat is net of defrosts)' if _PAR.get('dheat') else ''), 'current_limit_kw': plim, 'current_limit_map_kw': plim_map,
            'current_limit': plim_info,
            'cop_cap': cfg.get('cop_cap'), 'cells_cop_capped': capped, 'cells_at_current_limit': at_lim,
            'operating_range': {'heating': {k: {kk: vv for kk, vv in v.items() if kk != 'source'} for k, v in rng.items()}},
            **LIM.header(model, a.round),
            'points': npts, 'nan_points': nan, 'build_s': round(build_s, 1)}
    # the interpolation-error report: random off-grid points against the model itself
    shipped = MF.MapUnit(head, vals)                   # the integration's lookup, its own values (at_return: no aux)
    rnd = random.Random(1)
    errs = {}
    beyond = 0
    lim = head['frequency_limits']
    for _ in range(cfg['check_points']):
        air = rnd.uniform(ax['air'][0], ax['air'][-1])
        hz_hi = max([r['max_hz'] for r in lim if r['outdoor_c'] <= air and isinstance(r.get('max_hz'), (int, float))]
                    or [ax['hz'][-1]])
        pt = dict(rh=rnd.uniform(ax['rh'][0], ax['rh'][-1]), lpm=rnd.uniform(ax['lpm'][0], ax['lpm'][-1]), air=air,
                  ret=rnd.uniform(ax['ret'][0], ax['ret'][-1] - 15), hz=rnd.uniform(ax['hz'][0], hz_hi))
        got = shipped.at_return(pt['hz'], pt['air'], pt['ret'], pt['rh'], pt['lpm'])
        q, e = point(model, pt['hz'], pt['air'], pt['ret'], pt['rh'], pt['lpm'])
        if got is None or not math.isfinite(q) or not (q > 0 and e > 0):
            continue
        if plim_map is not None and e > plim_map:   # above the current limit: the map holds the at-limit values there
            beyond += 1
            continue
        zone = 'frost -8..6' if -8 <= air <= 6 else 'other'
        errs.setdefault(zone, []).append((abs(got[0] / q - 1) * 100, abs(got[1] / e - 1) * 100))
    rep = {}
    for z, v in errs.items():
        hq, he = sorted(x[0] for x in v), sorted(x[1] for x in v)
        pc = lambda s, p: round(s[min(len(s) - 1, int(p * len(s)))], 3)
        rep[z] = {'n': len(v), 'heat_p50': pc(hq, .5), 'heat_p95': pc(hq, .95), 'heat_max': round(hq[-1], 3),
                  'elec_p50': pc(he, .5), 'elec_p95': pc(he, .95), 'elec_max': round(he[-1], 3)}
    head['interpolation_error_pct'] = rep
    head['interpolation_check'] = {'points': cfg['check_points'], 'skipped_above_current_limit': beyond}
    os.makedirs(a.out, exist_ok=True)
    fn = os.path.join(a.out, f"{model}-{a.map_version}.map.gz")
    data = MF.write(head, vals)
    with open(fn, 'wb') as f:
        f.write(data)
    entry = {'name': label, 'model': mf['model'], 'code': model, 'map_version': a.map_version,
             'file': os.path.basename(fn), 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
             'points': npts, 'nan_points': nan, 'interpolation_error_pct': rep}
    print(json.dumps(entry, indent=1), flush=True)
    return entry


# the flags the model-build workflow gives every module (.github/workflows/modelbuild.yml); a map build does not use them
WORKFLOW_FLAGS = {'--units': str, '--interval': str, '--rows': str, '--outer': str, '--seed': str, '--days': str,
                  '--extra': str}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('series', help="the round's Series (the workflow gives every module one; a map build reads each "
                                   "Model's own Series from its Model file)")
    ap.add_argument('--name', required=True, help='the build report: <out>/<name>.json and <name>_units.md')
    ap.add_argument('--params', required=True, help='the parameter set (its "params" and the "opt" it was fitted with)')
    ap.add_argument('--models', required=True)
    ap.add_argument('--map-version', required=True)
    ap.add_argument('--round', default=None, help="the Fit round whose Fitted maxima the limits use (default: the "
                                                  "current round, config/current_round.yaml)")
    ap.add_argument('--maps-config', default=os.path.join(ROOT, 'tools/modelbuild/config/maps.yaml'))
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--workers', type=int, default=0)
    ap.add_argument('--check-points', type=int, default=0, help='override maps.yaml check_points (0: as configured)')
    ap.add_argument('--offline', action='store_true', help='(workflow flag, not used)')
    for k, typ in WORKFLOW_FLAGS.items():
        ap.add_argument(k, type=typ, help='(workflow flag, not used)')
    a = ap.parse_args(argv)
    a.params = os.path.join(ROOT, a.params) if not os.path.isabs(a.params) else a.params
    cfg = read_yaml(a.maps_config)
    if a.check_points:
        cfg['check_points'] = a.check_points
    _init(a.params, cfg.get('cop_cap'))
    report = {'map_version': a.map_version, 'maps': [build(m, a, cfg) for m in a.models.split(',')]}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, f'{a.name}.json'), 'w') as f:
        json.dump(report, f, indent=1)
    with open(os.path.join(a.out, f'{a.name}_units.md'), 'w') as f:
        f.write(f"# Unit maps {a.map_version}\n\n" + '\n'.join(
            f"- {e['name']} ({e['code']}): {e['points']} points ({e['nan_points']} NaN), {e['size'] / 1e6:.1f} MB, "
            f"sha256 {e['sha256'][:12]}…, interpolation error % {json.dumps(e['interpolation_error_pct'])}"
            for e in report['maps']) + '\n')


if __name__ == '__main__':
    main()
