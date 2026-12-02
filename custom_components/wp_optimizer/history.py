"""Read hourly long-term statistics from the recorder."""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .power import readings_to_power, unit_kind

from .const import (SRC_DEFROST, SRC_DHW, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_INLET, SRC_IRR, SRC_OUTDOOR,
                    SRC_FORCE, SRC_HEATER_H, SRC_OUT_HP, SRC_OUTLET, SRC_PIPE, SRC_PUMP, SRC_ROOM, SRC_VALVE,
                    SRC_WIND, SRC_HUMIDITY)

POWER_SOURCES = {SRC_HEAT, SRC_ELEC, SRC_DHW}
ROW_KEYS = {SRC_ROOM: "room", SRC_OUTDOOR: "out", SRC_WIND: "wind", SRC_IRR: "irr",
            SRC_HEAT: "q", SRC_ELEC: "pel", SRC_DHW: "dhw", SRC_OUTLET: "flow", SRC_FREQ: "f", SRC_INLET: "inlet", SRC_HEATER_H: "hh",
            SRC_OUT_HP: "hp_out", SRC_HUMIDITY: "rh"}


def source_kind(hass: HomeAssistant, entity_id: str) -> tuple[str, float]:
    """('power', factor to kW) for W/kW sensors, ('energy', factor to kWh) for Wh/kWh meters (S0)."""
    st = hass.states.get(entity_id)
    return unit_kind(st.attributes.get("unit_of_measurement") if st else None)


def power_factor(hass: HomeAssistant, entity_id: str) -> float:
    """Factor to kW for a power sensor (W → 0.001)."""
    kind, f = source_kind(hass, entity_id)
    return f if kind == "power" else 0.001


async def _fetch(hass: HomeAssistant, sources: dict, keys, start, end, period: str) -> tuple[list[dict], list[str]]:
    ids = {k: v for k, v in sources.items() if v and k in keys}
    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, end, set(ids.values()), period, None, {"mean", "min", "max", "change"})
    period_h = {"5minute": 1 / 12, "hour": 1.0, "day": 24.0}.get(period, 1.0)
    by_ts: dict[int, dict] = {}
    missing = []
    for key, eid in ids.items():
        rows = stats.get(eid) or []
        if not rows:
            missing.append(eid)
        kind, f = source_kind(hass, eid) if key in POWER_SOURCES else ("power", 1.0)
        name = ROW_KEYS[key]
        for r in rows:
            ts = r.get("start")
            ts = ts.timestamp() if isinstance(ts, datetime) else float(ts)
            d = by_ts.setdefault(int(ts), {})
            if kind == "energy":                        # S0 / energy meter: change per period → kW
                ch = r.get("change")
                if ch is not None and float(ch) >= 0:
                    d[name] = float(ch) * f / period_h
                continue
            m = r.get("mean")
            if m is not None:
                d[name] = float(m) * f
            if key == SRC_HEATER_H:                     # heater hours went up: the backup heater ran
                d["heater"] = (r.get("max") is not None and r.get("min") is not None
                               and float(r["max"]) - float(r["min"]) > 0.01)
            if key == SRC_OUTLET:                       # lowest outlet: a defrost pulls it below the inlet
                d["flow_min"] = None if r.get("min") is None else float(r["min"])
            if key == SRC_FREQ:                         # hourly min/max tell whether it ran all period
                d["fmin"] = None if r.get("min") is None else float(r["min"])
                d["fmax"] = None if r.get("max") is None else float(r["max"])
    names = (list(dict.fromkeys(ROW_KEYS[k] for k in ids)) + (["fmin", "fmax"] if SRC_FREQ in ids else [])
             + (["flow_min"] if SRC_OUTLET in ids else []) + (["heater"] if SRC_HEATER_H in ids else []))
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


REPLAY_KEYS = {SRC_PUMP: "pump", SRC_OUTLET: "outlet", SRC_INLET: "inlet", SRC_ELEC: "elec_kw", SRC_FREQ: "freq",
               SRC_HEAT: "heat_kw", SRC_DEFROST: "defrost", SRC_FORCE: "force", SRC_VALVE: "valve",
               SRC_PIPE: "pipe", SRC_OUT_HP: "outdoor_hp", SRC_HUMIDITY: "rh"}


async def fetch_state_timeline(hass: HomeAssistant, sources: dict, start: datetime, end: datetime,
                               weather_id: str | None = None) -> list[tuple[float, str, object]]:
    """Recorded state changes (kept for purge_keep_days, default 10) as a sorted timeline for
    replaying defrosts. Power is converted to kW; outdoor temperature from the weather entity."""
    from homeassistant.components.recorder.history import get_significant_states

    ids = {v: k for k, v in sources.items() if v and k in REPLAY_KEYS}
    if not ids:
        return []
    kinds = {eid: source_kind(hass, eid) for eid, k in ids.items() if k in (SRC_ELEC, SRC_HEAT)}
    factors = {eid: f for eid, (kind, f) in kinds.items() if kind == "power"}
    meters = {eid: f for eid, (kind, f) in kinds.items() if kind == "energy"}
    timeline: list[tuple[float, str, object]] = []
    day = start
    while day < end:                                   # one day at a time keeps memory bounded
        nxt = min(end, day + timedelta(days=1))
        hist = await get_instance(hass).async_add_executor_job(
            lambda a=day, b=nxt: get_significant_states(hass, a, b, list(ids), None, True, False, False, True))
        for eid, states in (hist or {}).items():
            key = REPLAY_KEYS[ids[eid]]
            f = factors.get(eid)
            if eid in meters:                          # meter readings → power
                pts = []
                for st in states:
                    try:
                        pts.append((st.last_updated.timestamp(), float(st.state) * meters[eid]))
                    except (TypeError, ValueError):
                        pass
                timeline += [(t, key, kw) for t, kw in readings_to_power(pts)]
                continue
            for st in states:
                v = st.state
                if key == "valve":
                    timeline.append((st.last_updated.timestamp(), key, v))
                    continue
                if f is not None:
                    try:
                        v = float(v) * f
                    except (TypeError, ValueError):
                        v = None
                timeline.append((st.last_updated.timestamp(), key, v))
        if weather_id:
            wh = await get_instance(hass).async_add_executor_job(
                lambda a=day, b=nxt: get_significant_states(hass, a, b, [weather_id], None, True, False, False, False))
            for st in (wh or {}).get(weather_id, []):
                timeline.append((st.last_updated.timestamp(), "t_out", st.attributes.get("temperature")))
        day = nxt
    timeline.sort(key=lambda x: x[0])
    return timeline
