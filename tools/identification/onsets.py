"""python3 onsets.py log1.csv [log2.csv ...]

Step onsets in the identification logs: when does the Panasonic change its frequency, by how much,
at what gap, and how long after the target change / the previous step?"""
import csv, datetime as D, sys

SKIP = (0, 0)          # a time range (epoch s) to leave out, e.g. when two scripts ran at once
rows = []
for f in sys.argv[1:]:
    for r in csv.DictReader(open(f)):
        try:
            t, hz, out, rep = float(r['t']), float(r['hz']), float(r['outlet']), float(r['reported'])
        except (TypeError, ValueError):
            continue
        if SKIP[0] <= t <= SKIP[1]:
            continue
        rows.append(dict(t=t, hz=hz, out=out, rep=rep, phase=r['phase']))
rows.sort(key=lambda r: r['t'])
# reported target changes
chg = [rows[0]['t']]
for a, b in zip(rows, rows[1:]):
    if b['rep'] != a['rep']:
        chg.append(b['t'])


def level(i, n=3):
    """median of n readings starting at i (the reading alternates ±1)"""
    v = sorted(r['hz'] for r in rows[i:i + n])
    return v[len(v) // 2]


onsets, i = [], 3
while i < len(rows) - 8:
    before = level(i - 3)
    j = i
    # a move: the median level 10-16 s later differs by >= 2 Hz, and the first reading that leaves the band
    after_i = next((k for k in range(i, min(len(rows), i + 12)) if rows[k]['t'] - rows[i]['t'] >= 10), None)
    if after_i is None:
        break
    after = level(after_i)
    if abs(after - before) >= 2 and abs(rows[i]['hz'] - before) >= 1.5 and rows[i - 1]['hz'] - before in (-1, 0, 1):
        # size: until the level is flat for 10 s
        k = i
        while k < len(rows) - 6 and abs(level(k + 3) - level(k)) >= 1.5:
            k += 1
        end = level(k)
        r = rows[i - 1]
        tc = max(c for c in chg if c <= rows[i]['t'])
        onsets.append(dict(t=rows[i]['t'], frm=before, to=end, gap=r['rep'] - r['out'], rep=r['rep'], out=r['out'],
                           since_target=rows[i]['t'] - tc, phase=r['phase']))
        i = k + 3
    else:
        i += 1
import statistics as St
def phase_fit(ts, period):
    # best phase and spread: circular mean of t mod period
    import math as m
    ang = [2 * m.pi * (t % period) / period for t in ts]
    c, sn = sum(m.cos(a) for a in ang) / len(ang), sum(m.sin(a) for a in ang) / len(ang)
    mean = (m.atan2(sn, c) % (2 * m.pi)) * period / (2 * m.pi)
    dev = [((t - mean + period / 2) % period) - period / 2 for t in ts]
    return mean, (sum(d * d for d in dev) / len(dev)) ** 0.5, dev
print(f"{'time':>8} {'from':>5} {'to':>5} {'step':>5} {'gap':>6} {'target':>6} {'outlet':>6} {'s since target':>14} {'s since prev step':>17}  phase")
prev = None
for o in onsets:
    print(f"{D.datetime.fromtimestamp(o['t']).strftime('%H:%M:%S'):>8} {o['frm']:5.0f} {o['to']:5.0f} {o['to'] - o['frm']:+5.0f} {o['gap']:+6.2f} "
          f"{o['rep']:6.0f} {o['out']:6.2f} {o['since_target']:14.0f} {('' if prev is None else f'{o[chr(116)] - prev:.0f}'):>17}  {o['phase']}")
    prev = o['t']

ts = [o['t'] for o in onsets]
if len(ts) >= 3:
    print()
    for per in (20, 30, 40, 45, 60):
        mean, sd, dev = phase_fit(ts, per)
        print(f"period {per:3d} s: phase {mean:5.1f} s, spread of the onsets around it {sd:4.1f} s (uniform random would be {per / 12 ** 0.5:4.1f})")
    best = min((phase_fit(ts, p / 10)[1] / (p / 10 / 12 ** 0.5), p / 10) for p in range(150, 900))
    print(f"best period 15-90 s: {best[1]:.1f} s (spread ratio {best[0]:.2f}; < 0.4 means a clear rhythm)")
