"""The physics model the way the plan uses it: electricity from (heat, flow temperature, flow, the weather), scored on
a unit's month from --plan-from (Open-Meteo air), next to the pooled LightGBM test (ml_power.pooled).

Per row: the return temperature = flow − q / (flow × c); the frequency that gives the heat (refrigerant.hz_for_heat,
the heat at the unit = the meter's heat × kf); the electricity = the cycle's + the pump. Variants:
  as_is      kf = 1: the series model, the unit unknown (a new user's unit);
  unit_kf    the unit's own level factor from the pooled fit (only when the unit was in it);
  scaled     as_is × one local power factor (energy ratio on the first 7 days), scored on the rest of the month.
Hourly rows (defrost and cycling in the data): 'continuous' runs the hour's mean heat continuously; 'cycling' below
the heat at HZ_MIN runs on/off at HZ_MIN with standby in between (no start-up or defrost cost yet)."""
import datetime as D
import statistics as S

from . import ml_power, oem
from .oem import SIZE_KW as SIZE

HZ_MIN = 20.0          # the lowest compressor frequency: 19-20 Hz on all J units (5, 7 and 9 kW); on/off below the heat it gives
RC_GRID = (0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.6)   # the recirculation shares tried locally
MAX_STEADY = 4000      # steady rows scored per unit (the frequency solve costs ~10 cycle evaluations per row)


def _power(RF, HY, p, q, flowT, lpm, air, rh, kf=1.0):
    """kW electricity for the metered heat q (kW), or None when the unit cannot deliver it (or not solvable)."""
    ret = flowT - q / (RF.CW * max(0.5, lpm))
    try:
        hz = RF.hz_for_heat(p, q * kf, ret, lpm, air, rh)
        if hz is None:
            return None, None
        return RF.heating(p, hz, ret, lpm, air, rh, None).power_kw + HY.pump_kw(lpm), hz
    except Exception:
        return None, None


def _power_cycling(RF, HY, p, q, flowT, lpm, air, rh, kf=1.0):
    ret_min = flowT                                          # the heat at HZ_MIN for this water and air
    try:
        qmin = RF.heating(p, HZ_MIN, flowT - 2.0, lpm, air, rh, None).heat_kw / kf
    except Exception:
        qmin = None
    if qmin is None or q >= qmin:
        return _power(RF, HY, p, q, flowT, lpm, air, rh, kf)[0]
    pon, _ = _power(RF, HY, p, qmin, flowT, lpm, air, rh, kf)
    if pon is None:
        return None
    duty = q / qmin
    return duty * pon + (1 - duty) * RF.STANDBY_KW


def _score(rows, preds, extra=None):
    keep = [i for i, v in enumerate(preds) if v is not None]
    if len(keep) < 10:
        return {'n': len(keep), 'unsolved': len(rows) - len(keep)}
    m = ml_power.metrics([rows[i] for i in keep], [preds[i] for i in keep])
    m['unsolved'] = len(rows) - len(keep)
    return m | (extra or {})


def evaluate(RF, HY, p, sid, a, kf_unit=None) -> dict:
    cut = D.datetime.fromisoformat(a.plan_from).replace(tzinfo=D.timezone.utc).timestamp()
    end = cut + getattr(a, 'plan_days', 30) * 86400
    paths = oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline)
    st = [dict(r, out=r['wxT']) for r in oem.steady_rows(paths, RF.CW, interval=a.interval)
          if r.get('wxT') is not None and cut <= r['ts'] < end]
    st = st[::max(1, len(st) // MAX_STEADY)]
    hr = [r for r in ml_power.hourly_rows(paths, a.interval, RF.CW) if r['lpm'] == r['lpm'] and cut <= r['ts'] < end]
    res = {'n_steady': len(st), 'n_hourly': len(hr)}
    for kind, rows in (('steady', st), ('hourly', hr)):
        if len(rows) < 20:
            continue
        variants = {'as_is': 1.0} | ({'unit_kf': kf_unit} if kf_unit else {})
        out = {}
        for vname, kf in variants.items():
            if kind == 'steady':
                ph = [_power(RF, HY, p, r['q'], r['flowT'], r['lpm'], r['out'], r['rh'], kf) for r in rows]
                pr = [x[0] for x in ph]
                out[vname] = _score(rows, pr)
                if vname == 'as_is':                         # the load trend: measured / model per load band (relative)
                    rat = [(r['q'] / SIZE.get(sid, 7), r['pel'] / v) for r, v in zip(rows, pr) if v]
                    if rat:
                        lv = S.median(x for _, x in rat)
                        bands = {}
                        for L, x in rat:
                            bands.setdefault('<0.35' if L < 0.35 else '0.35-0.5' if L < 0.5 else '0.5-0.75' if L < 0.75 else '>=0.75', []).append(x / lv)
                        out[vname]['by_load'] = {k: (round(S.median(v), 3), len(v)) for k, v in sorted(bands.items()) if len(v) >= 30}
                hz = sorted(x[1] for x in ph if x[1] is not None)
                if len(hz) >= 50:                            # the Hz check: the lower edge should sit at ~19-20 Hz
                    pc = lambda f: round(hz[min(len(hz) - 1, int(f * len(hz)))], 1)
                    out[vname]['hz_pct'] = {'p01': pc(0.01), 'p05': pc(0.05), 'p10': pc(0.10), 'p50': pc(0.5), 'p95': pc(0.95), 'p99': pc(0.99)}
                    out[vname]['hz_below_19'] = round(sum(1 for x in hz if x < 19) / len(hz), 3)
            else:
                pc = [_power(RF, HY, p, r['q'], r['flowT'], r['lpm'], r['out'], r['rh'], kf)[0] for r in rows]
                py = [_power_cycling(RF, HY, p, r['q'], r['flowT'], r['lpm'], r['out'], r['rh'], kf) for r in rows]
                out[vname + '_continuous'] = _score(rows, pc)
                out[vname + '_cycling'] = _score(rows, py)
                pr = py
                if vname == 'as_is':                         # start-up cost: extra kWh per compressor start (first 14 days)
                    d0_ = min(int(r['ts'] // 86400) for r in rows)
                    cal = [(r['starts'], r['pel'] - v) for r, v in zip(rows, py) if v is not None and int(r['ts'] // 86400) < d0_ + 14]
                    base = [e for n_, e in cal if n_ == 0]
                    b0 = S.median(base) if len(base) >= 10 else 0.0
                    pts = [(n_, e - b0) for n_, e in cal if n_ > 0]
                    if len(pts) >= 10:
                        es_ = sum(n_ * e for n_, e in pts) / sum(n_ * n_ for n_, _ in pts)      # kWh per start (1-h rows: kW = kWh)
                        rest = [(r, v) for r, v in zip(rows, py) if v is not None and int(r['ts'] // 86400) >= d0_ + 14]
                        if len(rest) >= 10:
                            out['as_is_cycling_starts'] = _score([r for r, _ in rest], [v + es_ * r['starts'] for r, v in rest],
                                                                 {'kwh_per_start': round(es_, 4), 'starts_per_h': round(S.fmean(r['starts'] for r, _ in rest), 2)})
                            out['as_is_cycling_last16d'] = _score([r for r, _ in rest], [v for _, v in rest])
            if vname == 'as_is':                             # one local power factor from the first 7 days
                d0 = min(int(r['ts'] // 86400) for r in rows)
                cal = [i for i, r in enumerate(rows) if int(r['ts'] // 86400) < d0 + 7 and pr[i] is not None]
                rest = [i for i, r in enumerate(rows) if int(r['ts'] // 86400) >= d0 + 7]
                if len(cal) >= 10 and len(rest) >= 10:
                    k = sum(rows[i]['pel'] for i in cal) / sum(pr[i] for i in cal)
                    out['scaled'] = _score([rows[i] for i in rest], [None if pr[i] is None else k * pr[i] for i in rest],
                                           {'scale': round(k, 3)})
                    for nd in (7, 14):                       # robust: the median ratio measured / model (not the energy ratio)
                        c_ = [i for i, r in enumerate(rows) if int(r['ts'] // 86400) < d0 + nd and pr[i] is not None]
                        r_ = [i for i, r in enumerate(rows) if int(r['ts'] // 86400) >= d0 + 14]       # the same test days for both
                        if len(c_) >= 10 and len(r_) >= 10:
                            km = S.median(rows[i]['pel'] / pr[i] for i in c_)
                            out[f'median_{nd}d'] = _score([rows[i] for i in r_], [None if pr[i] is None else km * pr[i] for i in r_],
                                                          {'scale': round(km, 3)})
                    r_ = [i for i, r in enumerate(rows) if int(r['ts'] // 86400) >= d0 + 14]
                    out['as_is_last16d'] = _score([rows[i] for i in r_], [pr[i] for i in r_])
                    # physical local calibration: recirculation rc (cold exhaust air drawn back in) chosen on the same days
                    best = None
                    for rc in RC_GRID:
                        prc = dict(p, rc=rc)
                        e = []
                        for i in cal:
                            r = rows[i]
                            v = _power(RF, HY, prc, r['q'], r['flowT'], r['lpm'], r['out'], r['rh'], kf)[0]
                            if v is not None:
                                e.append(abs(v - r['pel']) / r['pel'])
                        if len(e) >= 10:
                            m_ = sorted(e)[len(e) // 2]
                            if best is None or m_ < best[0]:
                                best = (m_, rc)
                    if best:
                        prc = dict(p, rc=best[1])
                        f = _power if kind == 'steady' else None
                        pr2 = [(_power(RF, HY, prc, rows[i]['q'], rows[i]['flowT'], rows[i]['lpm'], rows[i]['out'], rows[i]['rh'], kf)[0]
                                if kind == 'steady' else
                                _power_cycling(RF, HY, prc, rows[i]['q'], rows[i]['flowT'], rows[i]['lpm'], rows[i]['out'], rows[i]['rh'], kf))
                               for i in rest]
                        out['rc_local'] = _score([rows[i] for i in rest], pr2, {'rc': best[1]})
                    out['as_is_same_rows'] = _score([rows[i] for i in rest], [pr[i] for i in rest])
        res[kind] = out
    return res
