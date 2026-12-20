"""*Diagnostics for an issue* (the panel's Contribute tab): one file to attach to a GitHub issue, with what
Download diagnostics has (diagnostics.py) plus the last 7 days: the Recorder's 5-minute statistics of the sources HeishaOpt
reads, the write log (history/write_log.py) and the steering's state now. The panel packs it (.json.gz) and the user
attaches it to the issue by hand: GitHub takes no file through a new-issue link, and nothing is sent anywhere else.

Privacy (the issues are public): no location, no HeishaMon address, no entity ids (the columns are named by their role,
such as outlet or room); the panel says before the download that room temperature and energy use show when people are
home."""
from __future__ import annotations

import logging
import time as _time
from datetime import datetime, timedelta, timezone

from ..const import SRC_OUTDOOR
from ..models.rounding import rnd

_LOGGER = logging.getLogger(__name__)

FORMAT = 1
DAYS = 7
STEP_S = 300                      # the Recorder's 5-minute statistics
# what the columns hold: a meter (kWh, counted up) as the change per 5 minutes, all else as the 5-minute mean
_ENERGY_UNITS = ("wh", "kwh", "mwh")


def _val(v) -> float | None:
    """A number from the Recorder, at the precision of a fitted parameter (the columns hold many kinds); None if not one."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return rnd(f, "parameter") if f == f else None


def columns(sources: dict, stats: dict, start: float, end: float, units: dict) -> dict:
    """The 5-minute series as columns on one time grid (pure: the tests use it). sources: role -> entity id; stats: entity
    id -> the Recorder's rows; units: entity id -> unit. {"ts": [...], "<role>": [...], "units": {role: unit},
    "kind": {role: "mean" | "change"}}; a role without rows is left out."""
    t0 = int(start // STEP_S * STEP_S)
    n = max(0, int((end - t0) // STEP_S))
    grid = [t0 + i * STEP_S for i in range(n)]
    pos = {t: i for i, t in enumerate(grid)}
    out: dict = {"ts": grid, "units": {}, "kind": {}}
    for role, eid in sorted(sources.items()):
        rows = stats.get(eid) or []
        if not rows:
            continue
        unit = units.get(eid)
        meter = str(unit or "").strip().lower() in _ENERGY_UNITS
        col = [None] * n
        got = False
        for r in rows:
            ts = r.get("start")
            ts = ts.timestamp() if isinstance(ts, datetime) else _val(ts)
            i = pos.get(int(ts // STEP_S * STEP_S)) if ts is not None else None
            if i is None:
                continue
            v = _val(r.get("change") if meter else r.get("mean"))
            if v is not None:
                col[i], got = v, True
        if got:
            out[role] = col
            out["units"][role] = unit
            out["kind"][role] = "change" if meter else "mean"
    return out


def _sensor_sources(coord) -> dict:
    """role -> entity id for the sources with statistics (sensors); the outdoor history is the heat pump's own sensor."""
    return {k: v for k, v in (coord.sources or {}).items()
            if isinstance(v, str) and v.startswith("sensor.") and k != SRC_OUTDOOR}


async def async_build(hass, entry) -> dict:
    from ..diagnostics import _clean, diagnostics
    from ..history.measured_history import _read_stats
    coord = getattr(entry, "runtime_data", None)
    now = _time.time()
    start = now - DAYS * 86400
    out: dict = {"format": FORMAT, "made": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds"),
                 "days": DAYS, "diagnostics": diagnostics(coord, entry)}
    # no entity ids in a public issue: the roles in use only
    out["diagnostics"]["sources"] = sorted((coord.sources or {}).keys()) if coord is not None else []
    if coord is None:
        return out
    out["write_log"] = coord.write_log.since(start)
    out["steering_now"] = _clean(getattr(coord.live, "target_info", None) or {})
    out["steering_reason"] = getattr(coord.steer, "target_reason", None)
    out["controller_log"] = _clean(list(coord.live.controller.log)) if getattr(coord.live, "controller", None) else []
    src = _sensor_sources(coord)
    units = {eid: (hass.states.get(eid).attributes.get("unit_of_measurement") if hass.states.get(eid) else None)
             for eid in src.values()}
    try:
        a = datetime.fromtimestamp(start, timezone.utc)
        b = datetime.fromtimestamp(now, timezone.utc) + timedelta(minutes=5)
        report: list = []
        stats = await _read_stats(hass, a, b, set(src.values()), "5minute", report)
        out["series"] = columns(src, stats, start, now, units)
        if report:
            out["series_note"] = [{"role": next((k for k, v in src.items() if v == r["entity"]), "?"),
                                   "readable_from": str(r["readable_from"])} for r in report]
    except Exception as err:  # noqa: BLE001 - the rest of the file is still worth attaching
        _LOGGER.warning("Diagnostics for an issue: the 5-minute statistics could not be read: %s", err)
        out["series"] = None
        out["series_error"] = str(err)
    return out
