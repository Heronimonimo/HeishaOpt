"""Read hourly long-term statistics from the recorder."""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (SRC_DHW, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_IRR, SRC_OUTDOOR, SRC_OUTLET, SRC_ROOM, SRC_WIND)

POWER_SOURCES = {SRC_HEAT, SRC_ELEC, SRC_DHW}
ROW_KEYS = {SRC_ROOM: "room", SRC_OUTDOOR: "out", SRC_WIND: "wind", SRC_IRR: "irr",
            SRC_HEAT: "q", SRC_ELEC: "pel", SRC_DHW: "dhw", SRC_OUTLET: "flow", SRC_FREQ: "f"}


def power_factor(hass: HomeAssistant, entity_id: str) -> float:
    """Factor to kW from the sensor's unit (W → 0.001)."""
    st = hass.states.get(entity_id)
    unit = (st.attributes.get("unit_of_measurement") if st else None) or "W"
    return {"W": 0.001, "kW": 1.0, "MW": 1000.0}.get(unit, 0.001)


async def _fetch(hass: HomeAssistant, sources: dict, keys, start, end, period: str) -> tuple[list[dict], list[str]]:
    ids = {k: v for k, v in sources.items() if v and k in keys}
    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, end, set(ids.values()), period, None, {"mean", "min", "max"})
    by_ts: dict[int, dict] = {}
    missing = []
    for key, eid in ids.items():
        rows = stats.get(eid) or []
        if not rows:
            missing.append(eid)
        f = power_factor(hass, eid) if key in POWER_SOURCES else 1.0
        name = ROW_KEYS[key]
        for r in rows:
            ts = r.get("start")
            ts = ts.timestamp() if isinstance(ts, datetime) else float(ts)
            d = by_ts.setdefault(int(ts), {})
            m = r.get("mean")
            if m is not None:
                d[name] = float(m) * f
            if key == SRC_FREQ:                         # hourly min/max tell whether it ran all period
                d["fmin"] = None if r.get("min") is None else float(r["min"])
                d["fmax"] = None if r.get("max") is None else float(r["max"])
    names = list(dict.fromkeys(ROW_KEYS[k] for k in ids)) + (["fmin", "fmax"] if SRC_FREQ in ids else [])
    return [{"ts": ts, **{k: by_ts[ts].get(k) for k in names}} for ts in sorted(by_ts)], missing


async def fetch_rows(hass: HomeAssistant, sources: dict, days: int) -> tuple[list[dict], list[str]]:
    """Hourly rows for the fit, plus the list of sources that have no statistics."""
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    rows, missing = await _fetch(hass, sources, ROW_KEYS, end - timedelta(days=int(days)), end, "hour")
    for r in rows:
        for k in ROW_KEYS.values():
            r.setdefault(k, None)
    return rows, missing


async def fetch_rows_5min(hass: HomeAssistant, sources: dict) -> list[dict]:
    """5-minute rows (short-term statistics, kept ~10 days) for the start-up profile."""
    if not sources.get(SRC_FREQ):
        return []
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    rows, _ = await _fetch(hass, sources, {SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_FREQ}, end - timedelta(days=10),
                           end, "5minute")
    return rows
