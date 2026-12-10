"""Residual analysis of a fitted Cycle model on held-out rows (joint_fit --resid) and on manufacturer table points.

Per test row (inferred frequency, model at that frequency): the heat residual at the measured electricity
e_q = 100·(measured − model)/measured (the fit's and the gate's score) and the electricity residual at the measured
heat e_p = 100·(measured − model)/measured (the model's electricity at the frequency that gives the measured heat, to
first order: the slopes dP/dHz, dQ/dHz at the row). Positive e_q: the model gives too little heat for the electricity;
positive e_p: the model draws too little electricity for the heat.

Aggregated only (the data is CC BY 4.0 and describes people's homes): per unit and per Series the bias and MAPE, binned
residuals against each feature, and least-squares slopes with day-clustered 95 % confidence intervals (rows within a
day are not independent). A tilt is flagged when its slope is significant (CI excludes 0) and either beyond 0.5 %/K
(temperatures) or worth more than 2 points over the feature's 10-90 % range. Per Series the slopes are within-unit
(each unit's mean removed: the Unit heat factors carry the levels), plus one joint regression on the main drivers.
"""
from __future__ import annotations

import math
import time

MIN_BIN = 30            # rows: a bin with fewer is not reported
FLAG_PCT_PER_K = 0.5    # %/K: a temperature tilt worth flagging (with its CI excluding 0)
FLAG_SPAN_PTS = 2.0     # points over the feature's 10-90 % range: any other tilt worth flagging

# feature: (unit, bins as (upper bound, label) in order; the last label takes the rest; temperature-like: the %/K rule)
FEATURES = {
    'out':        ('°C', ((-7, '<-7'), (-2, '-7..-2'), (2, '-2..2'), (7, '2..7'), (12, '7..12'), (None, '>12')), True),
    'ret':        ('°C', ((25, '<25'), (30, '25-30'), (35, '30-35'), (40, '35-40'), (45, '40-45'), (None, '45+')), True),
    'flowT':      ('°C', ((30, '<30'), (35, '30-35'), (40, '35-40'), (45, '40-45'), (50, '45-50'), (None, '50+')), True),
    'dT':         ('K', ((3, '<3'), (4, '3-4'), (5, '4-5'), (7, '5-7'), (None, '7+')), False),
    'hz':         ('Hz', ((20, '<20'), (25, '20-25'), (30, '25-30'), (40, '30-40'), (50, '40-50'), (60, '50-60'), (None, '60+')), False),
    'lift':       ('K', ((25, '<25'), (30, '25-30'), (35, '30-35'), (40, '35-40'), (45, '40-45'), (50, '45-50'), (None, '50+')), True),
    't_evap':     ('°C', ((-15, '<-15'), (-10, '-15..-10'), (-5, '-10..-5'), (0, '-5..0'), (5, '0..5'), (None, '5+')), True),
    'rh':         ('%', ((70, '<70'), (80, '70-80'), (90, '80-90'), (95, '90-95'), (None, '95+')), False),
    'frost':      ('K', ((-2, '<-2 dry'), (0, '-2..0'), (2, '0..2'), (4, '2..4'), (None, '4+ wet')), False),
    'run':        ('min', ((45, '30-45'), (60, '45-60'), (120, '60-120'), (240, '120-240'), (480, '240-480'), (None, '480+')), False),
    'lpm':        ('l/min', ((10, '<10'), (15, '10-15'), (20, '15-20'), (25, '20-25'), (30, '25-30'), (None, '30+')), False),
    'dfr_since':  ('min', ((30, '<30'), (60, '30-60'), (120, '60-120'), (240, '120-240'), (None, '240+')), False),
    'dfr_next':   ('min', ((30, '<30'), (60, '30-60'), (120, '60-120'), (240, '120-240'), (None, '240+')), False),
    'wind':       ('km/h', ((5, '<5'), (10, '5-10'), (20, '10-20'), (None, '20+')), False),
    'air_unit_dev': ('K', ((-3, '<-3'), (-1, '-3..-1'), (1, '-1..1'), (3, '1..3'), (None, '3+')), True),
    'day':        ('d', ((15, '0-15'), (30, '15-30'), (45, '30-45'), (60, '45-60'), (None, '60+')), False),
    'load':       ('-', ((0.3, '<0.3'), (0.5, '0.3-0.5'), (0.7, '0.5-0.7'), (0.9, '0.7-0.9'), (None, '0.9+')), False),
}
JOINT = ('out', 'ret', 'hz', 'lpm', 'rh', 'run')   # the joint regression's drivers (within-unit)


def dewpoint(t: float, rh: float) -> float:
    """°C (Magnus over water)."""
    a, b = 17.62, 243.12
    g = math.log(max(1.0, rh) / 100.0) + a * t / (b + t)
    return b * g / (a - g)


def features(r: dict, hz: float, pt, t0: float, size_kw: float | None) -> dict:
    """The features of one row: the row's own values, the model point's (lift, evaporating temperature) and derived
    ones (dew point above the coil's evaporating temperature as the frost/condensate drive, days since the test start)."""
    rh = r.get('rh') or 85.0
    f = {'out': r['out'], 'ret': r['retT'], 'flowT': r['flowT'], 'dT': r['flowT'] - r['retT'], 'hz': hz,
         'rh': rh, 'run': r.get('run'), 'lpm': r['lpm'], 'wind': r.get('wind'),
         'dfr_since': r.get('dfr_since'), 'dfr_next': r.get('dfr_next'), 'day': (r['ts'] - t0) / 86400.0,
         'load': (r['q'] / size_kw) if size_kw else None}
    if r.get('out_unit') is not None and r.get('wxT') is not None:
        f['air_unit_dev'] = r['out_unit'] - r['wxT']
    if pt is not None:
        f['lift'] = pt.t_cond - pt.t_evap
        f['t_evap'] = pt.t_evap
        f['frost'] = dewpoint(r['out'], rh) - pt.t_evap if pt.t_evap < 0 else -2.5   # > 0: moisture freezes on the coil
    return f


def _bin(feat: str, x) -> str | None:
    if x is None:
        return None
    for hi, lab in FEATURES[feat][1]:
        if hi is None or x < hi:
            return lab
    return None


def _ols1(xs, ys, gs):
    """y = a + b·x: (b, se_b) with day-clustered standard errors (None when too few rows or clusters)."""
    n = len(xs)
    if n < MIN_BIN or len(set(gs)) < 4:
        return None, None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 1e-12:
        return None, None
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    cl = {}
    for x, y, g in zip(xs, ys, gs):
        cl[g] = cl.get(g, 0.0) + (x - mx) * (y - a - b * x)
    G = len(cl)
    v = sum(s * s for s in cl.values()) / sxx ** 2 * G / (G - 1)
    return b, math.sqrt(v)


def _solve(A, b):
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for i in range(n):
        pv = max(range(i, n), key=lambda k: abs(M[k][i]))
        M[i], M[pv] = M[pv], M[i]
        if abs(M[i][i]) < 1e-12:
            return None
        for k in range(n):
            if k != i:
                fc = M[k][i] / M[i][i]
                M[k] = [u - fc * v for u, v in zip(M[k], M[i])]
    return [M[i][n] / M[i][i] for i in range(n)]


def _inv(A):
    n = len(A)
    cols = [_solve(A, [1.0 if j == i else 0.0 for j in range(n)]) for i in range(n)]
    if any(c is None for c in cols):
        return None
    return [[cols[j][i] for j in range(n)] for i in range(n)]


def _olsk(X, y, g):
    """Multiple regression with intercept: [(coef, se)] per column of X, day-clustered standard errors."""
    n, k = len(y), len(X[0]) + 1
    if n < 10 * k or len(set(g)) < k + 2:
        return None
    Z = [[1.0] + list(r) for r in X]
    A = [[sum(z[i] * z[j] for z in Z) for j in range(k)] for i in range(k)]
    Ai = _inv(A)
    if Ai is None:
        return None
    c = [sum(Ai[i][j] * sum(z[j] * v for z, v in zip(Z, y)) for j in range(k)) for i in range(k)]
    cl = {}
    for z, v, gg in zip(Z, y, g):
        u = v - sum(ci * zi for ci, zi in zip(c, z))
        s = cl.setdefault(gg, [0.0] * k)
        for i in range(k):
            s[i] += z[i] * u
    G = len(cl)
    B = [[sum(s[i] * s[j] for s in cl.values()) for j in range(k)] for i in range(k)]
    V = [[sum(Ai[i][a] * B[a][b] * Ai[b][j] for a in range(k) for b in range(k)) for j in range(k)] for i in range(k)]
    f = G / (G - 1)
    return [(c[i], math.sqrt(max(0.0, V[i][i] * f))) for i in range(1, k)]


def _pct(xs, q):
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * (len(s) - 1)))]


def _slope_entry(feat, xs, ys, gs):
    b, se = _ols1(xs, ys, gs)
    if b is None:
        return None
    lo, hi = b - 1.96 * se, b + 1.96 * se
    span = _pct(xs, 0.9) - _pct(xs, 0.1)
    sig = lo > 0 or hi < 0
    temp = FEATURES.get(feat, ('', (), False))[2]
    flag = sig and ((temp and abs(b) > FLAG_PCT_PER_K) or abs(b * span) > FLAG_SPAN_PTS)
    return {'slope': round(b, 4), 'ci': [round(lo, 4), round(hi, 4)], 'span_10_90': round(span, 2),
            'effect_pts': round(b * span, 2), 'n': len(xs), 'days': len(set(gs)), 'flag': flag}


class Collector:
    """Rows of one fit's held-out scoring: (unit, Series, features, e_q, e_p, day)."""

    def __init__(self):
        self.rows = []
        self.train = {}          # unit → {heating season: [e_q]} (in-sample: the drift between winters)

    def add(self, unit: str, series: str, f: dict, e_q: float, e_p: float | None, ts: float):
        self.rows.append((unit, series, f, e_q, e_p, int(ts // 86400)))

    def add_train(self, unit: str, ts: float, e_q: float):
        t = time.gmtime(ts)
        season = f'{t.tm_year - (t.tm_mon < 7)}/{(t.tm_year - (t.tm_mon < 7) + 1) % 100:02d}'
        self.train.setdefault(unit, {}).setdefault(season, []).append(e_q)

    @staticmethod
    def _summ(rs):
        eq = [r[3] for r in rs]
        ep = [r[4] for r in rs if r[4] is not None]
        return {'n': len(rs), 'days': len({r[5] for r in rs}), 'bias_q': round(sum(eq) / len(eq), 2),
                'mape_q': round(sum(abs(x) for x in eq) / len(eq), 2),
                'bias_p': round(sum(ep) / len(ep), 2) if ep else None,
                'mape_p': round(sum(abs(x) for x in ep) / len(ep), 2) if ep else None}

    def _bins(self, rs, feat):
        by = {}
        for r in rs:
            lab = _bin(feat, r[2].get(feat))
            if lab is not None:
                by.setdefault(lab, []).append(r)
        order = [lab for _, lab in FEATURES[feat][1]]
        return {lab: self._summ(by[lab]) for lab in order if lab in by and len(by[lab]) >= MIN_BIN}

    def _slopes(self, rs, within: bool, key=3):
        out = {}
        for feat in FEATURES:
            pts = [(r[2].get(feat), r[key], r[5], r[0]) for r in rs if r[2].get(feat) is not None and r[key] is not None]
            if len(pts) < MIN_BIN:
                continue
            if within:                                       # each unit's mean removed (x and y)
                mx, my, nn = {}, {}, {}
                for x, y, _, u in pts:
                    mx[u] = mx.get(u, 0.0) + x; my[u] = my.get(u, 0.0) + y; nn[u] = nn.get(u, 0) + 1
                pts = [(x - mx[u] / nn[u], y - my[u] / nn[u], d, u) for x, y, d, u in pts]
            e = _slope_entry(feat, [p[0] for p in pts], [p[1] for p in pts], [(p[3], p[2]) for p in pts])
            if e:
                out[feat] = e
        return out

    def _joint(self, rs):
        pts = [r for r in rs if all(r[2].get(f) is not None for f in JOINT)]
        if len(pts) < 200:
            return None
        cols = [f for f in JOINT if max(r[2][f] for r in pts) - min(r[2][f] for r in pts) > 1e-6]
        return self._joint_on(pts, tuple(cols))

    def _joint_on(self, pts, JOINT):
        units = sorted({r[0] for r in pts})
        mean = {u: [0.0] * (len(JOINT) + 1) for u in units}
        cnt = {u: 0 for u in units}
        for r in pts:
            m = mean[r[0]]; cnt[r[0]] += 1
            for i, f in enumerate(JOINT):
                m[i] += r[2][f]
            m[-1] += r[3]
        X, y, g = [], [], []
        for r in pts:
            m, c = mean[r[0]], cnt[r[0]]
            X.append([r[2][f] - m[i] / c for i, f in enumerate(JOINT)])
            y.append(r[3] - m[-1] / c)
            g.append((r[0], r[5]))
        res = _olsk(X, y, g)
        if res is None:
            return None
        return {f: {'slope': round(c, 4), 'ci': [round(c - 1.96 * s, 4), round(c + 1.96 * s, 4)]} for f, (c, s) in zip(JOINT, res)}

    def summary(self) -> dict:
        units = sorted({r[0] for r in self.rows}, key=lambda u: (len(u), u))
        series = sorted({r[1] for r in self.rows})
        out = {'per_unit': {}, 'per_series': {}, 'flags': []}
        for s in series:
            rs = [r for r in self.rows if r[1] == s]
            d = self._summ(rs)
            d['units'] = sorted({r[0] for r in rs})
            d['bins'] = {f: self._bins(rs, f) for f in FEATURES}
            d['slopes_within_unit'] = self._slopes(rs, True)
            d['slopes_within_unit_elec'] = self._slopes(rs, True, key=4)
            d['joint_within_unit'] = self._joint(rs)
            cold = [r for r in rs if r[2]['out'] < -2.0]
            d['cold_lt_m2'] = self._summ(cold) if len(cold) >= MIN_BIN else {'n': len(cold)}
            le5 = [r for r in rs if r[2]['out'] <= 5.0]       # the frost range: residual over the frost cycle
            d['bins_le5'] = {f: self._bins(le5, f) for f in ('dfr_next', 'dfr_since')}
            out['per_series'][s] = d
            for f, e in d['slopes_within_unit'].items():
                if e['flag']:
                    out['flags'].append({'series': s, 'unit': None, 'feature': f, **e})
        for u in units:
            rs = [r for r in self.rows if r[0] == u]
            d = self._summ(rs)
            d['series'] = rs[0][1]
            d['bins'] = {f: self._bins(rs, f) for f in ('out', 'ret', 'hz', 'lift', 'lpm', 'run', 'dfr_since', 'day')}
            d['slopes'] = self._slopes(rs, False)
            if u in self.train:
                d['train_by_season'] = {k: [round(sum(v) / len(v), 2), len(v)] for k, v in sorted(self.train[u].items()) if len(v) >= MIN_BIN}
            out['per_unit'][u] = d
            for f, e in d['slopes'].items():
                if e['flag']:
                    out['flags'].append({'series': d['series'], 'unit': u, 'feature': f, **e})
        for s, d in out['per_series'].items():                 # units off their Series (level after the factor, or MAPE)
            mem = [out['per_unit'][u] for u in d['units'] if u in out['per_unit']]
            if len(mem) >= 2:
                for u in d['units']:
                    du = out['per_unit'][u]
                    others = [m['bias_q'] for m in mem if m is not du]
                    ref = sum(others) / len(others)
                    du['bias_vs_series_others'] = round(du['bias_q'] - ref, 2)
                    du['deviates'] = abs(du['bias_q'] - ref) > 3.0 or du['mape_q'] > 1.5 * d['mape_q'] + 1.0
        return out


def table_grid(RF, p: dict, pts: list[dict], series_of, held: set | None = None) -> dict:
    """Manufacturer points per Series on the outdoor × water grid: the electricity residual (%) at the point's heat
    (tables.residual_pct), mean per cell; with held (point ids), also the held-out points apart."""
    from .tables import residual_pct
    grid = {}
    for i, pt in enumerate(pts):
        e = residual_pct(RF, p, pt)
        s = series_of(pt['hw'])
        ob = _bin('out', pt['out'])
        wb = '<=35' if pt['water'] <= 35 else '36-45' if pt['water'] <= 45 else '46-55' if pt['water'] <= 55 else '55+'
        tag = ('held' if i in held else 'fitted') if held else 'all'
        c = grid.setdefault(s, {}).setdefault(tag, {}).setdefault(f'{ob}|{wb}', [])
        c.append(e)
    out = {}
    for s, d in grid.items():
        out[s] = {}
        for tag, cells in d.items():
            out[s][tag] = {}
            for k, v in sorted(cells.items()):
                ok = [x for x in v if x is not None]
                out[s][tag][k] = {'n': len(v), 'unsolved': len(v) - len(ok),
                                  'bias': round(sum(ok) / len(ok), 2) if ok else None,
                                  'mape': round(sum(abs(x) for x in ok) / len(ok), 2) if ok else None}
    return out


def markdown(name: str, res: dict, table: dict | None = None) -> str:
    """The job summary: per Series and unit, the flagged tilts, the joint regression, key bins."""
    L = [f'## Residuals: {name}', '',
         'e_q: heat at the measured electricity, e_p: electricity at the measured heat; % of measured; '
         'held-out rows (test period); slopes within unit with day-clustered 95 % CI.', '',
         '| Series | units | n | days | bias e_q | MAPE e_q | bias e_p | MAPE e_p | < -2 °C n | < -2 °C bias | < -2 °C MAPE |',
         '|---|---|---|---|---|---|---|---|---|---|---|']
    for s, d in res['per_series'].items():
        c = d['cold_lt_m2']
        L.append(f"| {s} | {','.join(d['units'])} | {d['n']} | {d['days']} | {d['bias_q']} | {d['mape_q']} | {d['bias_p']} | "
                 f"{d['mape_p']} | {c['n']} | {c.get('bias_q', '')} | {c.get('mape_q', '')} |")
    L += ['', '| unit | Series | n | bias e_q | MAPE e_q | bias e_p | vs Series | deviates | seasons (in-sample bias) |',
          '|---|---|---|---|---|---|---|---|---|']
    for u, d in res['per_unit'].items():
        L.append(f"| {u} | {d['series']} | {d['n']} | {d['bias_q']} | {d['mape_q']} | {d['bias_p']} | "
                 f"{d.get('bias_vs_series_others', '')} | {'yes' if d.get('deviates') else ''} | "
                 f"{'; '.join(f'{k} {v[0]}' for k, v in (d.get('train_by_season') or {}).items())} |")
    L += ['', '### Flagged tilts', '', '| Series | unit | feature | slope (%/unit) | 95 % CI | effect p10-p90 (pts) | n | days |',
          '|---|---|---|---|---|---|---|---|']
    for f in res['flags']:
        L.append(f"| {f['series']} | {f['unit'] or 'all (within)'} | {f['feature']} | {f['slope']} | {f['ci']} | {f['effect_pts']} | {f['n']} | {f['days']} |")
    for s, d in res['per_series'].items():
        L += ['', f'### {s}: slopes within unit (e_q, %/unit)', '', '| feature | slope | CI | effect pts | flag |', '|---|---|---|---|---|']
        for f, e in d['slopes_within_unit'].items():
            L.append(f"| {f} | {e['slope']} | {e['ci']} | {e['effect_pts']} | {'**yes**' if e['flag'] else ''} |")
        if d.get('joint_within_unit'):
            L += ['', 'Joint regression (within unit): ' + ', '.join(f"{f} {v['slope']} [{v['ci'][0]}, {v['ci'][1]}]"
                                                                     for f, v in d['joint_within_unit'].items())]
        for f in ('out', 'ret', 'hz', 'lift', 'lpm', 'run', 'dfr_since', 'frost', 'day'):
            b = d['bins'].get(f) or {}
            if b:
                L.append(f'- {f}: ' + '; '.join(f"{k} {v['bias_q']:+.1f} ({v['n']})" for k, v in b.items()))
        for f, b in (d.get('bins_le5') or {}).items():          # e_q / e_p over the frost cycle at air <= 5 °C
            if b:
                L.append(f'- {f} (air <= 5 °C): ' + '; '.join(
                    f"{k} {v['bias_q']:+.1f}/{(v['bias_p'] if v['bias_p'] is not None else float('nan')):+.1f} ({v['n']})"
                    for k, v in b.items()))
    if table:
        L += ['', '### Table points (electricity at the point heat, %): Series | grid cell | bias | MAPE | n', '']
        for s, d in table.items():
            for tag, cells in d.items():
                L.append(f'- {s} {tag}: ' + '; '.join(f"{k} {v['bias']}/{v['mape']} ({v['n']})" for k, v in cells.items()))
    return '\n'.join(L) + '\n'
