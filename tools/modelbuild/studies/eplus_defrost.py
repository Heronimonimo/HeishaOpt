"""EnergyPlus's defrost definition against the measured defrosts of the OEM units (owner, 11 Dec 2026).

EnergyPlus (DX heating coils, inherited from DOE-2; on-demand reverse-cycle defrost):
  T_coil = 0.82·T_out − 8.589 (°C),  Δω = max(1e-6, ω_out − ω_sat(T_coil))  (kg/kg),
  defrost time fraction t_frac = 1 / (1 + 0.01446 / Δω)  below T_max (default 5 °C), else 0,
  heat × 0.875·(1 − t_frac), electricity × 0.954·(1 − t_frac) (+ a defrost EIR term that needs a per-unit curve).
Measured, model-free, on 1-minute data per clock hour of space heating (no hot water, no backup heater, compressor
on >= 45 of 60 minutes counting defrost minutes): the defrost time fraction (negative-heat minutes / on minutes),
defrost starts per hour, and the defrost cost: clean episodes' extra electricity beyond delivering the same net heat
at the pre-defrost COP (defrostdiag.unit_diag, kWh per defrost) × all defrost starts, as a share of the electricity.
Compared per air × humidity bin with EnergyPlus's t_frac and penalty, and with the Simple model's frost term
(simple_v9d.power with and without frost) for the given parameter files. Aggregates only (heatpumpmonitor.org, CC BY 4.0).

    python -m tools.modelbuild.studies.eplus_defrost J --units 159,548,607,731 --name X --offline \
        --params tools/modelbuild/studies/simple_params/sva14_ramp3.json,tools/modelbuild/studies/simple_params/sva18_keymark.json
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as S

from .. import oem_data as oem
from ..heaters import heater_minutes
from . import simple_v9d as SV9

DEF_MIN_S = 120          # a defrost lasts at least 2 minutes ...
DEF_MIN_KWH = 0.05       # ... and takes at least 0.05 kWh back from the water

CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache')
T_MAX = 5.0
AIR_BINS = [(-12, -6), (-6, -3), (-3, -1), (-1, 1), (1, 3), (3, 5), (5, 7), (7, 10), (10, 15)]
RH_BINS = [(0, 75), (75, 88), (88, 101)]
EPS = {}


psat = SV9.v9.PH.psat                         # Pa, over water (t >= 0) or ice (models/physics.py)


def w(t: float, rh: float, p: float | None = None) -> float:
    pv = rh * psat(t)
    return SV9.v9.PH.humidity_ratio(pv, SV9.v9.PH.P_ATM if p is None else p)


def eplus_tfrac(t_out: float, rh: float) -> float:
    if t_out > T_MAX:
        return 0.0
    dw = max(1e-6, w(t_out, rh) - w(0.82 * t_out - 8.589, 1.0))
    return 1.0 / (1.0 + 0.01446 / dw)


def load_par(fn: str) -> dict:
    par = json.load(open(fn))['params']
    if isinstance(par.get('cv_range'), list):
        par['cv_range'] = tuple(par['cv_range'])
    return par


def episodes(raw, ts, H, interval=60):
    """Clean defrost episodes (as defrostdiag): 20 steady heating minutes before, 30 recorded after, no heater:
    (air, cost kWh) with cost = electricity during + after − the net heat after / the pre-defrost COP."""
    dhw = lambda r: (r.get('heatpump_dhw') or 0) > 0.01
    out, i = [], 0
    while i < len(ts):
        if (raw[ts[i]].get('heatpump_heat') or 0) >= 0:
            i += 1
            continue
        j = i
        while j < len(ts) and (raw[ts[j]].get('heatpump_heat') or 0) < 0 and ts[j] - ts[i] < 1800:
            j += 1
        back = -sum(raw[ts[k]].get('heatpump_heat') or 0 for k in range(i, j)) * interval / 3.6e6
        t0, t1 = ts[i], ts[j - 1] + interval
        i = j
        if (t1 - t0) < DEF_MIN_S or back < DEF_MIN_KWH:
            continue
        pre = [raw.get(t0 - 60 * k) for k in range(1, 21)]
        aft = [raw.get(t1 + 60 * k) for k in range(30)]
        if any(r is None or (r.get('heatpump_elec') or 0) < 200 or (r.get('heatpump_heat') or 0) <= 0 or dhw(r) for r in pre):
            continue
        if any(r is None or r.get('heatpump_elec') is None or r.get('heatpump_heat') is None or dhw(r) for r in aft):
            continue
        if any((t0 + 60 * k) in H for k in range(-20, int((t1 - t0) / 60) + 30)):
            continue
        cop = sum(r['heatpump_heat'] for r in pre[:15]) / sum(r['heatpump_elec'] for r in pre[:15])
        el = sum(raw[t].get('heatpump_elec') or 0 for t in ts if t0 <= t < t1) / 60000.0 + sum(r['heatpump_elec'] for r in aft) / 60000.0
        q_net = sum(r['heatpump_heat'] for r in aft) / 60000.0 - back
        air = [r.get('wx_T') for r in pre if r.get('wx_T') is not None]
        if air and cop > 0:
            out.append((S.fmean(air), el - q_net / cop))
    return out


def hours(sid: int, interval: int):
    raw = oem.load(oem.fetch(sid, CACHE, interval=interval, offline=True))
    ts = sorted(raw)
    H = heater_minutes(raw, ts)
    EPS[sid] = episodes(raw, ts, H, interval)
    by = {}
    for t in ts:
        by.setdefault(t // 3600, []).append(t)
    out = []
    for h, mins in by.items():
        rs = [raw[t] for t in mins]
        if len(rs) < 55 or any((r.get('heatpump_dhw') or 0) > 0.01 for r in rs) or any(t in H for t in mins):
            continue
        on = [r for r in rs if (r.get('heatpump_elec') or 0) > 200 or (r.get('heatpump_heat') or 0) < 0]
        if len(on) < 45:
            continue
        air = [r.get('wx_T') for r in rs if r.get('wx_T') is not None]
        rh = [r.get('wx_rh') for r in rs if r.get('wx_rh') is not None]
        fl = [r.get('heatpump_flowT') for r in on if r.get('heatpump_flowT') is not None]
        rt = [r.get('heatpump_returnT') for r in on if r.get('heatpump_returnT') is not None]
        if not air or not rh or not fl:
            continue
        dmin = [i for i, r in enumerate(rs) if (r.get('heatpump_heat') or 0) < 0]
        starts = sum(1 for i in dmin if i == 0 or (rs[i - 1].get('heatpump_heat') or 0) >= 0)
        q = sum(max(0.0, r.get('heatpump_heat') or 0) for r in rs) / 60000.0       # kWh (heat delivered, positive part)
        q_back = -sum(min(0.0, r.get('heatpump_heat') or 0) for r in rs) / 60000.0
        el = sum(r.get('heatpump_elec') or 0 for r in rs) / 60000.0
        out.append({'h': h, 'air': S.fmean(air), 'rh': S.fmean(rh) / 100.0, 'flow': S.fmean(fl),
                    'ret': S.fmean(rt) if rt else S.fmean(fl) - 4, 'on': len(on), 'dmin': len(dmin), 'starts': starts,
                    'q': q, 'q_back': q_back, 'el': el})
    return out


def binkey(x):
    a = next((i for i, (lo, hi) in enumerate(AIR_BINS) if lo <= x['air'] < hi), None)
    r = next((i for i, (lo, hi) in enumerate(RH_BINS) if lo <= 100 * x['rh'] < hi), None)
    return None if a is None or r is None else (a, r)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--name', required=True)
    ap.add_argument('--offline', action='store_true')
    ap.add_argument('--params', default='')
    ap.add_argument('--model', default='MDC07J3E5')
    a, _rest = ap.parse_known_args(argv)        # the workflow's common flags (--rows, --outer, ...) are not used
    pars = {os.path.basename(f).replace('.json', ''): load_par(f) for f in filter(None, a.params.split(','))}
    doc = {'study': 'eplus_defrost', 'units': {}, 'pooled': {}}
    pooled = {}
    for sid in [int(u) for u in a.units.split(',')]:
        hs = hours(sid, a.interval)
        eps = EPS.get(sid, [])
        cost_by_air = {}
        for air, c in eps:
            k = next((i for i, (lo, hi) in enumerate(AIR_BINS) if lo <= air < hi), None)
            if k is not None:
                cost_by_air.setdefault(k, []).append(c)
        cost = {k: S.median(v) for k, v in cost_by_air.items() if len(v) >= 5}
        for x in hs:
            x['ep_tf'] = eplus_tfrac(x['air'], x['rh'])
            heat_kw = max(0.3, (x['q'] - x['q_back']) * 60 / max(1, x['on']))
            for name, par in pars.items():
                try:
                    p1 = SV9.power(par, heat_kw, x['air'], x['flow'], x['rh'], 5.0, model=a.model, tret=x['ret'])[0]
                    p0 = SV9.power(par, heat_kw, x['air'], x['flow'], x['rh'], 5.0, model=a.model, tret=x['ret'], nofrost=True)[0]
                    x['m_' + name] = 1.0 - p0 / p1
                except (ValueError, ZeroDivisionError, OverflowError):
                    pass
            k = binkey(x)
            if k is None:
                continue
            x['cost_kwh'] = x['starts'] * cost[k[0]] if k[0] in cost else None
            pooled.setdefault(k, []).append(x)
            doc['units'].setdefault(str(sid), {}).setdefault(f'{k[0]}:{k[1]}', []).append(x)
        doc['units'][str(sid)] = {kk: summarize(v, pars) for kk, v in doc['units'].get(str(sid), {}).items()}
        doc['units'][str(sid)]['_episodes'] = {'n': len(eps), 'median_cost_kwh_by_air': {str(AIR_BINS[k]): round(v, 3) for k, v in cost.items()}}
    doc['pooled'] = {f'{k[0]}:{k[1]}': summarize(v, pars) for k, v in sorted(pooled.items())}
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'), indent=1)
    lines = [f'# {a.name}: EnergyPlus on-demand defrost vs measured (OEM units {a.units}, 1-min, clean heating hours)', '',
             '| air °C | RH % | hours | defrost time meas % | E+ t_frac % | starts/h | penalty meas % | E+ penalty % | '
             + ' | '.join(f'{n} % ' for n in pars) + ' |',
             '|' + '---|' * (8 + len(pars))]
    for k, v in doc['pooled'].items():
        ai, ri = (int(s) for s in k.split(':'))
        lines.append(f"| {AIR_BINS[ai][0]}..{AIR_BINS[ai][1]} | {RH_BINS[ri][0]}..{RH_BINS[ri][1]} | {v['hours']} | {v['tf_meas']} | "
                     f"{v['tf_eplus']} | {v['starts_h']} | {v['pen_meas']} | {v['pen_eplus']} | "
                     + ' | '.join(str(v.get('m_' + n)) for n in pars) + ' |')
    lines += ['', 'penalty meas: median clean-episode cost (kWh, by air band) × defrost starts / electricity. E+ penalty: '
              '1 − (0.875/0.954) on the COP below 5 °C, i.e. the multipliers only (the defrost EIR term not included). '
              'Model columns: 1 − P(no frost)/P (Simple model frost term at the hour\'s mean heat).']
    for sid, u in doc['units'].items():
        lines.append(f"\nunit {sid}: episodes {u.get('_episodes')}")
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines), flush=True)


def summarize(v, pars):
    on = sum(x['on'] for x in v)
    el = sum(x['el'] for x in v)
    cost = [x for x in v if x.get('cost_kwh') is not None]
    el_c = sum(x['el'] for x in cost)
    out = {'hours': len(v),
           'tf_meas': round(100 * sum(x['dmin'] for x in v) / on, 2),
           'tf_eplus': round(100 * S.fmean(x['ep_tf'] for x in v), 2),
           'starts_h': round(sum(x['starts'] for x in v) * 60 / on, 2),
           'pen_meas': round(100 * sum(x['cost_kwh'] for x in cost) / el_c, 1) if el_c > 0 else None,
           'pen_eplus': round(100 * (1 - 0.875 / 0.954), 1) if S.fmean(x['air'] for x in v) <= T_MAX else 0.0}
    for n in pars:
        m = [x['m_' + n] * x['el'] for x in v if ('m_' + n) in x]
        out['m_' + n] = round(100 * sum(m) / el, 1) if m and el > 0 else None
    return out


if __name__ == '__main__':
    main()
