"""Unit maps (ADR-0009): the validated Simple model of a Series solved on a fine grid per Model, one file per Model.

Axes (the ranges from the Series / Model files, the steps from tools/modelbuild/config/maps.yaml):
  rh   outdoor humidity %        maps.yaml rh_pct
  lpm  pump flow l/min           Series operating_range.heating.flow_lpm, geometric steps (flow_ratio)
  air  outdoor air °C            Series operating_range.outdoor_c, step air_step_k
  ret  return water °C           operating_range.outlet_c min − return_below_outlet_min_k .. the highest outlet max
  hz   compressor frequency      the Model's frequency_limits: lowest min_hz .. highest max_hz, step hz_step
Values per point: heat to the water (kW) and the unit's electricity without the pump (compressor with its inverter,
outdoor fan and the electronics, kW; the integration adds the pump at the flow). The header carries the Model's
frequency steps (frequency_max_steps). The
defrosts are in it on average (the model's frost term). A point that does not solve, whose heat does not rise with
the frequency, or whose electricity is above the current limit is NaN (the column ends there).

File: gzip of one JSON header line, then the values as little-endian float32, [heat, elec] per point, the axes in
the header's "order" (the last axis fastest). Also an interpolation-error report on random off-grid points (the
same multilinear interpolation the integration uses).

  python -m tools.modelbuild.studies.build_maps J --name MAPS --params tools/modelbuild/studies/simple_params/sva19_kmA.json \
      --models MDC05J3E5,MDC07J3E5,MDC09J3E5 --opts km_fix --map-version 2026.12.1
"""
from __future__ import annotations

import argparse
import array
import gzip
import hashlib
import json
import math
import multiprocessing as mp
import os
import random
import sys
import time

from . import simple_v9d as M
from .. import core

_CFG = core.load_module('config')


def read_yaml(path: str) -> dict:
    """PyYAML where installed, else the integration's subset parser (config.load)."""
    return _CFG.load(path)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
HW = os.path.join(ROOT, 'tools/modelbuild/hw/hardware')
CW = 4.186 / 60.0                     # kW per (l/min · K)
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


def axes_for(model: str, cfg: dict) -> tuple[dict, dict, dict]:
    mf = read_yaml(os.path.join(HW, 'models', f'{model}.yaml'))
    sf = read_yaml(os.path.join(HW, 'series', f"{mf['series']}.yaml"))
    rng = (sf.get('operating_range') or {}).get('heating') or {}       # the map is the heating map
    oc, wo, fl = rng.get('outdoor_c') or {}, rng.get('outlet_c') or {}, rng.get('flow_lpm') or {}
    if None in (oc.get('min'), oc.get('max'), wo.get('min'), wo.get('max'), fl.get('min'), fl.get('max')):
        raise SystemExit(f"{model}: the Series file's operating_range.heating is incomplete (outdoor_c, outlet_c, flow_lpm "
                         f"min/max): {rng}")
    wmax = wo['max'] if isinstance(wo['max'], (int, float)) else max(r['max'] for r in wo['max'])
    lim = [r for r in mf.get('frequency_limits') or [] if isinstance(r, dict)]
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


def _init(params_path: str, opts: list[str]) -> None:
    global _PAR
    from . import eplus_defrost as E
    _PAR = E.load_par(params_path)
    for o in opts:
        M.OPT[o] = True


def point(model: str, hz: float, air: float, ret: float, rh: float, lpm: float) -> tuple[float, float]:
    """(heat kW, cycle electricity kW) at a frequency, the air, the return water, humidity % and flow; NaN: none."""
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
        e = p                                     # incl. the electronics (electronics_kw); no pump
        return (q, e) if math.isfinite(e) and e > 0 else (math.nan, math.nan)
    except (ValueError, ZeroDivisionError, OverflowError):
        return math.nan, math.nan


def _slab(job):
    """All return × Hz columns of one (rh, lpm, air): flat [heat, elec, ...] with the column rules applied."""
    model, rh, lpm, air, rets, hzs, plim = job
    out = []
    for ret in rets:
        last = 0.0
        stop = False
        for hz in hzs:
            q, e = (math.nan, math.nan) if stop else point(model, hz, air, ret, rh, lpm)
            if math.isfinite(q) and (q <= last + 1e-6 or (plim is not None and e > plim)):
                q = e = math.nan
                stop = True                     # the column ends: heat no longer rises / the current limit
            if math.isfinite(q):
                last = q
            out += [q, e]
    return out


# ------------------------------------------------------------------------------------------------ interpolation
def _seg(xs, x):
    if len(xs) == 1:
        return ((0, 1.0),)
    x = min(xs[-1], max(xs[0], x))
    i = 0
    while i < len(xs) - 2 and x > xs[i + 1]:
        i += 1
    w = (x - xs[i]) / (xs[i + 1] - xs[i])
    return ((i, 1.0 - w), (i + 1, w))


def interp(head: dict, vals, rh, lpm, air, ret, hz):
    """Multilinear in every axis (clamped to the grid); (heat, elec) or None when a corner is NaN."""
    ax = head['axes']
    n = [len(ax[k]) for k in head['order']]
    hq = he = 0.0
    for i0, w0 in _seg(ax['rh'], rh):
        for i1, w1 in _seg(ax['lpm'], lpm):
            for i2, w2 in _seg(ax['air'], air):
                for i3, w3 in _seg(ax['ret'], ret):
                    for i4, w4 in _seg(ax['hz'], hz):
                        w = w0 * w1 * w2 * w3 * w4
                        if not w:
                            continue
                        k = ((((i0 * n[1] + i1) * n[2] + i2) * n[3] + i3) * n[4] + i4) * 2
                        q, e = vals[k], vals[k + 1]
                        if not (math.isfinite(q) and math.isfinite(e)):
                            return None
                        hq, he = hq + w * q, he + w * e
    return hq, he


# ------------------------------------------------------------------------------------------------ main
def electronics_kw(mf: dict) -> float | None:
    """The unit's electronics while running, kW: the Model file's HP KEYMARK standby power P_SB (EN 14825; the controls
    stay on in every mode). The fitted power includes it; the header records the level (ADR-0009). None: not declared."""
    for s in (mf.get('table_points') or {}).get('sources') or []:
        if s.get('kind') == 'keymark' and s.get('p_sb_w') is not None:
            return round(float(s['p_sb_w']) / 1000.0, 4)
    return None


def build(model: str, a, cfg: dict) -> dict:
    ax, mf, rng = axes_for(model, cfg)
    plim = 0.230 * M.current_limit_a(model) * _PAR['pfac'] if _PAR.get('pfac') and M.current_limit_a(model) else None
    jobs = [(model, rh, lpm, air, ax['ret'], ax['hz'], plim) for rh in ax['rh'] for lpm in ax['lpm'] for air in ax['air']]
    t0 = time.time()
    if a.workers == 1:
        slabs = [_slab(j) for j in jobs]           # serial (no process pool where semaphores are not allowed)
    else:
        with mp.Pool(a.workers or os.cpu_count(), initializer=_init, initargs=(a.params, a.opts)) as pool:
            slabs = pool.map(_slab, jobs, chunksize=8)
    vals = array.array('f', [v for s in slabs for v in s])
    build_s = time.time() - t0
    order = ['rh', 'lpm', 'air', 'ret', 'hz']
    npts = len(vals) // 2
    nan = sum(1 for k in range(0, len(vals), 2) if not math.isfinite(vals[k]))
    label = ((mf.get('top92_labels') or {}).get('value') or [mf['model']])[0]
    head = {'format': 1, 'name': label, 'model': mf['model'], 'code': model, 'series': mf['series'],
            'map_version': a.map_version, 'built_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'source': {'params': os.path.relpath(a.params, ROOT), 'opts': a.opts, 'study': 'simple_v9d',
                       'maps_config_version': cfg.get('version')},
            'order': order, 'axes': ax, 'values': ['heat_kw', 'elec_kw'],
            'elec': 'compressor with inverter + outdoor fan + the unit\'s electronics (no pump: the integration adds it)',
            'electronics_kw_included': electronics_kw(mf),
            'defrost': 'included on average', 'current_limit_kw': plim,
            'operating_range': {'heating': {k: {kk: vv for kk, vv in v.items() if kk != 'source'} for k, v in rng.items()}},
            'frequency_limits': [{k: r.get(k) for k in ('outdoor_c', 'min_hz', 'max_hz', 'min_stable_hz')}
                                 for r in mf.get('frequency_limits') or [] if isinstance(r, dict)],
            'frequency_max_steps': [{k: r.get(k) for k in ('up_to_c', 'max_hz')}
                                    for r in mf.get('frequency_max_steps') or [] if isinstance(r, dict)] or None,
            'points': npts, 'nan_points': nan, 'build_s': round(build_s, 1)}
    # the interpolation-error report: random off-grid points against the model itself
    rnd = random.Random(1)
    errs = {}
    lim = head['frequency_limits']
    for _ in range(cfg['check_points']):
        air = rnd.uniform(ax['air'][0], ax['air'][-1])
        hz_hi = max([r['max_hz'] for r in lim if r['outdoor_c'] <= air and isinstance(r.get('max_hz'), (int, float))]
                    or [ax['hz'][-1]])
        pt = dict(rh=rnd.uniform(ax['rh'][0], ax['rh'][-1]), lpm=rnd.uniform(ax['lpm'][0], ax['lpm'][-1]), air=air,
                  ret=rnd.uniform(ax['ret'][0], ax['ret'][-1] - 15), hz=rnd.uniform(ax['hz'][0], hz_hi))
        got = interp(head, vals, **pt)
        q, e = point(model, pt['hz'], pt['air'], pt['ret'], pt['rh'], pt['lpm'])
        if got is None or not math.isfinite(q):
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
    os.makedirs(a.out, exist_ok=True)
    fn = os.path.join(a.out, f"{model}-{a.map_version}.map.gz")
    with gzip.open(fn, 'wb', compresslevel=9) as f:
        f.write(json.dumps(head, separators=(',', ':')).encode() + b'\n')
        if sys.byteorder != 'little':
            vals.byteswap()
        f.write(vals.tobytes())
        if sys.byteorder != 'little':
            vals.byteswap()
    data = open(fn, 'rb').read()
    entry = {'name': label, 'model': mf['model'], 'code': model, 'map_version': a.map_version,
             'file': os.path.basename(fn), 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
             'points': npts, 'nan_points': nan, 'interpolation_error_pct': rep}
    print(json.dumps(entry, indent=1), flush=True)
    return entry


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--name', required=True)
    ap.add_argument('--params', required=True)
    ap.add_argument('--models', required=True)
    ap.add_argument('--opts', default='km_fix', help='simple_v9d OPT switches the fit ran with, comma-separated')
    ap.add_argument('--map-version', required=True)
    ap.add_argument('--maps-config', default=os.path.join(ROOT, 'tools/modelbuild/config/maps.yaml'))
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--workers', type=int, default=0)
    ap.add_argument('--check-points', type=int, default=0, help='override maps.yaml check_points (0: as configured)')
    a, _ = ap.parse_known_args()
    a.opts = [o for o in a.opts.split(',') if o]
    a.params = os.path.join(ROOT, a.params) if not os.path.isabs(a.params) else a.params
    cfg = read_yaml(a.maps_config)
    if a.check_points:
        cfg['check_points'] = a.check_points
    _init(a.params, a.opts)
    manifest = {'map_version': a.map_version, 'maps': [build(m, a, cfg) for m in a.models.split(',')]}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, f'{a.name}.json'), 'w') as f:
        json.dump(manifest, f, indent=1)
    with open(os.path.join(a.out, f'{a.name}_units.md'), 'w') as f:
        f.write(f"# Unit maps {a.map_version}\n\n" + '\n'.join(
            f"- {e['name']} ({e['code']}): {e['points']} points ({e['nan_points']} NaN), {e['size'] / 1e6:.1f} MB, "
            f"sha256 {e['sha256'][:12]}…, interpolation error % {json.dumps(e['interpolation_error_pct'])}"
            for e in manifest['maps']) + '\n')


if __name__ == '__main__':
    main()
