"""Does the defrost cost need sub-minute data? The same defrost episodes seen at 10 s and in 1- and 5-minute averages
of those samples (what heatpumpmonitor's averaged API gives at those intervals), per episode:
  count       episodes found by each resolution's own detection (negative heat), and the 10 s episodes it overlaps;
  neg_kwh     the negative part of the heat (water cooled by the defrost): averaging nets it against heating in a bin;
  elec_kwh    electricity in the flagged samples;
  deficit_kwh the heat missing over the whole window (10 min before the start to 30 min after the end, on the bin grid) against the
              heat rate before it: the defrost and its recovery together. A mean over a window: kept by averaging when
              the window is on the bin grid;
  recovery    the part of the deficit after the end of the defrost (coil and water heating back up).
Only heating episodes: heating before, no cooling or hot-water flag, weather air < 10 °C."""
import argparse
import json
import os
import statistics as S

from .. import oem_data as oem

PRE, POST = 600, 1800


def _bins(D, ts, w):
    """Averages over w-second bins on the epoch grid: {bin start: {feed: mean}} (only present values averaged)."""
    out = {}
    for t in ts:
        b = t - t % w
        r = D[t]
        acc = out.setdefault(b, {})
        for k in ('heatpump_heat', 'heatpump_elec', 'heatpump_dhw', 'heatpump_cooling', 'wx_T'):
            v = r.get(k)
            if v is not None:
                s = acc.setdefault(k, [0.0, 0])
                s[0] += v
                s[1] += 1
    return {b: {k: s[0] / s[1] for k, s in acc.items()} for b, acc in out.items()}


def episodes(R, step, thr=-50.0, gap=60):
    """Runs of negative heat (< thr W), gaps up to `gap` s bridged: [(start, end)] (end = last sample + step)."""
    out, cur = [], None
    for t in sorted(R):
        q = R[t].get('heatpump_heat')
        if q is not None and q < thr:
            if cur and t - cur[1] <= gap:
                cur[1] = t + step
            else:
                if cur:
                    out.append(tuple(cur))
                cur = [t, t + step]
    if cur:
        out.append(tuple(cur))
    return out


def measure(R, step, a, b):
    """The quantities for the window around an episode [a, b) on a resolution R (dict of bins, width step)."""
    def mean_q(x, y):
        v = [R[t]['heatpump_heat'] for t in range(x - x % step, y, step) if t in R and R[t].get('heatpump_heat') is not None]
        return (S.fmean(v), len(v)) if v else (None, 0)
    q_pre, n_pre = mean_q(a - PRE - 900, a - PRE)        # 15 min before the window (no defrost in its bins)
    if q_pre is None or q_pre < 500:
        return None
    neg = elec = deficit = rec = 0.0
    for t in range(a - PRE - (a - PRE) % step, b + POST + step, step):
        r = R.get(t)
        if not r or r.get('heatpump_heat') is None:
            continue
        q = r['heatpump_heat']
        h = step / 3.6e6
        if q < -50:
            neg += -q * h
            elec += (r.get('heatpump_elec') or 0) * h
        if t >= a - PRE:
            deficit += (q_pre - q) * h
            if t >= b:
                rec += (q_pre - q) * h
    return {'neg_kwh': neg, 'elec_kwh': elec, 'deficit_kwh': deficit, 'recovery_kwh': rec, 'dur_s': b - a, 'q_pre_w': q_pre}


def unit(sid, cache, interval):
    paths = oem.fetch(sid, cache, interval=interval, offline=True)
    D = oem.load(paths)
    ts = sorted(D)
    if not ts:
        return {'error': 'no data'}
    base = int(S.median(b - a for a, b in zip(ts[:2000], ts[1:2001])))
    res = {'native_step_s': base, 'samples': len(ts)}
    Rs = {base: {t: D[t] for t in ts}}
    for w in (60, 300):
        if w > base:
            Rs[w] = _bins(D, ts, w)
    ref = []
    for a, b in episodes(Rs[base], base):
        r0 = Rs[base].get(a, {})
        if (r0.get('heatpump_cooling') or 0) > 0.01 or (r0.get('heatpump_dhw') or 0) > 0.01:
            continue
        air = next((Rs[base][t].get('wx_T') for t in range(a, a - 3600, -base) if t in Rs[base] and Rs[base][t].get('wx_T') is not None), None)
        if air is None or air >= 10 or b - a < 60 or b - a > 1800:
            continue
        ref.append((a, b, air))
    res['episodes_10s'] = len(ref)
    per = {}
    for w, R in Rs.items():
        own = episodes(R, w, gap=max(60, w))
        rows, found = [], 0
        for a, b, air in ref:
            hit = [e for e in own if e[0] < b + w and e[1] > a - w]
            if hit:
                found += 1
            # the window on this resolution's grid: from the bin holding a - PRE to the bin after b + POST
            m = measure(R, w, a, b if not hit else max(b, max(e[1] for e in hit)))
            if m:
                rows.append(m)
        per[w] = {'own_episodes': sum(1 for e in own if any(e[0] < b + w and e[1] > a - w for a, b, _ in ref)),
                  'found_of_ref': found, 'n': len(rows),
                  **({k: round(S.fmean(r[k] for r in rows), 4) for k in ('neg_kwh', 'elec_kwh', 'deficit_kwh', 'recovery_kwh', 'dur_s')} if rows else {})}
    b0 = per[base]
    for w in per:
        for k in ('neg_kwh', 'elec_kwh', 'deficit_kwh', 'recovery_kwh'):
            if b0.get(k):
                per[w][k + '_vs_native_pct'] = round(100 * (per[w].get(k, 0) / b0[k] - 1), 1)
    res['by_resolution_s'] = per
    if ref:
        res['air_median'] = round(S.median(x[2] for x in ref), 1)
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--interval', type=int, default=10)
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    a, _ = ap.parse_known_args(argv)
    doc = {'what': 'defrost cost by data resolution', 'interval': a.interval, 'units': {}}
    for u in (int(x) for x in a.units.split(',') if x):
        try:
            doc['units'][str(u)] = unit(u, a.cache, a.interval)
        except Exception as e:
            doc['units'][str(u)] = {'error': repr(e)}
        print(f'defrostres {u}: ' + json.dumps(doc['units'][str(u)]), flush=True)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)


if __name__ == '__main__':
    main()
