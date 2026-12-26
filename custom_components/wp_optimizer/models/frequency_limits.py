"""Frequency limits per Model (GLOSSARY: Frequency limits, Minimum stable frequency; ADR-0004, ADR-0011).

The limits come only from the maps manifest, as the model build resolved them (tools/modelbuild/limits.py: each value
a Verified limit, a Proposal or a Fitted maximum): one row per point of the Series' outdoor-temperature grid with
min_hz, max_hz and (optional) min_stable_hz; the outdoor temperature is the unit's OWN reading (an alternative outdoor
sensor included: the heat pump limits its frequency by what it reads, not by the weather). Nothing is learned on
site: what the unit's own history shows goes into the frequency report (heatpump/frequency_report.py), and a Model's
limits change only with an update. A blank (null) is filled, in this order: the Series' row, then interpolation
between known neighbours. On an R410A or R32 unit the maximum never decreases as it gets colder: an interpolated
maximum below a warmer point's takes the warmer one; an R290 unit (the L) may dip in the cold, so its maximum is kept
as found (the manifest's frequency.max_monotonic; owner, 15 Dec 2026).

The maximum is a step function of the reading, flat between its steps (the heat pump switches between a few fixed
maxima). The manifest can give it directly (frequency_max_steps: `up_to_c` ascending, a reading up to and including
it takes that `max_hz`, the last step `up_to_c: null` for everything warmer, its `max_hz` null when the maximum is
not known there); the grid rows then follow from the steps.
Blank grid points of the maximum are filled with the warmer neighbour's value (a flat step, conservative), never by
a slope between neighbours.
Pure Python, no Home Assistant."""
from __future__ import annotations

import math

from ..config import CFG
from .rounding import rnd

RUN_HZ_DEFAULT = CFG["unit_map"]["run_hz_default"]   # a row's mean below the run frequency: off for part of the row
ROW_S = 300                 # the recorder's 5-minute rows (s)

ORIGIN_MODEL, ORIGIN_SERIES, ORIGIN_INTERP = "model file", "series file", "interpolated"
LIMIT_KEYS = ("min_hz", "max_hz", "min_stable_hz")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def enforce_monotonic(rows: list[dict], key: str = "max_hz") -> list[dict]:
    """Rows ascending by outdoor_c: a maximum below a warmer point's takes the warmer one (never lower when colder)."""
    warm = None
    for r in reversed(rows):
        v = r.get(key)
        if _num(v):
            if warm is not None and v < warm:
                r[key] = warm
                r.setdefault("raised", []).append(key)
            warm = r[key]
    return rows


def resolve(model_rows: list | None, series_rows: list | None, grid: list, model_steps: list | None = None,
            monotonic: bool = True) -> list[dict]:
    """The limits in use per grid point, each value with its origin: the Model's rows (the manifest), else the
    Series' rows, else interpolation between known neighbours; then the maximum made monotonic (not for an R290 unit:
    monotonic False). On-site observations never enter here (ADR-0011: limits come from the table)."""
    by = lambda rows: {r.get("outdoor_c"): r for r in rows or [] if isinstance(r, dict)}
    m, s = by(model_rows), by(series_rows)
    fs = file_steps(model_steps)
    if fs:                                             # the Model's steps give its grid maxima
        m = {g: dict(m.get(g) or {"outdoor_c": g}) for g in grid}
        for g in grid:
            m[g]["max_hz"] = step_at(fs, g)
    out = []
    for g in grid:
        row: dict = {"outdoor_c": g, "origin": {}}
        for k in LIMIT_KEYS:
            for src, origin in ((m, ORIGIN_MODEL), (s, ORIGIN_SERIES)):
                v = (src.get(g) or {}).get(k)
                if _num(v):
                    row[k], row["origin"][k] = float(v), origin
                    break
            else:
                row[k] = None
        out.append(row)
    for k in LIMIT_KEYS:                               # blanks between known points: interpolation (the maximum:
        known = [(r["outdoor_c"], r[k]) for r in out if _num(r.get(k))]   # flat, the warmer neighbour's value)
        for r in out:
            if r[k] is None and k == "max_hz":
                hi = [p for p in known if p[0] > r["outdoor_c"]]
                if hi and [p for p in known if p[0] < r["outdoor_c"]]:
                    r[k] = hi[0][1]
                    r["origin"][k] = ORIGIN_INTERP
                continue
            if r[k] is None and len(known) >= 2:
                lo = [p for p in known if p[0] < r["outdoor_c"]]
                hi = [p for p in known if p[0] > r["outdoor_c"]]
                if lo and hi:
                    (x0, y0), (x1, y1) = lo[-1], hi[0]
                    r[k] = rnd(y0 + (y1 - y0) * (r["outdoor_c"] - x0) / (x1 - x0), "frequency_hz")
                    r["origin"][k] = ORIGIN_INTERP
    return enforce_monotonic(out) if monotonic else out


def max_hz_at(rows: list[dict], reading: float | None, steps: list | None = None) -> float | None:
    """The maximum at a reading: from the Model file's steps when given, else from grid rows, conservatively: the
    value at the nearest grid point at or above the reading (the warmer neighbour: the limit is a step function whose
    steps fall between grid points, and the warmer point's maximum is never above the true one)."""
    if not _num(reading):
        return None
    if steps:
        return step_at(steps, reading)
    pts = [(r["outdoor_c"], r["max_hz"]) for r in rows if _num(r.get("max_hz"))]
    if not pts:
        return None
    warmer = [p for p in pts if p[0] >= reading]
    return (warmer[0] if warmer else pts[-1])[1]


def file_steps(steps) -> list[tuple[float | None, float]] | None:
    """A Model file's frequency_max_steps as [(up_to_c or None, max_hz)], or None."""
    out = []
    for st in steps or []:
        if isinstance(st, dict) and _num(st.get("max_hz")):
            up = st.get("up_to_c")
            out.append((float(up) if _num(up) else None, float(st["max_hz"])))
    return out or None


def step_at(steps: list | None, reading: float) -> float | None:
    """The maximum of [(up_to_c or None, max_hz)] at a reading (up to and including up_to_c)."""
    for th, hz in steps or []:
        if th is None or reading <= th:
            return hz
    return None


def steps_from_grid(rows: list[dict]) -> list[tuple[float | None, float]] | None:
    """The grid as frequency steps (reading <= threshold -> max Hz), the shape capacity.freq_limit() reads: a reading up
    to a grid point takes that point's maximum (conservative, see max_hz_at); warmer than the last point: the last."""
    pts = [(r["outdoor_c"], float(r["max_hz"])) for r in rows if _num(r.get("max_hz"))]
    if not pts:
        return None
    steps = [(g, hz) for g, hz in pts[:-1]] + [(None, pts[-1][1])]
    return steps


def status(rows: list[dict]) -> dict:
    """The diagnostic: which grid points are interpolated or unknown, and how to get them into the table (the
    frequency report)."""
    interp = [r["outdoor_c"] for r in rows if ORIGIN_INTERP in r["origin"].values()]
    blank = [r["outdoor_c"] for r in rows if r.get("max_hz") is None]
    note = None
    if interp or blank:
        parts = []
        if interp:
            parts.append(f"interpolated at {', '.join(f'{g:g}' for g in interp)} °C")
        if blank:
            parts.append(f"unknown at {', '.join(f'{g:g}' for g in blank)} °C")
        note = ("Frequency limits " + "; ".join(parts) + ". The limits come from the table shipped with HeishaOpt; "
                "send a frequency report (the panel's Contribute tab) so they can be added.")
    return {"interpolated_c": interp, "unknown_c": blank, "note": note}
