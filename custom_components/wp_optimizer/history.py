"""Read hourly long-term statistics from the recorder."""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (SRC_DHW, SRC_ELEC, SRC_HEAT, SRC_IRR, SRC_OUTDOOR, SRC_OUTLET, SRC_ROOM, SRC_WIND)

POWER_SOURCES = {SRC_HEAT, SRC_ELEC, SRC_DHW}
ROW_KEYS = {SRC_ROOM: "room", SRC_OUTDOOR: "out", SRC_WIND: "wind", SRC_IRR: "irr",
            SRC_HEAT: "q", SRC_ELEC: "pel", SRC_DHW: "dhw", SRC_OUTLET: "flow"}


def power_factor(hass: HomeAssistant, entity_id: str) -> float:
    """Factor to kW from the sensor's unit (W → 0.001)."""
    st = hass.states.get(entity_id)
    unit = (st.attributes.get("unit_of_measurement") if st else None) or "W"
    return {"W": 0.001, "kW": 1.0, "MW": 1000.0}.get(unit, 0.001)


async def fetch_rows(hass: HomeAssistant, sources: dict, days: int) -> tuple[list[dict], list[str]]:
    """Hourly rows for the fit, plus the list of sources that have no statistics."""
    ids = {k: v for k, v in sources.items() if v and k in ROW_KEYS}
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(days=int(days))
    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, end, set(ids.values()), "hour", None, {"mean"})
    by_ts: dict[int, dict] = {}
    missing = []
    for key, eid in ids.items():
        rows = stats.get(eid) or []
        if not rows:
            missing.append(eid)
        f = power_factor(hass, eid) if key in POWER_SOURCES else 1.0
        for r in rows:
            ts = r.get("start")
            ts = ts.timestamp() if isinstance(ts, datetime) else float(ts)
            m = r.get("mean")
            if m is None:
                continue
            by_ts.setdefault(int(ts), {})[ROW_KEYS[key]] = float(m) * f
    out = []
    for ts in sorted(by_ts):
        d = by_ts[ts]
        out.append({"ts": ts, **{k: d.get(k) for k in ROW_KEYS.values()}})
    return out, missing
