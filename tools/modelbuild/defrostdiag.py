"""Defrosts on 1-minute data, model-free, per unit: what one defrost costs and whether the backup heater takes part.

Per clean defrost episode (negative heat >= 2 min and >= 0.05 kWh, ml_power) with 20 steady heating minutes before it:
  pre      the 15 minutes before (electricity kW, heat kW, COP)
  during   the defrost minutes: electricity, heat taken back
  after    AFTER_MIN minutes from the defrost's end
  cost     extra electricity over defrost + after beyond delivering the same NET heat at the pre-defrost COP:
           E_el − Q_net / COP_pre  (kWh), i.e. what the defrost costs the plan
The backup heater (a COP-1 element) shows up as electricity and heat stepping up TOGETHER: a rise of >= HEATER_STEP_KW
in electricity within 2 minutes with the heat rising by 0.6-1.4x as much; it is on until a matching step down (or the
electricity falls back). Heater minutes are counted in every heating minute (not only after defrosts), so its use is
also visible elsewhere (cold mornings). Aggregates only.

    python -m tools.modelbuild.defrostdiag J --units 607,159 --interval 60 --name X --offline [--plan-from 2025-11-01 --plan-days 150]
"""
from __future__ import annotations

import argparse
import datetime as D
import json
import os
import statistics as S

from . import ml_power, oem

AFTER_MIN = 30
CLEAN_FROM, CLEAN_TO = 30, 45     # min after the defrost's end: the clean-coil reference (recovered, before new ice)
MAX_DRIFT_K = 2.0                 # the ice penalty only over intervals whose flow temperature and air moved <= this
PRE_MIN = 15
HEATER_STEP_KW = 1.5


def _q(v, x):
    v = sorted(v)
    return round(v[min(len(v) - 1, int(x * len(v)))], 3) if v else None


def heater_minutes(raw: dict, ts: list) -> dict:
    """{t: heater kW} for the minutes the backup heater is judged on (COP-1 step up ... step down)."""
    on, level, start_el = {}, 0.0, 0.0
    for i in range(2, len(ts)):
        t, a = ts[i], ts[i - 2]
        if t - a != 120:
            level = 0.0
            continue
        r, r0 = raw[t], raw[a]
        e, e0, q, q0 = r.get('heatpump_elec'), r0.get('heatpump_elec'), r.get('heatpump_heat'), r0.get('heatpump_heat')
        if None in (e, e0, q, q0):
            level = 0.0
            continue
        de, dq = (e - e0) / 1000, (q - q0) / 1000
        if level == 0.0 and de >= HEATER_STEP_KW and 0.6 * de <= dq <= 1.4 * de:
            level, start_el = de, e0 / 1000
        elif level > 0.0 and (de <= -0.6 * level and dq <= -0.4 * level or e / 1000 < start_el + 0.5 * level):
            level = 0.0
        if level > 0.0:
            on[t] = level
    return on


def _bin(r: dict):
    """(air band, humidity band) of a minute from the weather archive, or None."""
    t, h = r.get('wx_T'), r.get('wx_rh')
    if t is None:
        return None
    a = '<-6' if t < -6 else '>=10' if t >= 10 else f'{int((t + 6) // 2) * 2 - 6}..{int((t + 6) // 2) * 2 - 4}'
    return a, ('na' if h is None else '<80' if h < 80 else '80-90' if h < 90 else '>=90')


def unit_diag(sid: int, cache: str, interval: int, ta: float, tb: float) -> dict:
    raw = {t: r for t, r in oem.load(oem.fetch(sid, cache, interval=interval, offline=True)).items() if ta <= t < tb}
    ts = sorted(raw)
    if not ts:
        return {'minutes': 0}
    H = heater_minutes(raw, ts)
    dhw = lambda r: (r.get('heatpump_dhw') or 0) > 0.01
    heat_min = [t for t in ts if (raw[t].get('heatpump_elec') or 0) > 200 and not dhw(raw[t])]
    h_heat = [t for t in heat_min if t in H]
    h_dhw = [t for t in ts if t in H and dhw(raw[t])]
    # defrost episodes
    eps, i = [], 0
    while i < len(ts):
        if (raw[ts[i]].get('heatpump_heat') or 0) < 0:
            j = i
            while j < len(ts) and (raw[ts[j]].get('heatpump_heat') or 0) < 0 and ts[j] - ts[i] < 1800 and ts[j] - ts[j - 1 if j > i else j] <= interval:
                j += 1
            e = -sum(raw[ts[k]].get('heatpump_heat') or 0 for k in range(i, j)) * interval / 3.6e6
            if (j - i) * interval >= ml_power.DEF_MIN_S and e >= ml_power.DEF_MIN_KWH:
                eps.append((i, j, e))
            i = j
        else:
            i += 1
    rows = []
    for i, j, back in eps:
        t0, t1 = ts[i], ts[j - 1] + interval
        pre = [raw.get(t0 - 60 * k) for k in range(1, PRE_MIN + 1)]
        pre20 = [raw.get(t0 - 60 * k) for k in range(1, 21)]
        if any(r is None or (r.get('heatpump_elec') or 0) < 200 or (r.get('heatpump_heat') or 0) <= 0 or dhw(r) for r in pre20):
            continue
        aft = [raw.get(t1 + 60 * k) for k in range(AFTER_MIN)]
        if any(r is None or r.get('heatpump_elec') is None or r.get('heatpump_heat') is None or dhw(r) for r in aft):
            continue
        dur = [raw[ts[k]] for k in range(i, j)]
        pe, pq = S.fmean(r['heatpump_elec'] for r in pre) / 1000, S.fmean(r['heatpump_heat'] for r in pre) / 1000
        cop = pq / pe
        el_d = sum(r.get('heatpump_elec') or 0 for r in dur) * interval / 3.6e6
        el_a = sum(r['heatpump_elec'] for r in aft) * interval / 3.6e6
        q_a = sum(r['heatpump_heat'] for r in aft) * interval / 3.6e6
        q_net = q_a - back
        hk = []                                         # heater kW per minute after the defrost: the step test, or
        for k, r in enumerate(aft):                     # against the pre-defrost baseline (the heater often starts as
            de = r['heatpump_elec'] / 1000 - pe         # the defrost ends, when the heat jumps up from negative anyway)
            dq = r['heatpump_heat'] / 1000 - pq
            base = de if de >= HEATER_STEP_KW and 0.6 * de <= dq <= 1.6 * de else 0.0
            hk.append(max(H.get(t1 + 60 * k, 0.0), base))
        # during the defrost the heat is negative (no COP-1 step to see): the heater shows as electricity well above the
        # compressor's own draw (the pre-defrost level); per minute the excess over pre + 0.3 kW when >= HEATER_STEP_KW
        hd = [max(H.get(ts[k], 0.0), (lambda x: x if x >= HEATER_STEP_KW else 0.0)((raw[ts[k]].get('heatpump_elec') or 0) / 1000 - pe - 0.3))
              for k in range(i, j)]
        hk += hd
        heater = sum(1 for x in hk if x > 0)
        heater_kwh = sum(hk) / 60
        cl = [raw.get(t1 + 60 * k) for k in range(CLEAN_FROM, CLEAN_TO)]
        cop_clean = flow_ref = air_ref = None
        if all(r is not None and (r.get('heatpump_elec') or 0) > 200 and (r.get('heatpump_heat') or 0) > 0 and not dhw(r)
               and (t1 + 60 * k) not in H for k, r in zip(range(CLEAN_FROM, CLEAN_TO), cl)):
            cop_clean = sum(r['heatpump_heat'] for r in cl) / sum(r['heatpump_elec'] for r in cl)
            fl = [r.get('heatpump_flowT') for r in cl if r.get('heatpump_flowT') is not None]
            ar = [r.get('wx_T') for r in cl if r.get('wx_T') is not None]
            flow_ref, air_ref = (S.fmean(fl) if fl else None), (S.fmean(ar) if ar else None)
        off_after = sum(1 for r in aft if r['heatpump_elec'] < 200)
        air = [r.get('wx_T') for r in pre if r.get('wx_T') is not None]
        rows.append({'heater_during_min': sum(1 for x in hd if x > 0), 'el_d_kw': el_d * 60 / max(1, (j - i) * interval / 60),
                     'min': (j - i) * interval / 60, 'back': back, 'el_d': el_d, 'el_a': el_a, 'q_a': q_a,
                     'cost': el_d + el_a - q_net / cop, 'cop': cop, 'pre_el': pe, 'heater_min': heater, 'heater_kwh': heater_kwh,
                     'off_after': off_after, 'air': S.fmean(air) if air else None,
                     'recover_min': next((k for k, r in enumerate(aft) if r['heatpump_heat'] / 1000 >= 0.9 * pq), None),
                     'cost_clean': (el_d + el_a - q_net / cop_clean) if cop_clean else None,
                     'cop_drop_pct': (100 * (cop / cop_clean - 1)) if cop_clean else None,
                     't0': t0, 't1': t1, 'cop_clean': cop_clean, 'flow_ref': flow_ref, 'air_ref': air_ref, 'ice_kwh': None})
    # the ice penalty of the interval before each defrost: from the previous defrost's clean reference to this defrost,
    # running throughout (no stop, hot water or heater), electricity beyond delivering the same heat at the clean COP
    for a_, b_ in zip(rows, rows[1:]):
        if not a_['cop_clean'] or b_['t0'] - a_['t1'] > 6 * 3600:
            continue
        mins = [raw.get(t) for t in range(int(a_['t1'] + 60 * CLEAN_TO), int(b_['t0']), 60)]
        if not mins or any(r is None or (r.get('heatpump_elec') or 0) < 200 or (r.get('heatpump_heat') or 0) <= 0 or dhw(r) for r in mins):
            continue
        if any(t in H for t in range(int(a_['t1'] + 60 * CLEAN_TO), int(b_['t0']), 60)):
            continue
        last = mins[-15:]
        fl = [r.get('heatpump_flowT') for r in last if r.get('heatpump_flowT') is not None]
        ar = [r.get('wx_T') for r in last if r.get('wx_T') is not None]
        if a_['flow_ref'] is None or not fl or abs(S.fmean(fl) - a_['flow_ref']) > MAX_DRIFT_K or \
                (a_['air_ref'] is not None and ar and abs(S.fmean(ar) - a_['air_ref']) > MAX_DRIFT_K):
            continue
        b_['ice_kwh'] = sum(r['heatpump_elec'] - r['heatpump_heat'] / a_['cop_clean'] for r in mins) / 6e4
        b_['interval_min'] = len(mins) + CLEAN_TO
        b_['cycle_kwh'] = b_['ice_kwh'] + b_['cost_clean'] if b_['cost_clean'] is not None else None

    def summ(rr):
        if not rr:
            return {'n': 0}
        g = lambda k: [r[k] for r in rr if r[k] is not None]
        return {'n': len(rr), 'min_p50': _q(g('min'), .5), 'back_kwh_p50': _q(g('back'), .5), 'el_during_kwh_p50': _q(g('el_d'), .5),
                'cost_kwh_p25': _q(g('cost'), .25), 'cost_kwh_p50': _q(g('cost'), .5), 'cost_kwh_p75': _q(g('cost'), .75),
                'cost_kwh_mean': round(S.fmean(g('cost')), 3), 'pre_el_kw_p50': _q(g('pre_el'), .5), 'pre_cop_p50': _q(g('cop'), .5),
                'recover_min_p50': _q(g('recover_min'), .5), 'stopped_after_share': round(sum(1 for r in rr if r['off_after'] > 2) / len(rr), 2),
                'heater_kwh_mean': round(S.fmean(g('heater_kwh')), 3), 'el_during_kw_p50': _q(g('el_d_kw'), .5),
                'heater_during_share': round(sum(1 for r in rr if r['heater_during_min'] >= 1) / len(rr), 3),
                'cost_clean_kwh_p25': _q(g('cost_clean'), .25), 'cost_clean_kwh_p50': _q(g('cost_clean'), .5), 'cost_clean_kwh_p75': _q(g('cost_clean'), .75),
                'cop_pre_vs_clean_pct_p50': _q(g('cop_drop_pct'), .5),
                'ice_penalty': {'n': len(g('ice_kwh')), 'kwh_p25': _q(g('ice_kwh'), .25), 'kwh_p50': _q(g('ice_kwh'), .5), 'kwh_p75': _q(g('ice_kwh'), .75),
                                'interval_min_p50': _q([r['interval_min'] for r in rr if r.get('interval_min')], .5),
                                'cycle_kwh_p50': _q([r['cycle_kwh'] for r in rr if r.get('cycle_kwh') is not None], .5)}}
    # defrost mode 2 (T-CAP: hot-gas bypass, the water pump stopped, no heat from the water, up to 30 min): compressor
    # on with no flow and ~no heat for >= 3 minutes inside a heating run (not visible as negative heat)
    m2, m2_t, k = [], [], 0
    while k < len(ts):
        r = raw[ts[k]]
        if (r.get('heatpump_elec') or 0) > 300 and r.get('heatpump_flowrate') is not None and r['heatpump_flowrate'] < 2 \
                and abs(r.get('heatpump_heat') or 0) < 200 and not dhw(r):
            k2 = k
            while k2 < len(ts) and ts[k2] - ts[k] < 3600 and (raw[ts[k2]].get('heatpump_elec') or 0) > 300 \
                    and (raw[ts[k2]].get('heatpump_flowrate') if raw[ts[k2]].get('heatpump_flowrate') is not None else 99) < 2:
                k2 += 1
            if (k2 - k) * interval >= 180:
                m2_t.append(ts[k])
                m2.append(((k2 - k) * interval / 60, sum(raw[ts[x]].get('heatpump_elec') or 0 for x in range(k, k2)) * interval / 3.6e6))
            k = k2 + 1
        else:
            k += 1
    # defrost frequency: defrosts (negative-heat episodes and mode-2 episodes) per heating hour by air and humidity band,
    # the hazard the plan needs (how many defrosts an hour of running at this weather brings)
    run_b, dfr_b, m2_b = {}, {}, {}
    for t in heat_min:
        b = _bin(raw[t])
        if b:
            run_b[b] = run_b.get(b, 0) + interval / 3600
    for i, _j, _e in eps:
        b = _bin(raw[ts[i]])
        if b:
            dfr_b[b] = dfr_b.get(b, 0) + 1
    for t0m in m2_t:
        b = _bin(raw[t0m])
        if b:
            m2_b[b] = m2_b.get(b, 0) + 1
    freq = {}
    for (ab, hb), hrs in sorted(run_b.items()):
        if hrs >= 5:
            freq.setdefault(ab, {})[hb] = {'run_h': round(hrs, 1), 'per_h': round(dfr_b.get((ab, hb), 0) / hrs, 3),
                                           'mode2_per_h': round(m2_b.get((ab, hb), 0) / hrs, 3)}
    with_h = [r for r in rows if r['heater_min'] >= 2]
    no_h = [r for r in rows if r['heater_min'] < 2]
    clean = [r for r in no_h if r['off_after'] <= 2]
    by_air = {}
    for r in clean:
        if r['air'] is None:
            continue
        b = '<-3' if r['air'] < -3 else '-3-0' if r['air'] < 0 else '0-3' if r['air'] < 3 else '>=3'
        by_air.setdefault(b, []).append(r['cost_clean'] if r['cost_clean'] is not None else r['cost'])
    heater_kw = [H[t] for t in h_heat]
    return {'mode2_no_flow_episodes': {'n': len(m2), 'min_p50': _q([x[0] for x in m2], .5), 'el_kwh_p50': _q([x[1] for x in m2], .5)},
            'defrost_per_run_h': freq,
            'minutes': len(ts), 'heating_min': len(heat_min), 'defrost_episodes': len(eps), 'usable': len(rows),
            'heater': {'heating_min': len(h_heat), 'share_of_heating': round(len(h_heat) / max(1, len(heat_min)), 4),
                       'kwh_in_heating': round(sum(heater_kw) / 60, 1), 'step_kw_p50': _q(heater_kw, .5), 'dhw_min': len(h_dhw),
                       'defrosts_with_heater_share': round(len(with_h) / max(1, len(rows)), 3)},
            'all': summ(rows), 'with_heater': summ(with_h), 'no_heater': summ(no_h), 'no_heater_no_stop': summ(clean),
            'no_heater_no_stop_cost_by_air': {k: {'n': len(v), 'p50': _q(v, .5)} for k, v in sorted(by_air.items())}}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    ap.add_argument('--plan-from', default='2024-11-01')
    ap.add_argument('--plan-days', type=int, default=800)
    a, _ = ap.parse_known_args(argv)
    ta = D.datetime.fromisoformat(a.plan_from).replace(tzinfo=D.timezone.utc).timestamp()
    tb = ta + a.plan_days * 86400
    doc = {'what': 'defrost cost and backup heater (model-free, 1-minute)', 'after_min': AFTER_MIN, 'units': {}}
    for u in (int(x) for x in a.units.split(',') if x):
        try:
            r = unit_diag(u, a.cache, a.interval, ta, tb)
        except Exception as e:
            r = {'error': repr(e)}
        doc['units'][str(u)] = r
        print(f'defrostdiag {u}: ' + json.dumps(r), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)


if __name__ == '__main__':
    main()
