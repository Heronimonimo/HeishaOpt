"""Model-free diagnostics: why do units of the same series differ at the same conditions? On the cached public rows
(Open-Meteo air), per unit:
  matched   measured COP in the same bins (flow temperature 1 K, outdoor 1 K, heat 0.5 kW), as a ratio to --ref;
  carnot    COP / Carnot COP (flow temperature over flow − outdoor) by outdoor temperature and by relative load;
  defrost   defrosts per 10 running hours and the heat lost to them, by outdoor temperature;
  standby   electricity with the compressor off (pump running / not): what the electricity meter includes;
  dT_offset flow − return with the pump running and the compressor off for ≥ 20 min (should be ~0).
Run through ml.py --diag."""
import json
import os
import statistics as S

from . import oem

SIZE_KW = {607: 7, 159: 7, 548: 7, 731: 7, 1554: 5, 15: 5}       # hp_output from the public system list


def _med(v, nd=3):
    return round(S.median(v), nd) if v else None


def main(a, RF) -> None:
    units = [int(u) for u in a.units.split(',')]
    ref = int(a.ref or units[0])
    out = {'kind': 'diagnostics', 'ref': ref, 'units': {}}
    bins = {}
    for sid in units:
        paths = oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline)
        st = [r for r in oem.steady_rows(paths, RF.CW, interval=a.interval) if r.get('wxT') is not None and r['flowT'] - r['wxT'] > 5]
        size = SIZE_KW.get(sid, 7)
        u = {'size_kw': size, 'steady_rows': len(st)}
        b = {}
        for r in st:
            b.setdefault((round(r['flowT']), round(r['wxT']), round(r['q'] * 2) / 2), []).append(r['q'] / r['pel'])
        bins[sid] = {k: S.median(v) for k, v in b.items() if len(v) >= 20}
        car = lambda r: r['q'] / r['pel'] / ((r['flowT'] + 273.15) / (r['flowT'] - r['wxT']))
        by_out, by_load = {}, {}
        for r in st:
            by_out.setdefault(f"{int((r['wxT'] + 20) // 5) * 5 - 20:+d}..{int((r['wxT'] + 20) // 5) * 5 - 15:+d}", []).append(car(r))
            L = r['q'] / size
            by_load.setdefault('<30%' if L < 0.3 else '30-50%' if L < 0.5 else '50-75%' if L < 0.75 else '>75%', []).append(car(r))
        u['carnot_eff'] = _med([car(r) for r in st])
        u['carnot_by_outdoor'] = {k: (_med(v), len(v)) for k, v in sorted(by_out.items()) if len(v) >= 100}
        u['carnot_by_load'] = {k: (_med(v), len(v)) for k, v in sorted(by_load.items()) if len(v) >= 100}
        # COP vs heat delivered at fixed reference conditions (one curve per unit): flow 30-36 °C, outdoor 0-5 °C,
        # and a second window flow 30-36 °C, outdoor 5-10 °C; per 0.5 kW of heat, also per share of the rated size
        for wname, (t_lo, t_hi) in (('out0_5', (0.0, 5.0)), ('out5_10', (5.0, 10.0))):
            cq = {}
            for r in st:
                if 30.0 <= r['flowT'] < 36.0 and t_lo <= r['wxT'] < t_hi:
                    cq.setdefault(round(r['q'] * 2) / 2, []).append(r)
            u[f'cop_vs_heat_{wname}'] = {f'{k:.1f}': {'cop': _med([r['q'] / r['pel'] for r in v], 2),
                                                     'carnot': _med([car(r) for r in v]),
                                                     'flowT': _med([r['flowT'] for r in v], 1), 'out': _med([r['wxT'] for r in v], 1),
                                                     'load': round(k / size, 2), 'n': len(v)}
                                         for k, v in sorted(cq.items()) if len(v) >= 30}
        u['flowT_median'] = _med([r['flowT'] for r in st], 1); u['lpm_median'] = _med([r['lpm'] for r in st], 1)
        u['dT_median'] = _med([r['flowT'] - r['retT'] for r in st], 2)
        # raw rows: defrost, standby, ΔT offset
        raw = oem.load(paths)
        ts = sorted(raw)
        dfr, off_e, pump_e, nopump_e, dto = {}, [], [], [], []
        run_h, in_def, last_on = {}, False, None
        for t in ts:
            r = raw[t]
            P, Q = r.get('heatpump_elec'), r.get('heatpump_heat')
            if P is None or Q is None:
                continue
            T = r.get('wx_T')
            k = None if T is None else ('<-5' if T < -5 else '-5..0' if T < 0 else '0..5' if T < 5 else '5..10' if T < 10 else '>=10')
            dhw = (r.get('heatpump_dhw') or 0) > 0.01
            if P > 200:
                last_on = t
                if k and not dhw:
                    run_h[k] = run_h.get(k, 0.0) + a.interval / 3600
            if k and Q < -50 and not in_def:
                dfr.setdefault(k, [0, 0.0, 0.0])[0] += 1
            in_def = Q < -50
            if k:
                d = dfr.setdefault(k, [0, 0.0, 0.0])
                if Q < 0:
                    d[1] += -Q * a.interval / 3.6e6       # kWh of heat taken back
                elif P > 200 and not dhw:
                    d[2] += Q * a.interval / 3.6e6        # kWh of heat delivered
            fr = r.get('heatpump_flowrate')
            if P < 150 and abs(Q) < 30:
                off_e.append(P)
                (pump_e if (fr or 0) > 3 else nopump_e).append(P)
                fT, rT = r.get('heatpump_flowT'), r.get('heatpump_returnT')
                if (fr or 0) > 3 and fT is not None and rT is not None and last_on is not None and t - last_on >= 1200:
                    dto.append(fT - rT)
        u['defrost'] = {k: {'per_10_run_h': round(10 * v[0] / run_h[k], 2) if run_h.get(k) else None,
                            'heat_lost_pct': round(100 * v[1] / v[2], 2) if v[2] else None, 'run_h': round(run_h.get(k, 0))}
                        for k, v in sorted(dfr.items())}
        u['standby_W'] = {'all_off': _med(off_e, 1), 'pump_on': _med(pump_e, 1), 'pump_off': _med(nopump_e, 1),
                          'n': [len(off_e), len(pump_e), len(nopump_e)]}
        u['dT_offset_K'] = {'median': _med(dto), 'n': len(dto),
                            'p10_p90': [round(sorted(dto)[len(dto) // 10], 3), round(sorted(dto)[9 * len(dto) // 10], 3)] if len(dto) >= 20 else None}
        out['units'][str(sid)] = u
        print(f'unit {sid}:', json.dumps(u), flush=True)
    for sid in units:                                        # matched bins: the unit's COP / the reference's, same conditions
        if sid == ref:
            continue
        common = [k for k in bins[sid] if k in bins[ref]]
        rat = [bins[sid][k] / bins[ref][k] for k in common]
        by_q = {}
        for k, x in zip(common, rat):
            by_q.setdefault('<2kW' if k[2] < 2 else '2-4kW' if k[2] < 4 else '>=4kW', []).append(x)
        m = {'bins': len(common), 'cop_ratio_median': _med(rat), 'p25_p75': [round(sorted(rat)[len(rat) // 4], 3), round(sorted(rat)[3 * len(rat) // 4], 3)] if len(rat) >= 8 else None,
             'by_heat': {k: (_med(v), len(v)) for k, v in sorted(by_q.items())}}
        out['units'][str(sid)]['matched_vs_ref'] = m
        print(f'matched {sid} vs {ref}:', json.dumps(m), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    print('saved', a.name)
