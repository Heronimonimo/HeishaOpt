"""Model lookup and interpolation in the service-manual capacity tables."""
from __future__ import annotations

import re

from .hp_tables_data import TABLES


def lookup(model: str | None) -> str | None:
    """Table key for a model string as reported by HeishaMon, e.g. 'WH-MDC05J3E5' or
    'IDU:WH-SDC0305J3E5, ODU:WH-UD05JE5'. Split systems match on the outdoor unit."""
    if not model:
        return None
    s = re.sub(r"[^A-Z0-9]", "", str(model).upper())
    hits = [k for k in TABLES if k in s]
    return max(hits, key=len) if hits else None


def _bilinear(table: dict, field: str, t_out: float, t_water: float) -> float | None:
    xs, ys, grid = table["outdoor"], table["water"], table[field]
    if t_water > ys[-1] + 1e-9:
        return None
    t_out = min(max(t_out, xs[0]), xs[-1])
    t_water = max(t_water, ys[0])

    def bracket(v, axis):
        for i in range(len(axis) - 1):
            if axis[i] <= v <= axis[i + 1]:
                return i, (v - axis[i]) / (axis[i + 1] - axis[i])
        return len(axis) - 2, 1.0

    i, fx = bracket(t_out, xs)
    j, fy = bracket(t_water, ys)
    c = [grid[i][j], grid[i + 1][j], grid[i][j + 1], grid[i + 1][j + 1]]
    w = [(1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy]
    if any(v is None and wt > 1e-9 for v, wt in zip(c, w)):
        return None                                    # outside the operating range
    return sum((v or 0) * wt for v, wt in zip(c, w))


def capacity_kw(table: dict, t_out: float, t_water: float) -> float | None:
    v = _bilinear(table, "cap", t_out, t_water)
    return None if v is None else v / 1000.0


def cop(table: dict, t_out: float, t_water: float) -> float | None:
    q, p = _bilinear(table, "cap", t_out, t_water), _bilinear(table, "pin", t_out, t_water)
    return q / p if q and p else None


def max_capacity_kw(table: dict, t_out: float, flow_max: float) -> float:
    """Highest capacity at this outdoor temperature over the usable water temperatures."""
    vals = [capacity_kw(table, t_out, w) for w in table["water"] if w <= flow_max + 1e-9]
    vals = [v for v in vals if v is not None]
    return max(vals) if vals else 0.0
