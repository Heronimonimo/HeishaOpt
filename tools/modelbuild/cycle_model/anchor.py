"""Anchoring the physics model on the table points: a correction field on the electricity (model discrepancy,
Kennedy & O'Hagan; residual kriging).

    electricity = model(...) × exp(δ(air, water, load))

δ is a Gaussian process (squared-exponential kernel, prior mean 0) through the log residuals ln(table / model) of the
table points, with a noise term (nugget, as a fraction): 0.5 % ≈ through the points, 2-4 % within the measurement
uncertainty. Away from the points δ returns to 0 (the pure model). The features: air (°C), water (the table's outlet,
°C) and the load u = heat / the Model's rated W35 heat (so the 5J, 7J and 9J share a scale). RH and flow are not
features: the tables keep them at the test conditions, and the physics carries the correction to other values.

pooled: one field for the Series (all Models' points); per-model: a field per Model.
Pure Python (n ≤ ~150 points).
"""
from __future__ import annotations

import math


def _k(a, b, ls, s2):
    return s2 * math.exp(-0.5 * sum(((x - y) / l) ** 2 for x, y, l in zip(a, b, ls)))


def _chol(A):
    n = len(A)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = A[i][j] - sum(L[i][k] * L[j][k] for k in range(j))
            if i == j:
                L[i][i] = math.sqrt(max(s, 1e-12))
            else:
                L[i][j] = s / L[j][j]
    return L


def _solve_l(L, b):
    n, y = len(L), [0.0] * len(b)
    for i in range(n):
        y[i] = (b[i] - sum(L[i][k] * y[k] for k in range(i))) / L[i][i]
    return y


def _solve_lt(L, y):
    n, x = len(L), [0.0] * len(y)
    for i in reversed(range(n)):
        x[i] = (y[i] - sum(L[k][i] * x[k] for k in range(i + 1, n))) / L[i][i]
    return x


def _inv(L):
    n = len(L)
    cols = []
    for j in range(n):
        e = [0.0] * n
        e[j] = 1.0
        cols.append(_solve_lt(L, _solve_l(L, e)))
    return [[cols[j][i] for j in range(n)] for i in range(n)]


def fit(X, y, ls, s2, nug):
    """{'X', 'alpha', 'ls', 's2', 'nug'}: the field through (X, y)."""
    K = [[_k(a, b, ls, s2) + (nug ** 2 if i == j else 0.0) for j, b in enumerate(X)] for i, a in enumerate(X)]
    L = _chol(K)
    alpha = _solve_lt(L, _solve_l(L, y))
    return {'X': [list(x) for x in X], 'alpha': alpha, 'ls': list(ls), 's2': s2, 'nug': nug, '_L': L}


def delta(f, x) -> float:
    if not f or not f['X']:
        return 0.0
    return sum(a * _k(x, xi, f['ls'], f['s2']) for a, xi in zip(f['alpha'], f['X']))


def loo(X, y, ls, s2, nug):
    """Leave-one-out predictions of y (closed form: y − [K⁻¹y]_i / [K⁻¹]_ii)."""
    K = [[_k(a, b, ls, s2) + (nug ** 2 if i == j else 0.0) for j, b in enumerate(X)] for i, a in enumerate(X)]
    Ki = _inv(_chol(K))
    al = [sum(Ki[i][j] * y[j] for j in range(len(y))) for i in range(len(y))]
    return [y[i] - al[i] / Ki[i][i] for i in range(len(y))]


def held_out(X, y, groups, ls, s2, nug):
    """Predictions of each group's points from a field through the other groups' points."""
    out = [0.0] * len(y)
    for g in set(groups):
        tr = [i for i in range(len(y)) if groups[i] != g]
        te = [i for i in range(len(y)) if groups[i] == g]
        f = fit([X[i] for i in tr], [y[i] for i in tr], ls, s2, nug) if tr else None
        for i in te:
            out[i] = delta(f, X[i]) if f else 0.0
    return out


def mape(y, pred):
    """% MAPE of the corrected electricity against the table, y and pred as log residuals."""
    return 100 * sum(abs(math.exp(p - t) - 1) for t, p in zip(y, pred)) / max(1, len(y))


def export(f):
    return {k: v for k, v in f.items() if not k.startswith('_')}


class Field:
    """A stored anchor (export() of one or per-model fields) to evaluate: Field(doc)(model, air, water, heat)."""

    def __init__(self, doc):
        self.doc = doc
        self.nominal = doc['nominal']

    def __call__(self, model, air, water, heat):
        u = heat / self.nominal[model]
        f = self.doc['fields'].get(model) or self.doc['fields'].get('pooled')
        return math.exp(delta(f, (air, water, u)))
