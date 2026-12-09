"""The reference tables: lookup and interpolation in the service-manual capacity tables. Reference data (ADR-0004):
the plan still takes its COP and capacity from them while the fitted model runs in shadow, and they stay the fallback
for a Series without a fitted model, or when the fitted model is refused."""
from __future__ import annotations

import re

from . import heishamon_models
from .config import CFG
from .reference_tables_data import TABLES

# Models that are the same machine with a different maximum compressor frequency per outdoor temperature:
# per condition their tables are points of one COP curve over the heat output (smallest model first).
# One machine with a different maximum compressor frequency per model: per condition the models' table points lie on one
# COP curve over the output. A group needs both: the same refrigerant charge and compressor (Panasonic spec sheets and
# service-manual parts lists), and tables on which the COP falls with the output along the group at all but a few
# extreme points (25 °C outside, 55-60 °C water). J: monobloc MDC05/07/09 1.3 kg R32 each; split UD03/05 0.9 kg,
# UD07/09 1.27 kg (the four together, or the split UD05 with the monobloc 05, rose at 20-28 points). H (R410A): split
# UD03/05HE5 1.20 kg and UD07/09HE5 1.45 kg; monobloc MDC07/09H3E5 1.35 kg (the MDC05H has another compressor: 7
# points against); 3-phase UD09/12/16HE8 and 1-phase UD12/16HE5 2.55 kg; T-CAP UX09/12 and UQ09/12 2.85 kg (the 16 kW
# has a larger compressor); T-CAP monobloc MXC09H3E8/MXC12H9E8 2.30 kg. J T-CAP monobloc MXC09J3E8/MXC12J9E8 1.60 kg.
# Not grouped although they share charge and compressor: K UDZ05/07/09 (9 of 44 points against) and L WDG05/07/09
# (13 of 74): each keeps its own table.
SERIES = (("MDC05J3E5", "MDC07J3E5", "MDC09J3E5"), ("UD03JE5", "UD05JE5"), ("UD07JE5", "UD09JE5"),
          ("UD03HE5", "UD05HE5"), ("UD07HE5", "UD09HE5"), ("MDC07H3E5", "MDC09H3E5"),
          ("UD09HE8", "UD12HE8", "UD16HE8"), ("UD12HE5", "UD16HE5"), ("UX09HE5", "UX12HE5"), ("UX09HE8", "UX12HE8"),
          ("UQ09HE8", "UQ12HE8"), ("MXC09H3E8", "MXC12H9E8"), ("MXC09J3E8", "MXC12J9E8"))
MERGE_KW = CFG["heat_pump"]["series_merge_kw"]   # series points closer than this in output are averaged


def lookup(model: str | None) -> str | None:
    """Table key (= the Model code) for a model string as reported by HeishaMon: the TOP92 signature or the Home
    Assistant aquarea label ('WH-MDC05J3E5 5 1ph HP', 'WH-SDC0509L3E5 9 1 ph HP - split L-series …': a split's label
    names its indoor unit, heishamon_models.py finds the outdoor unit), else an outdoor code anywhere in the string
    ('IDU:WH-SDC0305J3E5, ODU:WH-UD05JE5')."""
    if not model:
        return None
    code = heishamon_models.model_code(model)
    if code in TABLES:
        return code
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
