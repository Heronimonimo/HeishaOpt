"""Frequency limits per Model (GLOSSARY: Frequency limits, Minimum stable frequency; ADR-0004).

The Model file (through the maps manifest) holds one row per point of its Series' outdoor-temperature grid: min_hz,
max_hz and (optional) min_stable_hz, each row with its source; the outdoor temperature is the unit's OWN reading (an
alternative outdoor sensor included: the heat pump limits its frequency by what it reads, not by the weather). A
blank (null) is filled, in this order: the Series file's row, then what this integration learned from the unit's own
history (the recorder's hourly statistics of the last fit.freq_learn_days; once enough hours were seen at that
point), then interpolation between known neighbours. On an R410A or R32 unit the maximum never decreases as it gets colder:
a learned or interpolated maximum below a warmer point's takes the warmer one; an R290 unit (the L) may dip in the
cold, so its maximum is kept as found (the manifest's frequency.max_monotonic; owner, 15 Dec 2026).

Learning (learn()): rows of row_s seconds (the integration passes hourly statistics; the defaults are for 5-minute
rows) with the compressor running through the row and its neighbours (no start or stop), no defrost in the row or
the one before (a defrost runs above the limit), no hot water, no backup heater, heating (cooling has its own
limits). Per grid point (the readings nearer that point than its neighbours):
  max_hz         the highest frequency held for at least MIN_TOP_ROWS rows (within TOL_HZ): the observed top; where
                 demand never reached the limit it is a lower bound, so the warm points say little
  min_hz         the lowest frequency held for at least MIN_TOP_ROWS rows
  min_stable_hz  the lowest frequency the compressor held without a stop or a step for at least STABLE_ROWS rows
                 (15 minutes), seen in at least MIN_STABLE_RUNS such runs
The maximum is a step function of the reading, flat between its steps (the heat pump switches between a few fixed
maxima). A Model file can give it directly (frequency_max_steps: `up_to_c` ascending, a reading up to and including
it takes that `max_hz`, the last step `up_to_c: null` for everything warmer, its `max_hz` null when the maximum is
not known there); the grid rows then follow from the steps.
Blank grid points of the maximum are filled with the warmer neighbour's value (a flat step, conservative), never by
a slope between neighbours.
The same calculation feeds the hardware-data export (issue #9): aggregated values per grid point and the hourly
maximum per 1 °C of the reading (hourly_max), with the steps drafted from it.
Pure Python, no Home Assistant."""
from __future__ import annotations

import math

from ..config import CFG
from .rounding import rnd

RUN_HZ_DEFAULT = CFG["unit_map"]["run_hz_default"]   # a row's mean below the run frequency: off for part of the row
TOL_HZ = CFG["frequency_limits"]["tol_hz"]            # frequencies within this count as the same level
MIN_TOP_ROWS = CFG["frequency_limits"]["min_top_rows"]   # 30 minutes at a level before it counts as held
STABLE_ROWS = CFG["frequency_limits"]["stable_rows"]   # 15 minutes without a stop or a step
STEP_HZ = CFG["frequency_limits"]["step_hz"]          # a change larger than this within a run is a step
MIN_STABLE_RUNS = CFG["frequency_limits"]["min_stable_runs"]   # stable 15-minute stretches needed at a level
MIN_HEAT_KW = CFG["frequency_limits"]["min_heat_kw"]   # kW: a row heats the house (cooling and idle rows say nothing about the heating limits)
MIN_HOURS = CFG["frequency_limits"]["min_hours"]   # running hours at a grid point before its learned values are used
ROW_S = 300                 # the recorder's 5-minute rows (s)
MAX_ROW_GAP_S = CFG["frequency_limits"]["max_row_gap_s"]   # consecutive rows: at most this apart

# A file value's confidence (the row's `confidence`, or `<key>_confidence` for one value): how many locally learned
# running hours at that grid point overrule it. Owner reports and hearsay (low) yield as soon as the unit has its own
# value; a value without a confidence counts as high.
CONFIDENCE = ("high", "medium", "low")
YIELD_HOURS = dict(CFG["frequency_limits"]["yield_hours"])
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
            return rnd(sum(near) / len(near), "frequency_hz")
    return None


def steady_rows(rows: list[dict], row_s: float = ROW_S, run_hz: float = RUN_HZ_DEFAULT) -> list[dict]:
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
        if not all(_num(x.get("hz")) and x["hz"] >= run_hz for x in (prev, r, nxt)):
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


def learn(rows: list[dict], grid: list, row_s: float = ROW_S, run_hz: float = RUN_HZ_DEFAULT,
          monotonic: bool = True) -> list[dict]:
    """Per grid point: {outdoor_c, min_hz, max_hz, min_stable_hz, hours, alt_hours} learned from 5-minute rows (values
    None where fewer than MIN_HOURS running hours were seen). The maximum is made never to decrease when colder
    (monotonic: R410A / R32; False for R290).
    row_s: the row length (the held levels and stable runs keep their durations in minutes)."""
    st = steady_rows(rows, row_s, run_hz)
    top_rows = max(1, math.ceil(MIN_TOP_ROWS * ROW_S / row_s))
    runs = _stable_runs(st, max(1, math.ceil(STABLE_ROWS * ROW_S / row_s)))
    out = []
    for g, (lo, hi) in zip(grid, _bands(grid)):
        pts = [r for r in st if lo <= r["hp_out"] < hi]
        hours = len(pts) * row_s / 3600
        row = {"outdoor_c": g, "hours": rnd(hours, "duration"),
               "alt_hours": rnd(sum(1 for r in pts if r["alt"]) * row_s / 3600, "duration"),
               "min_hz": None, "max_hz": None, "min_stable_hz": None}
        if hours >= MIN_HOURS:
            hz = [r["hz"] for r in pts]
            row["max_hz"] = _held_level(hz, True, top_rows)
            row["min_hz"] = _held_level(hz, False, top_rows)
            row["min_stable_hz"] = _held_level([f for t, f in runs if lo <= t < hi], False, MIN_STABLE_RUNS)
        out.append(row)
    return enforce_monotonic(out) if monotonic else out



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


def resolve(model_rows: list | None, series_rows: list | None, learned: list[dict] | None, grid: list,
            model_steps: list | None = None, monotonic: bool = True) -> list[dict]:
    """The limits in use per grid point, each value with its origin: the Model file, else the Series file, else the
    locally learned value, else interpolation between known neighbours; then the maximum made monotonic (not for an
    R290 unit: monotonic False). A locally
    learned value overrules a file value once its grid point has YIELD_HOURS[the file value's confidence] running hours
    (row["overruled"]: the keys where it did)."""
    by = lambda rows: {r.get("outdoor_c"): r for r in rows or [] if isinstance(r, dict)}
    m, s, lr = by(model_rows), by(series_rows), by(learned)
    fs = file_steps(model_steps)
    if fs:                                             # the Model file's steps give its grid maxima
        conf = {}
        for st in model_steps:
            if isinstance(st, dict) and _num(st.get("max_hz")):
                conf[float(st["up_to_c"]) if _num(st.get("up_to_c")) else None] = st.get("confidence") or "high"
        m = {g: dict(m.get(g) or {"outdoor_c": g}) for g in grid}
        for g in grid:
            th = next((t for t, _ in fs if t is None or g <= t), None)
            m[g]["max_hz"] = step_at(fs, g)
            if m[g]["max_hz"] is not None:
                m[g]["max_hz_confidence"] = conf.get(th, "high")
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
    for k in EXPORT_KEYS:                              # blanks between known points: interpolation (the maximum:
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


HOURLY_MIN_ROWS = CFG["frequency_limits"]["hourly_min_rows"]         # 5-minute rows of a clock hour that must be steady (running, no defrost, no hot water)
NEAR_HZ = CFG["frequency_report"]["near_hz"]   # an hour within this of a reading's highest hourly mean counts as at it
STEP_DROP_HZ = CFG["frequency_limits"]["step_drop_hz"]   # a level this much below the colder one starts a new step


def hourly_max(rows: list[dict], row_s: float = ROW_S, run_hz: float = RUN_HZ_DEFAULT) -> list[dict]:
    """Per 1 °C of the unit's own reading (rounded hourly mean): {outdoor_c, hours, max_hz, near_hours}: the highest
    hourly mean frequency of the clock hours with at least HOURLY_MIN_ROWS steady 5-minute rows (steady_rows:
    running, heating, no start or stop, no defrost in the row or the one before, no hot water, no backup heater), and
    how many hours lay within NEAR_HZ of it (a level held for hours is the limit; a single hour may be demand). A
    defrost runs above the heating limit, so the hourly maximum of the raw frequency would mislead."""
    per_h: dict = {}
    for r in steady_rows(rows, row_s, run_hz):
        per_h.setdefault(int(r["ts"] // 3600), []).append(r)
    need = max(1, math.ceil(HOURLY_MIN_ROWS * ROW_S / row_s))
    bins: dict = {}
    for rs in per_h.values():
        if len(rs) < need:
            continue
        hz = sum(x["hz"] for x in rs) / len(rs)
        t = round(sum(x["hp_out"] for x in rs) / len(rs))
        bins.setdefault(t, []).append(hz)
    out = []
    for t in sorted(bins):
        v = bins[t]
        top = max(v)
        out.append({"outdoor_c": t, "hours": len(v), "max_hz": rnd(top, "frequency_hz"),
                    "near_hours": sum(1 for x in v if x >= top - NEAR_HZ)})
    return out


def draft_steps(hourly: list[dict], min_near: int = 2) -> list[dict]:
    """Steps drafted from hourly_max: the readings whose top level was held for at least min_near hours, from cold to
    warm; a level STEP_DROP_HZ below the current one starts a new step (up_to_c: the last reading of the colder step).
    The warm readings where demand never reached the limit give only a lower bound (the last step: a note)."""
    pts = [(h["outdoor_c"], h["max_hz"]) for h in hourly if h["near_hours"] >= min_near]
    steps: list[dict] = []
    for t, hz in pts:
        if not steps or hz < steps[-1]["level"] - STEP_DROP_HZ:
            if steps:
                steps[-1]["up_to_c"] = steps[-1]["last"]
            steps.append({"level": hz, "vals": [hz], "first": t, "last": t, "up_to_c": None})
        elif hz <= steps[-1]["level"] + STEP_DROP_HZ:
            steps[-1]["vals"].append(hz)
            steps[-1]["last"] = t
    return [{"up_to_c": st["up_to_c"], "max_hz": rnd(max(st["vals"]), "frequency_hz"),
             "seen_c": [st["first"], st["last"]]} for st in steps]


def _yaml_value(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f"{v:g}" if isinstance(v, float) else str(v)


def export_yaml(model_code: str | None, version: str | None, period: tuple[str, str] | None, learned: list[dict],
                hourly: list[dict] | None = None) -> str:
    """A draft Model-file contribution (issue #9): aggregated values per grid point, each with a source naming the
    export. No time series, no location, no entity names."""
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
    if hourly:
        lines.append("# Highest hourly mean frequency per 1 °C of the unit's reading (whole hours: running, heating, no")
        lines.append("# defrost, no hot water); near_hours: hours within 1.5 Hz of it. A level held for hours is a limit.")
        lines.append("hourly_max_hz:")
        for h in hourly:
            lines += [f"  - outdoor_c: {h['outdoor_c']:g}", f"    max_hz: {h['max_hz']:g}", f"    hours: {h['hours']}",
                      f"    near_hours: {h['near_hours']}"]
        lines.append("# Draft steps (a reading up to and including up_to_c takes max_hz; the warmest step may be demand,")
        lines.append("# not the limit, where no hour reached it).")
        lines.append("frequency_max_steps:")
        for st in draft_steps(hourly):
            lines.append(f"  - up_to_c: {_yaml_value(st['up_to_c'])}")
            lines.append(f"    max_hz: {st['max_hz']:g}")
            lines.append(f"    seen_c: [{st['seen_c'][0]:g}, {st['seen_c'][1]:g}]")
            lines.append(f"    source: {_yaml_value(src + ', hourly_max_hz')}")
    return "\n".join(lines) + "\n"
