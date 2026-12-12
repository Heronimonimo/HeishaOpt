"""Backup heaters and other electric loads in the public monitoring data (heatpumpmonitor.org), model-free, any interval.

Two kinds of episode, both found from a STEEP change, compared over LAG_S (at least two samples):
  (a) metered backup heater: electricity and heat step up TOGETHER by about the same amount (a COP-1 element: the heat
      step is 0.75-1.25x the electricity step, both now AND after PERSIST_S), the step about one of the Model's heater stages
      (within ±25 %; >= MIN_STEP_KW where the stages are unknown). A compressor step changes the heat by COP x the
      electricity (2-5x), so the ratio separates the two without the compressor frequency (not in the public feeds).
  (b) electricity without heat: electricity steps up by >= MIN_STEP_KW and PERSIST_S later the heat has risen by less
      than 0.4x that step: a heater outside the heat meter (an immersion in the tank, a heater upstream of the meter)
      or another load on the heat pump's electricity meter. A compressor start fails this test (its heat follows).
  elec_glitch: an electricity step above max(GLITCH_KW, 2 x the rated kW): a bad reading, flagged and dropped too.
An episode lasts until the electricity falls back below the level before the step + 0.4 x the step (or a gap
> MAX_GAP_S, or MAX_EPISODE_S). Rows from MARGIN_BEFORE_S before to MARGIN_AFTER_S after an episode are flagged.

Backup-heater capacities per Model (kW per selectable stage) live in BACKUP_HEATER_KW until the hardware YAML Model
files exist (architecture refactor); each entry has its source.

    python -m tools.modelbuild.heaters J --units 607,241 --interval 60 --name X --offline    (aggregates only)
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
import statistics as S

from . import oem_data as oem
from . import core

CW = core.load_module('models.physics').CW   # kW per (l/min · K) (physics.yaml)

# Backup heater per Model code (kW per stage; the installer may select a lower stage). Panasonic Aquarea model codes
# carry the backup-heater size as the digit before the supply suffix (E5 1-phase / E8 3-phase): WH-MDC07J3E5 = 3 kW,
# WH-MXC12J6E5 = 6 kW, WH-MXC12J9E8 = 9 kW. The hydraulic-split L and M outdoor units have no heater: it is in the
# indoor unit, whose code is not in the public metadata (e.g. WH-ADC0509L3E5: 3 kW).
_CODE = 'Panasonic model code (digit before E5/E8 = backup heater kW)'
BACKUP_HEATER_KW = {
    'MDC05J3E5': {'stages': [3.0], 'source': _CODE},
    'MDC07J3E5': {'stages': [3.0], 'source': _CODE},
    'MDC09J3E5': {'stages': [3.0], 'source': _CODE},
    'MXC09J3E5': {'stages': [3.0], 'source': _CODE},
    'MXC09J3E8': {'stages': [3.0], 'source': _CODE},
    'MXC12J6E5': {'stages': [3.0, 6.0], 'source': _CODE + '; 3 kW steps assumed (installer selection)'},
    'MXC12J9E8': {'stages': [3.0, 6.0, 9.0], 'source': _CODE + '; 3 kW steps assumed (installer selection)'},
    'WDG05LE5': {'stages': None, 'source': 'heater in the indoor unit (code unknown in the public metadata)'},
    'WDG07LE5': {'stages': None, 'source': 'heater in the indoor unit (code unknown in the public metadata)'},
    'WDG09LE5': {'stages': None, 'source': 'heater in the indoor unit (code unknown in the public metadata)'},
}
# Public units whose exact code is known from the owner's metadata (hp_model), over the series' default Model.
UNIT_CODE = {229: 'MXC12J6E5', 354: 'MXC09J3E5'}

MIN_STEP_KW = 1.5
GLITCH_KW = 12.0       # a step above max(GLITCH_KW, 2 x the unit's rated kW) is a bad electricity reading ('elec_glitch')
STAGE_TOL = 0.25
RATIO_A = (0.75, 1.25)
RATIO_B_MAX = 0.4
PERSIST_S = 600
MAX_GAP_S = 1800
MAX_EPISODE_S = 12 * 3600
MARGIN_BEFORE_S = 300
MARGIN_AFTER_S = 600
META = ('uses_backup_heater', 'metering_inc_boost', 'metering_inc_immersion', 'legionella_immersion')


def unit_code(sid: int) -> str | None:
    if sid in UNIT_CODE:
        return UNIT_CODE[sid]
    from .units import UNITS
    for s in UNITS.values():
        if sid in s.get('oem', {}):
            return s['oem'][sid]
    return None


def stages_for(sid: int) -> list[float] | None:
    return (BACKUP_HEATER_KW.get(unit_code(sid) or '') or {}).get('stages')


def _at(ts: list, t: float, tol: float):
    """Index of the first sample at or after t, if within tol of t."""
    i = bisect.bisect_left(ts, t)
    return i if i < len(ts) and ts[i] - t <= tol else None


def glitch_kw(sid: int | None) -> float:
    return max(GLITCH_KW, 2.0 * oem.SIZE_KW.get(sid, 0)) if sid else GLITCH_KW


def episodes(D: dict, interval: int, stages: list[float] | None = None, glitch: float = GLITCH_KW) -> list[dict]:
    """Heater / other-load / bad-reading episodes [{kind 'a'|'b'|'elec_glitch', start, end, step_kw, heat_ratio, air}]
    in the rows D {ts: row}. 'elec_glitch': an electricity step above glitch kW (no heater or load that size)."""
    ts = sorted(D)
    lag = max(120, 2 * interval)
    tol = max(interval, 60)
    E = lambda r: r.get('heatpump_elec')
    Q = lambda r: r.get('heatpump_heat')
    neg = [t for t in ts if (Q(D[t]) or 0) < 0]
    out, cur = [], None
    for i, t in enumerate(ts):
        r = D[t]
        e = E(r)
        if cur is not None:                                    # in an episode: until the electricity falls back
            gap = t - cur['last'] > MAX_GAP_S
            if gap or e is None or e / 1000 < cur['base'] + 0.4 * cur['step_kw'] or t - cur['start'] > MAX_EPISODE_S:
                cur['end'] = cur['last'] if gap else t
                out.append(cur)
                cur = None
            else:
                cur['last'] = t
            continue
        j = bisect.bisect_left(ts, t - lag)
        if e is None or j >= i or t - ts[j] > lag + tol:
            continue
        r0 = D[ts[j]]
        e0, q, q0 = E(r0), Q(r), Q(r0)
        if None in (e0, q, q0):
            continue
        de, dq = (e - e0) / 1000, (q - q0) / 1000
        if de < MIN_STEP_KW:
            continue
        if de > glitch:                                          # a bad reading: flagged as such, not judged further
            air = r.get('wx_T') if r.get('wx_T') is not None else r.get('heatpump_outsideT')
            cur = {'kind': 'elec_glitch', 'start': ts[j], 'last': t, 'base': e0 / 1000, 'step_kw': round(de, 3),
                   'heat_ratio': round(dq / de, 3), 'air': air, 'hp_on_before': e0 > 200}
            continue
        k = bisect.bisect_left(neg, ts[j] - interval)            # a defrost around the step: not judged
        if k < len(neg) and neg[k] <= t + PERSIST_S:
            continue
        m = _at(ts, t + PERSIST_S, tol + interval)
        if m is None:
            continue
        rm = D[ts[m]]
        em, qm = E(rm), Q(rm)
        if None in (em, qm) or (em - e0) / 1000 < 0.6 * de:      # not persistent: a spike
            continue
        dE, dQ = (em - e0) / 1000, (qm - q0) / 1000
        r_now, r_10 = dq / de, dQ / dE
        stage_ok = (stages is None) or any(abs(de - s) <= STAGE_TOL * s for s in stages)
        kind = None
        if stage_ok and RATIO_A[0] <= r_now <= RATIO_A[1] and RATIO_A[0] <= r_10 <= RATIO_A[1]:   # both: a compressor
            # ramp can match now, but its heat rises to 2-5x the electricity within 10 minutes
            kind = 'a'
        elif r_10 < RATIO_B_MAX:
            kind = 'b'
        if kind is None:
            continue
        air = r.get('wx_T') if r.get('wx_T') is not None else r.get('heatpump_outsideT')
        cur = {'kind': kind, 'start': ts[j], 'last': t, 'base': e0 / 1000, 'step_kw': round(de, 3),
               'heat_ratio': round(r_10, 3), 'air': air, 'hp_on_before': e0 > 200}
    if cur is not None:
        cur['end'] = cur['last']
        out.append(cur)
    for x in out:
        x.pop('last', None)
    return out


def flagged(D: dict, interval: int, eps: list[dict]) -> set:
    """The sample times within an episode (plus the margins)."""
    ts = sorted(D)
    out = set()
    for x in eps:
        a = bisect.bisect_left(ts, x['start'] - MARGIN_BEFORE_S)
        b = bisect.bisect_right(ts, x['end'] + MARGIN_AFTER_S)
        out.update(ts[a:b])
    return out


def _pct(v, q):
    v = sorted(v)
    return round(v[min(len(v) - 1, int(q * len(v)))], 1) if v else None


def _hist(steps):
    bins = [(1.5, 2.25), (2.25, 3.75), (3.75, 5.25), (5.25, 6.75), (6.75, 8.0), (8.0, 10.5), (10.5, 99)]
    lab = ['1.5-2.25', '~3', '3.75-5.25', '~6', '6.75-8', '~9', '>10.5']
    return {l: sum(1 for s in steps if a <= s < b) for l, (a, b) in zip(lab, bins) if any(a <= s < b for s in steps)}


def unit(sid: int, cache: str, interval: int, meta: dict) -> dict:
    paths = oem.fetch(sid, cache, interval=interval, offline=True)
    D = oem.load(paths)
    stages = stages_for(sid)
    eps = episodes(D, interval, stages, glitch_kw(sid))
    res = {'code': unit_code(sid), 'stages_kw': stages, 'samples': len(D),
           'metadata': {k: meta.get(k) for k in META}, 'hp_model_text': meta.get('hp_model'), 'size_kw': meta.get('hp_output')}
    for kind in ('a', 'b', 'elec_glitch'):
        ee = [x for x in eps if x['kind'] == kind]
        hrs = [(x['end'] - x['start']) / 3600 for x in ee]
        air = [x['air'] for x in ee if x['air'] is not None]
        res[kind] = {'episodes': len(ee), 'hours': round(sum(hrs), 1),
                     'kwh': round(sum(h * x['step_kw'] for h, x in zip(hrs, ee)), 1),
                     'median_min': round(60 * S.median(hrs), 1) if hrs else None,
                     'step_kw_median': round(S.median(x['step_kw'] for x in ee), 2) if ee else None,
                     'step_hist': _hist([x['step_kw'] for x in ee]),
                     'heat_ratio_median': round(S.median(x['heat_ratio'] for x in ee), 2) if ee else None,
                     'share_hp_running_before': round(sum(x['hp_on_before'] for x in ee) / len(ee), 2) if ee else None,
                     'air_p10_p50_p90': [_pct(air, 0.1), _pct(air, 0.5), _pct(air, 0.9)] if air else None,
                     'air_below_0': sum(1 for a in air if a < 0), 'air_0_5': sum(1 for a in air if 0 <= a < 5),
                     'air_5_up': sum(1 for a in air if a >= 5)}
    # steady rows as the G10/G11 fits select them, without and with this filter
    keep = (oem.STABLE_K, oem.NO_HEATER, oem.IDLE_HEAT, oem.BACKUP_HEATER)
    try:
        oem.STABLE_K, oem.NO_HEATER, oem.IDLE_HEAT, oem.BACKUP_HEATER = 1.0, True, True, False
        n0 = len(oem.steady_rows(paths, CW, interval=interval))
        oem.BACKUP_HEATER = True
        n1 = len(oem.steady_rows(paths, CW, interval=interval))
    finally:
        oem.STABLE_K, oem.NO_HEATER, oem.IDLE_HEAT, oem.BACKUP_HEATER = keep
    res['steady_rows'] = {'g11_filters': n0, 'plus_backup_heater': n1,
                          'dropped_pct': round(100 * (n0 - n1) / n0, 1) if n0 else None}
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    a, _ = ap.parse_known_args(argv)
    systems = {int(s['id']): s for s in oem.system_list(a.cache)}
    doc = {'what': 'backup heaters and other loads (model-free step detection), aggregates only',
           'interval': a.interval, 'heater_kw_by_model': BACKUP_HEATER_KW,
           'rules': {'min_step_kw': MIN_STEP_KW, 'glitch_kw': f'max({GLITCH_KW}, 2 x rated kW)', 'stage_tol': STAGE_TOL, 'ratio_a': RATIO_A, 'ratio_b_max': RATIO_B_MAX,
                     'persist_s': PERSIST_S}, 'units': {}}
    for u in (int(x) for x in a.units.split(',') if x):
        try:
            doc['units'][str(u)] = unit(u, a.cache, a.interval, systems.get(u, {}))
        except Exception as e:
            doc['units'][str(u)] = {'error': repr(e)}
        print(f'heaters {u}: ' + json.dumps(doc['units'][str(u)]), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)


if __name__ == '__main__':
    main()


HEATER_STEP_KW = 1.5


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
