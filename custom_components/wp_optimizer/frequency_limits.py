"""Frequency limits per Model (GLOSSARY: Frequency limits, Minimum stable frequency; ADR-0004).

The Model file holds one row per point of its Series' outdoor-temperature grid: min_hz, max_hz and (optional)
min_stable_hz, each row with its source; the outdoor temperature is the unit's OWN reading (an alternative outdoor
sensor included: the heat pump limits its frequency by what it reads, not by the weather). A blank (null) is filled,
in this order: the Series file's row, then what this integration learned from the unit's own 5-minute history (once
enough hours were seen at that point), then interpolation between known neighbours. The maximum never decreases as it
gets colder: a learned or interpolated maximum below a warmer point's takes the warmer one.

Learning (learn()): 5-minute rows with the compressor running through the row and its neighbours (no start or stop),
no defrost in the row or the one before (a defrost runs above the limit), no hot water, no backup heater, heating
(cooling has its own limits). Per grid point (the readings
nearer that point than its neighbours):
  max_hz         the highest frequency held for at least MIN_TOP_ROWS rows (within TOL_HZ): the observed top; where
                 demand never reached the limit it is a lower bound, so the warm points say little
  min_hz         the lowest frequency held for at least MIN_TOP_ROWS rows
  min_stable_hz  the lowest frequency the compressor held without a stop or a step for at least STABLE_ROWS rows
                 (15 minutes), seen in at least MIN_STABLE_RUNS such runs
The same calculation feeds the hardware-data export (issue #9): aggregated values per grid point only.
Pure Python, no Home Assistant."""
from __future__ import annotations

import math

MIN_RUN_HZ = 15.0       # a 5-minute mean below this: the compressor was off for part of the row
TOL_HZ = 1.0            # frequencies within this count as the same level (the J alternates 19/20 Hz)
MIN_TOP_ROWS = 6        # 30 minutes at a level before it counts as held
STABLE_ROWS = 3         # 15 minutes without a stop or a step
STEP_HZ = 1.5           # a change larger than this within a run is a step
MIN_STABLE_RUNS = 2     # stable 15-minute stretches needed at a level
MIN_HEAT_KW = 0.3       # kW: a row heats the house (cooling and idle rows say nothing about the heating limits)
MIN_HOURS = 3.0         # running hours at a grid point before its learned values are used
ROW_S = 300
MAX_ROW_GAP_S = 330     # consecutive rows: at most this apart

# A file value's confidence (the row's `confidence`, or `<key>_confidence` for one value): how many locally learned
# running hours at that grid point overrule it. Owner reports and hearsay (low) yield as soon as the unit has its own
# value; a value without a confidence counts as high.
CONFIDENCE = ("high", "medium", "low")
YIELD_HOURS = {"high": 48.0, "medium": 12.0, "low": MIN_HOURS}
ORIGIN_MODEL, ORIGIN_SERIES, ORIGIN_LEARNED, ORIGIN_INTERP = "model file", "series file", "learned locally", \
    "interpolated"
EXPORT_KEYS = ("min_hz", "max_hz", "min_stable_hz")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _bands(grid: list) -> list[tuple[float, float]]:
    """(lower, upper) reading band per grid point: the readings nearer that point than its neighbours."""
    g = list(grid)
    out = []
    for i, x in enumerate(g):
        lo = -math.inf if i == 0 else (g[i - 1] + x) / 2
        hi = math.inf if i == len(g) - 1 else (x + g[i + 1]) / 2
        out.append((lo, hi))
    return out


def _held_level(values: list[float], top: bool, min_n: int) -> float | None:
    """The highest (top) or lowest level with at least min_n values within TOL_HZ of it."""
    s = sorted(values, reverse=top)
    for v in s:
        if sum(1 for x in values if abs(x - v) <= TOL_HZ) >= min_n:
            near = [x for x in values if abs(x - v) <= TOL_HZ]
            return round(sum(near) / len(near), 1)
    return None


def steady_rows(rows: list[dict], row_s: float = ROW_S) -> list[dict]:
    """The running, defrost-free, hot-water-free rows (keys: ts, hz, hp_out, dfr, dhw; optional hz_spread: max − min
    within the row, alt), each marked with whether it continues the previous one (cont). row_s: the row length (5-minute
    rows by default; hourly statistics work too)."""
    gap = row_s * MAX_ROW_GAP_S / ROW_S
    rs = sorted((r for r in rows if _num(r.get("ts"))), key=lambda r: r["ts"])
    out = []
    for i, r in enumerate(rs):
        prev = rs[i - 1] if i > 0 and r["ts"] - rs[i - 1]["ts"] <= gap else None
        nxt = rs[i + 1] if i + 1 < len(rs) and rs[i + 1]["ts"] - r["ts"] <= gap else None
        if prev is None or nxt is None or not _num(r.get("hp_out")):
            continue
        if not all(_num(x.get("hz")) and x["hz"] >= MIN_RUN_HZ for x in (prev, r, nxt)):
            continue                                   # a start or a stop in or next to the row
        if (r.get("dfr") or 0) > 0 or (prev.get("dfr") or 0) > 0 or (r.get("dhw") or 0) > 0 or r.get("heater"):
            continue
        if _num(r.get("heat")) and r["heat"] < MIN_HEAT_KW:
            continue                                   # not heating (cooling, or the heat went elsewhere)
        if _num(r.get("hz_spread")) and r["hz_spread"] > 2 * STEP_HZ:
            continue                                   # a step or a defrost inside the row
        out.append({"ts": r["ts"], "hz": float(r["hz"]), "hp_out": float(r["hp_out"]),
                    "alt": (r.get("alt") or 0) > 0.5})
    for i, r in enumerate(out):
        r["cont"] = i > 0 and r["ts"] - out[i - 1]["ts"] <= gap
    return out


def _stable_runs(rows: list[dict], stable_rows: int = STABLE_ROWS) -> list[tuple[float, float]]:
    """(reading mean, frequency mean) of every 15 minutes (stable_rows rows) held without a stop or a step."""
    runs, cur = [], []

    def close():                                       # one entry per full 15 minutes of the run
        for k in range(len(cur) // stable_rows):
            part = cur[k * stable_rows:(k + 1) * stable_rows]
            runs.append((sum(x["hp_out"] for x in part) / len(part), sum(x["hz"] for x in part) / len(part)))

    for r in rows:
        if cur and (not r["cont"] or abs(r["hz"] - cur[-1]["hz"]) > STEP_HZ
                    or max(x["hz"] for x in cur + [r]) - min(x["hz"] for x in cur + [r]) > STEP_HZ):
            close()
            cur = []
        cur.append(r)
    close()
    return runs


def learn(rows: list[dict], grid: list, row_s: float = ROW_S) -> list[dict]:
    """Per grid point: {outdoor_c, min_hz, max_hz, min_stable_hz, hours, alt_hours} learned from 5-minute rows (values
    None where fewer than MIN_HOURS running hours were seen). The maximum is made never to decrease when colder.
    row_s: the row length (the held levels and stable runs keep their durations in minutes)."""
    st = steady_rows(rows, row_s)
    top_rows = max(1, math.ceil(MIN_TOP_ROWS * ROW_S / row_s))
    runs = _stable_runs(st, max(1, math.ceil(STABLE_ROWS * ROW_S / row_s)))
    out = []
    for g, (lo, hi) in zip(grid, _bands(grid)):
        pts = [r for r in st if lo <= r["hp_out"] < hi]
        hours = len(pts) * row_s / 3600
        row = {"outdoor_c": g, "hours": round(hours, 1),
               "alt_hours": round(sum(1 for r in pts if r["alt"]) * row_s / 3600, 1),
               "min_hz": None, "max_hz": None, "min_stable_hz": None}
        if hours >= MIN_HOURS:
            hz = [r["hz"] for r in pts]
            row["max_hz"] = _held_level(hz, True, top_rows)
            row["min_hz"] = _held_level(hz, False, top_rows)
            row["min_stable_hz"] = _held_level([f for t, f in runs if lo <= t < hi], False, MIN_STABLE_RUNS)
        out.append(row)
    return enforce_monotonic(out)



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


def confidence(row: dict | None, key: str) -> str:
    """A file value's confidence: `<key>_confidence`, else the row's `confidence`, else high."""
    row = row or {}
    c = row.get(f"{key}_confidence") or row.get("confidence")
    return c if c in CONFIDENCE else "high"


def resolve(model_rows: list | None, series_rows: list | None, learned: list[dict] | None, grid: list) -> list[dict]:
    """The limits in use per grid point, each value with its origin: the Model file, else the Series file, else the
    locally learned value, else interpolation between known neighbours; then the maximum made monotonic. A locally
    learned value overrules a file value once its grid point has YIELD_HOURS[the file value's confidence] running hours
    (row["overruled"]: the keys where it did)."""
    by = lambda rows: {r.get("outdoor_c"): r for r in rows or [] if isinstance(r, dict)}
    m, s, lr = by(model_rows), by(series_rows), by(learned)
    out = []
    for g in grid:
        row: dict = {"outdoor_c": g, "origin": {}}
        own = lr.get(g) or {}
        hours = own.get("hours") if _num(own.get("hours")) else 0.0
        for k in EXPORT_KEYS:
            for src, origin in ((m, ORIGIN_MODEL), (s, ORIGIN_SERIES), (lr, ORIGIN_LEARNED)):
                v = (src.get(g) or {}).get(k)
                if _num(v):
                    row[k], row["origin"][k] = float(v), origin
                    if origin != ORIGIN_LEARNED:
                        conf = confidence(src.get(g), k)
                        row.setdefault("confidence", {})[k] = conf
                        if _num(own.get(k)) and hours >= YIELD_HOURS[conf]:
                            row[k], row["origin"][k] = float(own[k]), ORIGIN_LEARNED
                            row.setdefault("overruled", []).append(k)
                    break
            else:
                row[k] = None
        if g in lr:
            row["hours"] = lr[g].get("hours")
        out.append(row)
    for k in EXPORT_KEYS:                              # blanks between known points: linear interpolation
        known = [(r["outdoor_c"], r[k]) for r in out if _num(r.get(k))]
        for r in out:
            if r[k] is None and len(known) >= 2:
                lo = [p for p in known if p[0] < r["outdoor_c"]]
                hi = [p for p in known if p[0] > r["outdoor_c"]]
                if lo and hi:
                    (x0, y0), (x1, y1) = lo[-1], hi[0]
                    r[k] = round(y0 + (y1 - y0) * (r["outdoor_c"] - x0) / (x1 - x0), 1)
                    r["origin"][k] = ORIGIN_INTERP
    return enforce_monotonic(out)


def max_hz_at(rows: list[dict], reading: float | None) -> float | None:
    """The maximum at a reading from grid rows, conservatively: the value at the nearest grid point at or above the
    reading (the warmer neighbour: the limit is a step function whose steps fall between grid points, and the
    warmer point's maximum is never above the true one)."""
    if not _num(reading):
        return None
    pts = [(r["outdoor_c"], r["max_hz"]) for r in rows if _num(r.get("max_hz"))]
    if not pts:
        return None
    warmer = [p for p in pts if p[0] >= reading]
    return (warmer[0] if warmer else pts[-1])[1]


def steps_from_grid(rows: list[dict]) -> list[tuple[float | None, float]] | None:
    """The grid as frequency steps (reading <= threshold -> max Hz), the shape capacity.freq_limit() reads: a reading
    up to a grid point takes that point's maximum (conservative, see max_hz_at); warmer than the last point: the last."""
    pts = [(r["outdoor_c"], float(r["max_hz"])) for r in rows if _num(r.get("max_hz"))]
    if not pts:
        return None
    steps = [(g, hz) for g, hz in pts[:-1]] + [(None, pts[-1][1])]
    return steps


def status(rows: list[dict]) -> dict:
    """The diagnostic: which grid points are not from the hardware files, and a hint to contribute them."""
    local = [r["outdoor_c"] for r in rows if any(o in (ORIGIN_LEARNED, ORIGIN_INTERP) for o in r["origin"].values())]
    blank = [r["outdoor_c"] for r in rows if r.get("max_hz") is None]
    note = None
    if local or blank:
        parts = []
        if local:
            parts.append(f"estimated locally at {', '.join(f'{g:g}' for g in local)} °C")
        if blank:
            parts.append(f"unknown at {', '.join(f'{g:g}' for g in blank)} °C")
        note = ("Frequency limits " + "; ".join(parts) + ". Consider sharing them: press 'Export hardware data' and "
                "submit the result with the 'Hardware data' issue form (github.com/Heronimonimo/HeishaOpt, issue #9).")
    return {"estimated_locally_c": local, "unknown_c": blank, "note": note}


def _yaml_value(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f"{v:g}" if isinstance(v, float) else str(v)


def export_yaml(model_code: str | None, version: str | None, period: tuple[str, str] | None, learned: list[dict],
                unit_factors: dict | None = None) -> str:
    """A draft Model-file contribution (issue #9): aggregated values per grid point and the unit factors, each with a
    source naming the export. No time series, no location, no entity names."""
    src = f"user export, HeishaOpt {version or 'unknown'}, {period[0]} to {period[1]}" if period else \
        f"user export, HeishaOpt {version or 'unknown'}"
    lines = ["# HeishaOpt hardware-data export: a draft for the Model file (issue #9).",
             "# Aggregated per outdoor point (the unit's own reading); no time series, no location.",
             "# Review it, then paste it into the 'Hardware data' issue form.",
             f"model: {_yaml_value(model_code or 'unknown')}",
             "frequency_limits:"]
    for r in learned:
        lines.append(f"  - outdoor_c: {r['outdoor_c']:g}")
        lines += [f"    {k}: {_yaml_value(r.get(k))}" for k in EXPORT_KEYS]
        lines.append(f"    hours: {_yaml_value(r.get('hours'))}")
        lines.append(f"    source: {_yaml_value(src)}" if any(_num(r.get(k)) for k in EXPORT_KEYS)
                     else f"    note: \"fewer than {MIN_HOURS:g} running hours at this point\"")
    for key in ("unit_heat_factor", "unit_defrost_factor"):
        f = (unit_factors or {}).get(key)
        lines.append(f"{key}:")
        if isinstance(f, dict) and _num(f.get("value")):
            lines += [f"  value: {_yaml_value(round(float(f['value']), 4))}", f"  days: {_yaml_value(f.get('days'))}",
                      f"  source: {_yaml_value(src)}"]
        else:
            lines += ["  value: null", "  note: \"not in use yet (still learning: at least 7 days, or outside the "
                      "guard)\""]
    return "\n".join(lines) + "\n"
