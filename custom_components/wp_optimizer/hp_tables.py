"""Model lookup and interpolation in the service-manual capacity tables."""
from __future__ import annotations

import re

from .config import CFG
from .hp_tables_data import TABLES

# Models that are the same machine with a different maximum compressor frequency per outdoor temperature:
# per condition their tables are points of one COP curve over the heat output (smallest model first).
# One machine with a different maximum compressor frequency per model: per condition the models' table points lie on one
# COP curve over the output. Confirmed by the R32 charge (Panasonic spec sheets): monobloc MDC05/07/09 1.3 kg each;
# split UD03/05 0.9 kg, UD07/09 1.27 kg (two machines). Checked on the tables: along each group the COP falls with
# the output at all but 2-6 extreme points (25 °C outside, 55-60 °C water); the four split models together, or the
# split UD05 with the monobloc 05, rose at 20-28.
SERIES = (("MDC05J3E5", "MDC07J3E5", "MDC09J3E5"), ("UD03JE5", "UD05JE5"), ("UD07JE5", "UD09JE5"))
MERGE_KW = CFG["heat_pump"]["series_merge_kw"]   # series points closer than this in output are averaged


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


def series_of(table: dict) -> list[dict]:
    """The tables of the machine this table belongs to (smallest model first); just this table for a model
    without a series."""
    key = next((k for k, t in TABLES.items() if t is table), None)
    for group in SERIES:
        if key in group:
            return [TABLES[k] for k in group]
    return [table]


def series_points(table: dict, t_out: float, t_water: float) -> list[tuple[float, float]]:
    """(heat output kW, COP) of the series at this condition, by output; points closer than MERGE_KW are
    averaged (in the cold a larger model's limit can sit at the smaller one's capacity)."""
    pts = []
    for t in series_of(table):
        c, k = capacity_kw(t, t_out, t_water), cop(t, t_out, t_water)
        if c and k:
            pts.append((c, k))
    pts.sort()
    out: list[tuple[float, float]] = []
    for c, k in pts:
        if out and c - out[-1][0] < MERGE_KW:
            out[-1] = ((out[-1][0] + c) / 2, (out[-1][1] + k) / 2)
        else:
            out.append((c, k))
    return out


def series_cop(table: dict, t_out: float, t_water: float, q: float) -> tuple[float, float] | None:
    """(COP at heat output q, reference output) from the series: at and below the smallest model's point its
    COP (the low-output gain is fitted on top, model.table_cop), between the points linear in output, above
    the largest the largest's COP. None outside the tables."""
    pts = series_points(table, t_out, t_water)
    if not pts:
        return None
    q_ref = pts[0][0]
    if q <= q_ref or len(pts) == 1:
        return pts[0][1], q_ref
    for (c0, k0), (c1, k1) in zip(pts, pts[1:]):
        if q <= c1:
            return k0 + (k1 - k0) * (q - c0) / (c1 - c0), q_ref
    return pts[-1][1], q_ref
