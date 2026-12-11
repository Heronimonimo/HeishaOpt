"""The physics model the way the plan uses it: electricity from (heat, flow temperature, flow, the weather), scored on
a unit's month from --plan-from (Open-Meteo air), next to the pooled LightGBM test (ml_power.pooled).

Per row: the return temperature = flow − q / (flow × c); the frequency that gives the heat (refrigerant.hz_for_heat,
the heat at the unit = the meter's heat × kf, kf = 1 / the Unit heat factor); the electricity = the cycle's + the pump.
Variants:
  as_is        factor 1: the fitted model, the unit unknown (a new user's unit);
  unit_factor  the unit's own Unit heat factor from the pooled fit (only when the unit was in it);
  scaled     as_is × one local power factor (energy ratio on the first 7 days), scored on the rest of the month.
Hourly rows (defrost and cycling in the data): 'continuous' runs the hour's mean heat continuously; 'cycling' below
the heat at HZ_MIN runs on/off at HZ_MIN with standby in between (no start-up or defrost cost yet)."""
import datetime as D
from . import oem_pump as OP
import statistics as S

from . import ml_power, oem_data as oem
from .oem_data import SIZE_KW as SIZE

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
        return RF.heating(p, hz, ret, lpm, air, rh, None).power_kw + OP.pump_kw(lpm), hz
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


def _lsq2(X, y):
    """y ≈ c1·x1 + c2·x2 (no intercept), 2×2 normal equations; c ≥ 0."""
    a11 = sum(x[0] * x[0] for x in X); a12 = sum(x[0] * x[1] for x in X); a22 = sum(x[1] * x[1] for x in X)
    b1 = sum(x[0] * v for x, v in zip(X, y)); b2 = sum(x[1] * v for x, v in zip(X, y))
    det = a11 * a22 - a12 * a12
    if abs(det) < 1e-12:
        return (b1 / a11 if a11 else 0.0), 0.0
    return max(0.0, (a22 * b1 - a12 * b2) / det), max(0.0, (a11 * b2 - a12 * b1) / det)


def defrost_eval(RF, HY, p, paths, a, cut, end, kf=1.0) -> dict:
    """Hourly plan with the defrost hours kept (net heat): a local level factor (median, clean hours of the first 14
    days) + kWh per compressor start + kWh per defrost (least squares on the first 14 days); scored on the rest,
    split by hours with / without a defrost. Also the defrost rate per running hour by outdoor temperature."""
    rows = [r for r in ml_power.hourly_rows(paths, a.interval, RF.CW, keep_defrost=True)
            if r['lpm'] == r['lpm'] and cut <= r['ts'] < end]
    if len(rows) < 50:
        return {'n': len(rows)}
    py = [_power_cycling(RF, HY, p, r['q'], r['flowT'], r['lpm'], r['out'], r['rh'], kf) for r in rows]
    keep = [(r, v) for r, v in zip(rows, py) if v]
    d0 = min(int(r['ts'] // 86400) for r, _ in keep)
    cal = [(r, v) for r, v in keep if int(r['ts'] // 86400) < d0 + 14]
    rest = [(r, v) for r, v in keep if int(r['ts'] // 86400) >= d0 + 14]
    clean = [r['pel'] / v for r, v in cal if not r['starts'] and not r['defrosts'] and not r['near_defrost']]
    km = S.median(clean) if len(clean) >= 10 else 1.0
    cs, cd = _lsq2([(r['starts'], r['defrosts']) for r, _ in cal], [r['pel'] - km * v for r, v in cal])
    cs_only = _lsq2([(r['starts'], 0.0) for r, _ in cal], [r['pel'] - km * v for r, v in cal])[0]
    out = {'n': len(keep), 'level': round(km, 3), 'kwh_per_start': round(cs, 4), 'kwh_per_defrost': round(cd, 4),
           'kwh_per_start_without_defrost_term': round(cs_only, 4)}
    variants = {'level': lambda r, v: km * v, 'level_starts': lambda r, v: km * v + cs_only * r['starts'],
                'level_starts_defrost': lambda r, v: km * v + cs * r['starts'] + cd * r['defrosts']}
    for name, f in variants.items():
        for part, sel in (('all', lambda r: True), ('defrost_hours', lambda r: r['defrosts'] > 0),
                          ('other_hours', lambda r: r['defrosts'] == 0)):
            rr = [(r, v) for r, v in rest if sel(r)]
            if len(rr) >= 10:
                out[f'{name}:{part}'] = _score([r for r, _ in rr], [f(r, v) for r, v in rr])
    run_h, nd, qn, dm = {}, {}, {}, {}
    for r in rows:                                           # defrosts per running hour by outdoor temperature (weather)
        b = '<0' if r['out'] < 0 else '0-3' if r['out'] < 3 else '3-6' if r['out'] < 6 else '>=6'
        run_h[b] = run_h.get(b, 0.0) + r['duty']; nd[b] = nd.get(b, 0) + r['defrosts']
        qn[b] = qn.get(b, 0.0) + r['q_neg_kwh']; dm[b] = dm.get(b, 0.0) + r['defrost_min']
    out['by_air'] = {b: {'run_h': round(run_h[b], 1), 'defrosts_per_run_h': round(nd[b] / run_h[b], 3) if run_h[b] else None,
                         'min_per_defrost': round(dm[b] / nd[b], 1) if nd[b] else None,
                         'kwh_back_per_defrost': round(qn[b] / nd[b], 3) if nd[b] else None}
                     for b in sorted(run_h)}
    out['share_hours_with_defrost'] = round(sum(1 for r in rows if r['defrosts']) / len(rows), 3)
    return out


def evaluate(RF, HY, p, sid, a, unit_factor=None) -> dict:
    kf_unit = 1.0 / unit_factor if unit_factor else None    # measured heat = model × factor: the unit's heat = metered ÷ factor
    cut = D.datetime.fromisoformat(a.plan_from).replace(tzinfo=D.timezone.utc).timestamp()
    end = cut + getattr(a, 'plan_days', 30) * 86400
    paths = oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline)
    st = [dict(r, out=r['wxT']) for r in oem.steady_rows(paths, RF.CW, interval=a.interval)
          if r.get('wxT') is not None and cut <= r['ts'] < end]
    st = st[::max(1, len(st) // MAX_STEADY)]
    hr = [r for r in ml_power.hourly_rows(paths, a.interval, RF.CW) if r['lpm'] == r['lpm'] and cut <= r['ts'] < end]
    res = {'n_steady': len(st), 'n_hourly': len(hr)}
    try:
        res['hourly_defrost'] = defrost_eval(RF, HY, p, paths, a, cut, end)
    except Exception as e:                                   # diagnostics only: never lose the main evaluation
        res['hourly_defrost'] = {'error': repr(e)}
    for kind, rows in (('steady', st), ('hourly', hr)):
        if len(rows) < 20:
            continue
        variants = {'as_is': 1.0} | ({'unit_factor': kf_unit} if kf_unit else {})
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
                        out['rc_local'] = _score([rows[i] for i in rest], pr2, {'exhaust_recirculation_share': best[1]})
                    out['as_is_same_rows'] = _score([rows[i] for i in rest], [pr[i] for i in rest])
        res[kind] = out
    return res
