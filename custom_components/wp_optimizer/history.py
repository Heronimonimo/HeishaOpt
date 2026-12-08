"""Read hourly long-term statistics from the recorder."""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .config import CFG
from .power import unit_kind

from .const import (SRC_BOILER_ACTIVE, SRC_BOILER_HEAT, SRC_DHW, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_INLET, SRC_IRR, SRC_OUTDOOR,
                    SRC_HEATER_H, SRC_HP_PRESSURE, SRC_OUT_HP, SRC_OUTLET, SRC_ROOM, SRC_WIND, SRC_HUMIDITY, SRC_PUMP,
                    SRC_PUMP_SPEED, SRC_PIPE, SRC_HEX_OUT, SRC_DISCHARGE, SRC_INSIDE_PIPE, SRC_EVA_OUT, SRC_IPM, SRC_FAN)

FIVE_MIN_DAYS = CFG["statistics"]["five_min_days"]   # 5-minute statistics fetched (the recorder keeps ~10 days)
HEATER_MIN_H = CFG["statistics"]["heater_min_h"]     # heater hours rose by more than this: the backup heater ran
POWER_SOURCES = {SRC_HEAT, SRC_ELEC, SRC_DHW}
ROW_KEYS = {SRC_ROOM: "room", SRC_OUTDOOR: "out", SRC_WIND: "wind", SRC_IRR: "irr",
            SRC_HEAT: "q", SRC_ELEC: "pel", SRC_DHW: "dhw", SRC_OUTLET: "flow", SRC_FREQ: "f", SRC_INLET: "inlet", SRC_HEATER_H: "hh",
            SRC_OUT_HP: "hp_out", SRC_HUMIDITY: "rh", SRC_BOILER_HEAT: "boiler", SRC_BOILER_ACTIVE: "bact",
            SRC_HP_PRESSURE: "hp_p", SRC_PUMP: "lpm", SRC_PUMP_SPEED: "prpm"}
FIT_KEYS = set(ROW_KEYS)                         # the house/heat pump fit's sources (fetch_rows)
ROW_KEYS.update({SRC_PIPE: "pipe", SRC_HEX_OUT: "hex", SRC_DISCHARGE: "dis", SRC_INSIDE_PIPE: "ipipe",
                 SRC_EVA_OUT: "eva", SRC_IPM: "ipm", SRC_FAN: "fan"})
REFRIGERANT_KEYS = {SRC_FREQ, SRC_ELEC, SRC_HEAT, SRC_DHW, SRC_OUTLET, SRC_INLET, SRC_OUTDOOR, SRC_HUMIDITY, SRC_WIND, SRC_IRR,
                    SRC_PUMP, SRC_PUMP_SPEED, SRC_HP_PRESSURE, SRC_PIPE, SRC_HEX_OUT, SRC_DISCHARGE, SRC_INSIDE_PIPE,
                    SRC_EVA_OUT, SRC_IPM, SRC_FAN}


def source_kind(hass: HomeAssistant, entity_id: str) -> tuple[str, float]:
    """('power', factor to kW) for W/kW sensors, ('energy', factor to kWh) for Wh/kWh meters (S0)."""
    st = hass.states.get(entity_id)
    return unit_kind(st.attributes.get("unit_of_measurement") if st else None)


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
            if key == SRC_BOILER_ACTIVE:                # any activity in the period counts: its maximum
                m = r.get("max") if r.get("max") is not None else m
            if m is not None:
                d[name] = float(m) * f
            if key == SRC_HEATER_H:                     # heater hours went up: the backup heater ran
                d["heater"] = (r.get("max") is not None and r.get("min") is not None
                               and float(r["max"]) - float(r["min"]) > HEATER_MIN_H)
            if key == SRC_OUTLET:                       # lowest outlet: a defrost pulls it below the inlet
                d["flow_min"] = None if r.get("min") is None else float(r["min"])
            if key == SRC_OUT_HP:                       # the reading moved: the alternative sensor switched, or a defrost
                d["hp_jump"] = (None if r.get("max") is None or r.get("min") is None
                                else float(r["max"]) - float(r["min"]))
            if key == SRC_HP_PRESSURE:                  # lowest pressure in the period: a defrost or a stop pulls it down
                d["hp_p_min"] = None if r.get("min") is None else float(r["min"])
            if key == SRC_PUMP_SPEED:                   # the pump stood still all period: the flow sensor's zero
                d["prpm_max"] = None if r.get("max") is None else float(r["max"])
            if key == SRC_FREQ:                         # hourly min/max tell whether it ran all period
                d["fmin"] = None if r.get("min") is None else float(r["min"])
                d["fmax"] = None if r.get("max") is None else float(r["max"])
    names = (list(dict.fromkeys(ROW_KEYS[k] for k in ids)) + (["fmin", "fmax"] if SRC_FREQ in ids else [])
             + (["flow_min"] if SRC_OUTLET in ids else []) + (["heater"] if SRC_HEATER_H in ids else [])
             + (["hp_jump"] if SRC_OUT_HP in ids else []) + (["prpm_max"] if SRC_PUMP_SPEED in ids else [])
             + (["hp_p_min"] if SRC_HP_PRESSURE in ids else []))
    return [{"ts": ts, **{k: by_ts[ts].get(k) for k in names}} for ts in sorted(by_ts)], missing


async def fetch_rows(hass: HomeAssistant, sources: dict, days: int) -> tuple[list[dict], list[str]]:
    """Hourly rows for the fit, plus the list of sources that have no statistics."""
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    rows, missing = await _fetch(hass, sources, FIT_KEYS, end - timedelta(days=int(days)), end, "hour")
    for r in rows:
        for k in ROW_KEYS.values():
            r.setdefault(k, None)
    return rows, missing


async def fetch_rows_5min_house(hass: HomeAssistant, sources: dict, days: float, net_heat: str | None = None,
                                ratio: float = 1.0) -> list[dict]:
    """5-minute rows (short-term statistics, all there are in `days`) for the drop after the heat stops: room,
    outdoor, wind, sun, heat, the planned boiler heat. With net_heat (an entity) its heat is used where it was
    recorded, the source's heat × ratio before that (as the hourly fit does)."""
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    start = end - timedelta(days=days)
    rows, _ = await _fetch(hass, sources, {SRC_ROOM, SRC_OUTDOOR, SRC_WIND, SRC_IRR, SRC_HEAT, SRC_BOILER_HEAT,
                                           SRC_OUTLET, SRC_INLET, SRC_FREQ, SRC_DHW, SRC_BOILER_ACTIVE, SRC_PUMP,
                                           SRC_PUMP_SPEED},
                           start, end, "5minute")
    for r in rows:
        for k in ("room", "out", "wind", "irr", "q", "boiler", "flow", "inlet", "flow_min", "f", "dhw", "bact"):
            r.setdefault(k, None)
        if r["q"] is not None and net_heat:
            r["q"] *= ratio
    if net_heat:
        net, _ = await _fetch(hass, {**sources, SRC_HEAT: net_heat}, {SRC_HEAT}, start, end, "5minute")
        nq = {r["ts"]: r.get("q") for r in net}
        for r in rows:
            if nq.get(r["ts"]) is not None:
                r["q"] = nq[r["ts"]]
                r["q_net"] = True                       # the integration's own net heat (hydraulics.correct_rows)
    return rows


async def fetch_rows_5min_series(hass: HomeAssistant, sources: dict) -> list[dict]:
    """5-minute rows (short-term statistics, kept ~10 days) for the series model's local level (series_live.py)."""
    if not sources.get(SRC_FREQ) or not sources.get(SRC_ELEC) or not sources.get(SRC_HEAT):
        return []
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    rows, _ = await _fetch(hass, sources, {SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_FREQ, SRC_PUMP, SRC_OUTLET, SRC_INLET,
                                           SRC_OUTDOOR, SRC_HUMIDITY},
                           end - timedelta(days=FIVE_MIN_DAYS), end, "5minute")
    return rows


async def fetch_rows_5min(hass: HomeAssistant, sources: dict) -> list[dict]:
    """5-minute rows (short-term statistics, kept ~10 days) for the start-up profile."""
    if not sources.get(SRC_FREQ):
        return []
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    rows, _ = await _fetch(hass, sources, {SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_FREQ, SRC_HP_PRESSURE, SRC_PUMP, SRC_PUMP_SPEED,
                                           SRC_OUTLET, SRC_INLET, SRC_HEX_OUT},
                           end - timedelta(days=FIVE_MIN_DAYS), end, "5minute")
    return rows




async def fetch_refrigerant_rows(hass: HomeAssistant, sources: dict, start: datetime, end: datetime,
                                 chunk_days: int = 120) -> list[dict]:
    """Hourly rows for the refrigerant model (all valid history, in chunks to keep memory low): the cycle's sensors,
    the electricity, the heat, the water and the air; min/max where the steady filter needs them."""
    out: list[dict] = []
    t = start
    while t < end:
        t1 = min(end, t + timedelta(days=chunk_days))
        rows, _ = await _fetch(hass, sources, REFRIGERANT_KEYS, t, t1, "hour")
        out += rows
        t = t1
    return out
