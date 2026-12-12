"""Small linear algebra for the fits (pure Python, no numpy): least squares by the normal equations, and two
helpers for the hourly rows."""
from __future__ import annotations

import math


def _solve_normal(X: list[list[float]], y: list[float]):
    """Least squares via normal equations. Returns (coef, stderr, r2, rmse) or None."""
    n, p = len(X), len(X[0]) if X else 0
    if n <= p + 2:
        return None
    A = [[sum(X[r][i] * X[r][j] for r in range(n)) for j in range(p)] for i in range(p)]
    b = [sum(X[r][i] * y[r] for r in range(n)) for i in range(p)]
    inv = _invert(A)
    if inv is None:
        return None
    coef = [sum(inv[i][j] * b[j] for j in range(p)) for i in range(p)]
    pred = [sum(c * x for c, x in zip(coef, row)) for row in X]
    res = [yi - pi for yi, pi in zip(y, pred)]
    sse = sum(r * r for r in res)
    my = sum(y) / n
    sst = sum((yi - my) ** 2 for yi in y)
    sigma2 = sse / (n - p)
    se = [math.sqrt(max(0.0, sigma2 * inv[i][i])) for i in range(p)]
    r2 = 1 - sse / sst if sst > 0 else 0.0
    return coef, se, r2, math.sqrt(sse / n)


def _invert(A: list[list[float]]):
    n = len(A)
    M = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(A)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[piv][c]) < 1e-12:
            return None
        M[c], M[piv] = M[piv], M[c]
        f = M[c][c]
        M[c] = [v / f for v in M[c]]
        for r in range(n):
            if r != c and M[r][c] != 0:
                g = M[r][c]
                M[r] = [a - g * b for a, b in zip(M[r], M[c])]
    return [row[n:] for row in M]


def _ok(*v) -> bool:
    return all(x is not None and isinstance(x, (int, float)) and math.isfinite(x) for x in v)


def _pct(vals: list[float], q: float) -> float:
    s = sorted(vals)
    if not s:
        return math.nan
    i = (len(s) - 1) * q
    lo, hi = math.floor(i), math.ceil(i)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)
