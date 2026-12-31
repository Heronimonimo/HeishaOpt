"""Home Assistant's recorder, read: its long-term and 5-minute statistics as rows for the fits, the frequency report,
the measured saving and the energy flow, and the state history of what has no statistics (a mode). HeishaOpt keeps no
history file of its own. The rows come as recorded: history/measured_history.py corrects them.

A damaged part of the database is worked around where it can be (read_stats, issue #8). Home Assistant is imported only
when something is fetched, so the rest runs without it (the tests, the model build)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from functools import partial

from ..config import CFG
from ..const import (SRC_BOILER_ACTIVE, SRC_BOILER_HEAT, SRC_DHW, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_INLET, SRC_OUTDOOR,
                     SRC_HEATER_H, SRC_HP_PRESSURE, SRC_OUT_HP, SRC_OUTLET, SRC_ROOM, SRC_PUMP, SRC_PUMP_SPEED,
                     SRC_PIPE, SRC_HEX_OUT, SRC_DISCHARGE, SRC_INSIDE_PIPE, SRC_EVA_OUT, SRC_IPM, SRC_FAN,
                     SRC_TANK_DELTA, SRC_TANK_ELEC, SRC_TANK_RUN_MODE, SRC_TANK_TARGET, SRC_TANK_TEMP, SRC_VALVE)
from ..models.power_units import unit_kind
from ..models.units import ROW_S
from . import heat_meter as _hm

_LOGGER = logging.getLogger(__name__)

HEAT_POWER_ENTITY = "sensor.wpo_heat_power"   # the integration's own Heat power: all heat into the water incl. the tank
# (flow × ΔT, corrected; sensor.py). Until 0.28 it held the heat into the house only (0 while heating the tank).
HOUSE_HEAT_POWER_ENTITY = "sensor.wpo_house_heat_power"   # the House heat power: into the house only (the house fits);
# its statistics are completed before they begin from HEAT_POWER_ENTITY, which then had this meaning (read_rows)

FIVE_MIN_DAYS = CFG["statistics"]["five_min_days"]   # 5-minute statistics fetched (the recorder keeps ~10 days)
READ_TOGETHER = CFG["statistics"]["read_together"]   # sensors read at a time
HEATER_MIN_H = CFG["statistics"]["heater_min_h"]     # heater hours rose by more than this: the backup heater ran
POWER_SOURCES = {SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_TANK_ELEC, _hm.SRC_M_HEAT}
# wind, sun ("irr") and humidity ("rh") come only from Open-Meteo's history (weather_history.apply), "out" first from it
ROW_KEYS = {SRC_ROOM: "room", SRC_OUTDOOR: "out",
            SRC_HEAT: "q", SRC_ELEC: "pel", SRC_DHW: "dhw", SRC_OUTLET: "flow", SRC_FREQ: "f", SRC_INLET: "inlet",
            SRC_HEATER_H: "hh",
            SRC_OUT_HP: "hp_out", SRC_BOILER_HEAT: "boiler", SRC_BOILER_ACTIVE: "bact",
            SRC_HP_PRESSURE: "hp_p", SRC_PUMP: "lpm", SRC_PUMP_SPEED: "prpm", **_hm.ROW_KEYS}   # + the heat meter's
FIT_KEYS = set(ROW_KEYS)                         # the house/heat pump fit's sources (fetch_rows)
ROW_KEYS.update({SRC_PIPE: "pipe", SRC_HEX_OUT: "hex", SRC_DISCHARGE: "dis", SRC_INSIDE_PIPE: "ipipe",
                 SRC_EVA_OUT: "eva", SRC_IPM: "ipm", SRC_FAN: "fan",
                 # the hot-water tank (ADR-0012): its temperature, target and reheat delta, for the tank model
                 SRC_TANK_TEMP: "tank", SRC_TANK_TARGET: "tank_set", SRC_TANK_DELTA: "tank_delta",
                 SRC_TANK_ELEC: "dhw_pel",
                 SRC_VALVE: "valve"})   # the 3-way valve (TOP20, 1 = hot water) where it has statistics
# fetch_rows_5min_tank: with the compressor frequency (TOP8) and the hot-water electricity (TOP41) a run as measured
TANK_KEYS = (SRC_TANK_TEMP, SRC_TANK_TARGET, SRC_TANK_DELTA, SRC_TANK_ELEC, SRC_DHW, SRC_FREQ, SRC_OUTDOOR)


def source_kind(hass, entity_id: str) -> tuple[str, float]:
    """('power', factor to kW) for W/kW sensors, ('energy', factor to kWh) for Wh/kWh meters (S0)."""
    st = hass.states.get(entity_id)
    return unit_kind(st.attributes.get("unit_of_measurement") if st else None)


class RecorderUnreadable(Exception):
    """A part of Home Assistant's Recorder database cannot be read (e.g. sqlite3 "database disk image is malformed")
    and no recent stretch of a needed sensor reads either: the fit stops and the last applied model stays (issue #8)."""

    def __init__(self, entity_id: str, start, end, err: Exception) -> None:
        self.entity_id, self.start, self.end, self.err = entity_id, start, end, err
        super().__init__(
            f"the Recorder database cannot be read for {entity_id} between {_day(start)} and {_day(end)} ({err}). "
            "Home Assistant's Recorder database may need a repair; the last applied model stays")


def _day(t) -> str:
    return t.strftime("%Y-%m-%d %H:%M") if isinstance(t, datetime) else str(t)


def _db_error(err: BaseException) -> bool:
    """A database read error (sqlite3, or SQLAlchemy wrapping one), not a programming error."""
    import sqlite3
    e: BaseException | None = err
    for _ in range(4):
        if e is None:
            return False
        if isinstance(e, sqlite3.DatabaseError) or type(e).__name__ in ("DatabaseError", "OperationalError",
                                                                          "DataError", "InterfaceError"):
            return True
        e = getattr(e, "orig", None) or e.__cause__
    return False


# the shortest recent stretch tried for a sensor whose older statistics cannot be read
_MIN_SPAN = {"5minute": timedelta(hours=1), "hour": timedelta(days=1), "day": timedelta(days=7)}


async def room_average(hass, entity_id: str | None, days: int = 7) -> float | None:
    """The mean of a temperature sensor over the last days; None without statistics."""
    if not entity_id:
        return None
    from homeassistant.util import dt as dt_util
    now = dt_util.utcnow()
    try:
        rows = (await read_stats(hass, now - timedelta(days=days), now, {entity_id}, "hour")).get(entity_id) or []
    except Exception:  # noqa: BLE001 - only a suggestion in the setup: never fail it
        return None
    means = [row["mean"] for row in rows if row.get("mean") is not None]
    return sum(means) / len(means) if means else None


async def read_stats(hass, start, end, ids: set, period: str, report: list | None = None) -> dict:
    """statistics_during_period, robust to a damaged part of the Recorder database (issue #8): when the one read
    fails with a database error, every sensor is read on its own; a sensor that fails is read again over ever
    shorter recent stretches (half the window each time) and its readable start goes into report
    ({"entity", "start", "end", "readable_from", "error"}). No readable stretch at all: RecorderUnreadable."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period
    rec = get_instance(hass)
    types = {"mean", "min", "max", "change"}

    async def read(a, b, eids):
        return await rec.async_add_executor_job(statistics_during_period, hass, a, b, set(eids), period, None, types)

    try:
        return await read(start, end, ids)
    except Exception as err:  # noqa: BLE001 - only database errors are handled; the rest is raised
        if not _db_error(err):
            raise
        _LOGGER.warning("Recorder: statistics %s–%s could not be read (%s); reading each sensor on its own",
                        _day(start), _day(end), err)
    out: dict = {}
    for eid in sorted(ids):
        try:
            out.update(await read(start, end, [eid]))
            continue
        except Exception as err:  # noqa: BLE001
            if not _db_error(err):
                raise
            first = err
        span, got = (end - start) / 2, None
        while span >= _MIN_SPAN.get(period, timedelta(days=1)):
            try:
                got = await read(end - span, end, [eid])
                break
            except Exception as err:  # noqa: BLE001
                if not _db_error(err):
                    raise
                span /= 2
        if got is None:
            raise RecorderUnreadable(eid, start, end, first) from first
        out.update(got)
        _LOGGER.warning("Recorder: %s cannot be read before %s (%s); only the period after it is used",
                        eid, _day(end - span), first)
        if report is not None:
            report.append({"entity": eid, "start": start, "end": end, "readable_from": end - span, "error": str(first)})
    return out


def unreadable_note(report: list | None) -> str:
    """The fit message's note for sensors whose older Recorder statistics could not be read: which, and from when the
    fit used the history ("" when none). Such a fit is not applied automatically (fit_run._fit_finish)."""
    if not report:
        return ""
    ents = sorted({x["entity"] for x in report})
    since = max(x["readable_from"] for x in report)
    return (f"Recorder database partly unreadable ({', '.join(ents)}): fitted only from {_day(since)} on; "
            "check the result and use it with *Use the learned values*; Home Assistant's Recorder database may need a "
            "repair")


async def read_rows(hass, sources: dict, keys, start, end, period: str,
                    report: list | None = None, fill: tuple = ()) -> tuple[list[dict], list[str]]:
    """Rows per period from the Recorder's statistics. A sensor whose older statistics cannot be read (report: see
    read_stats) shortens the whole result to where every sensor reads: a missing value there is never taken as off
    (e.g. the boiler's activity), the period simply is not used. The sensors are read READ_TOGETHER at a time, each
    group into the rows before the next (400 days of 25 sensors at once took 150 MB, #141), and the rows are built in
    the executor (#80: they held Home Assistant's event loop for seconds on small hardware). fill: fields every row
    has (None)."""
    ids = {k: v for k, v in sources.items() if v and k in keys}
    legacy = ids.get(SRC_HEAT) == HOUSE_HEAT_POWER_ENTITY       # the house heat before its own sensor existed
    built = _Rows(period, {key: _unit(hass, key, eid) for key, eid in ids.items()})
    rep: list = []
    entities = list(dict.fromkeys(ids.values()))
    for i in range(0, len(entities), READ_TOGETHER):
        some = entities[i:i + READ_TOGETHER]
        with_old = legacy and HOUSE_HEAT_POWER_ENTITY in some
        stats = await read_stats(hass, start, end, {*some, HEAT_POWER_ENTITY} if with_old else set(some), period, rep)
        await hass.async_add_executor_job(built.add, stats, {k: e for k, e in ids.items() if e in some}, with_old)
        del stats
    if rep and report is not None:
        report.extend(rep)
    since = max((_seconds(x["readable_from"]) for x in rep), default=None)
    return await hass.async_add_executor_job(built.finish, ids, since, fill)


def _unit(hass, key: str, entity_id: str) -> tuple[str, float | None]:
    """(kind, factor) of a source's statistics, a factor None: a unit that cannot be used. It needs Home Assistant's
    states: on the event loop."""
    if key in POWER_SOURCES:
        return source_kind(hass, entity_id)
    if key == _hm.SRC_M_FLOW:                          # the heat meter's flow: l/min (from l/h, m³/h, ...)
        st = hass.states.get(entity_id)
        return "power", _hm.flow_factor(st.attributes.get("unit_of_measurement") if st else None)
    return "power", 1.0


def _low(r: dict) -> float | None:
    return None if r.get("min") is None else float(r["min"])


def _high(r: dict) -> float | None:
    return None if r.get("max") is None else float(r["max"])


def _span(r: dict) -> float | None:
    low, high = _low(r), _high(r)
    return None if low is None or high is None else high - low


# what a row takes from a source besides its mean: {source: {field: from the statistic}}
_MORE = {SRC_FREQ: {"fmin": _low, "fmax": _high},       # they tell whether it ran all period
         SRC_OUTLET: {"flow_min": _low},                # a defrost pulls it below the inlet
         SRC_HEATER_H: {"heater": lambda r: (_span(r) or 0.0) > HEATER_MIN_H},       # hours went up: the heater ran
         SRC_OUT_HP: {"hp_jump": _span},                # it moved: the alternative sensor switched, or a defrost
         SRC_PUMP_SPEED: {"prpm_max": _high},           # 0: the pump stood still all period, the flow sensor's zero
         SRC_HP_PRESSURE: {"hp_p_min": _low},           # a defrost or a stop pulls it down
         SRC_TANK_TEMP: {"tank_rng": _span},            # a reheat (or a tap) moves it
         SRC_VALVE: {"valve_max": _high}}               # on the tank at any time in the period


class _Rows:
    """The Recorder's statistics as rows per period (read_rows; no Home Assistant here): add() per group of
    sensors, then finish() once."""

    def __init__(self, period: str, units: dict) -> None:
        """units: {source: _unit()}."""
        self.period_h = {"5minute": 1 / 12, "hour": 1.0, "day": 24.0}.get(period, 1.0)
        self.units = units
        self.by_ts: dict[int, dict] = {}
        self.last: dict[str, float] = {}               # per sensor its last statistic

    def add(self, stats: dict, ids: dict, legacy: bool = False) -> None:
        """The statistics of these sources ({source: sensor})."""
        if legacy:
            stats = {**stats, HOUSE_HEAT_POWER_ENTITY: house_heat_stats(stats.get(HOUSE_HEAT_POWER_ENTITY) or [],
                                                                        stats.get(HEAT_POWER_ENTITY) or [])}
        for key, eid in ids.items():
            rows = stats.get(eid) or []
            if rows:
                self.last[eid] = max(start_ts(r) for r in rows)
            kind, factor = self.units[key]
            if factor is None:
                continue
            name, more = ROW_KEYS[key], _MORE.get(key, {})
            for r in rows:
                d = self.by_ts.setdefault(int(start_ts(r)), {})
                if kind == "energy":                   # S0 / energy meter: change per period → kW
                    change = r.get("change")
                    if change is not None and float(change) >= 0:
                        d[name] = float(change) * factor / self.period_h
                    continue
                m = r.get("mean")
                if key == SRC_BOILER_ACTIVE and r.get("max") is not None:    # any activity in the period counts
                    m = r["max"]
                if m is not None:
                    d[name] = float(m) * factor
                for field, take in more.items():
                    d[field] = take(r)

    def finish(self, ids: dict, since: float | None, fill: tuple) -> tuple[list[dict], list[str]]:
        """(the rows from since on, the sensors without statistics there). The rows are moved out of here."""
        missing = [eid for key, eid in ids.items()
                   if self.units[key][1] is None or eid not in self.last
                   or (since is not None and self.last[eid] < since)]
        names = dict.fromkeys([*(ROW_KEYS[k] for k in ids),
                               *(f for k, more in _MORE.items() if k in ids for f in more), *fill])
        rows = []
        for ts in sorted(self.by_ts):
            d = self.by_ts.pop(ts)
            if since is None or ts >= since:
                rows.append({"ts": ts, **{name: d.get(name) for name in names}})
        return rows, missing


def _seconds(t) -> float:
    return t.timestamp() if isinstance(t, datetime) else float(t)


def start_ts(r: dict) -> float:
    """When a statistic's period starts."""
    return _seconds(r.get("start"))


def house_heat_stats(house: list[dict], heat: list[dict]) -> list[dict]:
    """The House heat power's statistics, completed before its first one by the Heat power's: until 0.28 that sensor
    held the heat into the house (0 while heating the tank), the same meaning; from the House heat power's first
    statistic on (the update) only its own count."""
    first = min((start_ts(r) for r in house), default=None)
    old = [r for r in heat if first is None or start_ts(r) < first]
    return sorted(old + list(house), key=start_ts)


def last_hour_end() -> datetime:
    """The end of the last whole hour: the newest hourly statistics."""
    from homeassistant.util import dt as dt_util
    return dt_util.utcnow().replace(minute=0, second=0, microsecond=0)


def _last_5min_end() -> datetime:
    from homeassistant.util import dt as dt_util
    end = dt_util.utcnow()
    return end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)


async def fetch_rows(hass, sources: dict, days: int, report: list | None = None) -> tuple[list[dict], list[str]]:
    """Hourly rows for the fit, plus the list of sources that have no statistics (report: sensors whose older
    statistics could not be read, see read_stats)."""
    end = last_hour_end()
    rows, missing = await read_rows(hass, sources, FIT_KEYS, end - timedelta(days=int(days)), end, "hour", report,
                                 tuple(ROW_KEYS.values()))
    return rows, missing


async def fetch_rows_5min_house(hass, sources: dict, days: float, house_heat: str | None = None,
                                ratio: float = 1.0) -> list[dict]:
    """5-minute rows (short-term statistics, all there are in `days`) for the drop after the heat stops: room,
    outdoor, wind, sun, heat, the planned boiler heat. With house_heat (an entity) its heat is used where it was
    recorded, the source's heat × ratio before that (as the hourly fit does)."""
    end = _last_5min_end()
    start = end - timedelta(days=days)
    rows, _ = await read_rows(hass, sources, {SRC_ROOM, SRC_OUTDOOR, SRC_HEAT, SRC_BOILER_HEAT,
                                           SRC_OUTLET, SRC_INLET, SRC_FREQ, SRC_DHW, SRC_BOILER_ACTIVE, SRC_PUMP,
                                           SRC_PUMP_SPEED, *_hm.METER_SOURCES},
                           start, end, "5minute")
    for r in rows:
        for k in ("room", "out", "wind", "irr", "q", "boiler", "flow", "inlet", "flow_min", "f", "dhw", "bact"):
            r.setdefault(k, None)
        if r["q"] is not None and house_heat:
            r["q"] *= ratio
    if house_heat:
        net, _ = await read_rows(hass, {**sources, SRC_HEAT: house_heat}, {SRC_HEAT}, start, end, "5minute")
        nq = {r["ts"]: r.get("q") for r in net}
        for r in rows:
            if nq.get(r["ts"]) is not None:
                r["q"] = nq[r["ts"]]
                r["q_house"] = True                       # the integration's own heat power (correct_rows)
    return rows


async def fetch_rows_5min(hass, sources: dict, report: list | None = None) -> list[dict]:
    """5-minute rows (short-term statistics, kept ~10 days) for the start-up profile."""
    if not sources.get(SRC_FREQ):
        return []
    end = _last_5min_end()
    rows, _ = await read_rows(hass, sources, {SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_FREQ, SRC_HP_PRESSURE, SRC_PUMP,
                                           SRC_PUMP_SPEED,
                                           SRC_OUTLET, SRC_INLET, SRC_HEX_OUT, SRC_OUTDOOR, *_hm.METER_SOURCES},
                           end - timedelta(days=FIVE_MIN_DAYS), end, "5minute", report)
    return rows


async def fetch_rows_5min_tank(hass, sources: dict, days: float) -> list[dict]:
    """5-minute rows (short-term statistics, all there are in `days`) for the tank model (models/tank_model.py): ts,
    tank (°C, TOP10), tank_set (the Tank target), tank_delta, dhw (kW of hot-water heat, TOP40), dhw_pel (kW of
    hot-water electricity, TOP41), f (the compressor frequency, TOP8), out and mode (the run mode's state in the
    period's middle, from the state history: it has no statistics). [] without the tank temperature."""
    if not sources.get(SRC_TANK_TEMP):
        return []
    end = _last_5min_end()
    rows, _ = await read_rows(hass, sources, set(TANK_KEYS), end - timedelta(days=days), end, "5minute")
    states = await fetch_states(hass, sources.get(SRC_TANK_RUN_MODE), end - timedelta(days=days + 30), end)
    i, cur = 0, None
    for r in rows:
        for k in ("tank", "tank_set", "tank_delta", "dhw", "dhw_pel", "f", "out"):
            r.setdefault(k, None)
        while i < len(states) and states[i][0] <= r["ts"] + ROW_S / 2:
            cur, i = states[i][1], i + 1
        r["mode"] = cur
    return rows


async def state_history(hass, entities: list[str], start, end) -> dict[str, list] | None:
    """{entity: its states} from the recorder's state history, the state at start first; None without a recorder. An
    error reading it is raised."""
    from homeassistant.components.recorder import get_instance, history
    rec = get_instance(hass)
    if rec is None:
        return None
    return await rec.async_add_executor_job(partial(history.get_significant_states, hass, start, end, entities,
                                                    None, True, False, False, False)) or {}


async def fetch_states(hass, entity_id: str | None, start, end) -> list[tuple[float, str]]:
    """[(ts, state), ...] of an entity from the recorder's state history (for states without statistics, like a
    mode), the state at start first; [] without the entity or when the recorder cannot be read."""
    if not entity_id:
        return []
    try:
        res = await state_history(hass, [entity_id], start, end)
    except Exception as err:  # noqa: BLE001 - the runs are then learned without their mode
        _LOGGER.warning("State history of %s not read: %s", entity_id, err)
        return []
    out = []
    for st in (res or {}).get(entity_id, []):
        t = getattr(st, "last_updated", None) or getattr(st, "last_changed", None)
        if t is not None:
            out.append((t.timestamp(), str(st.state)))
    return sorted(out)


# ============================================================================ 5-minute rows for the measured saving
# The measured saving (history/saving.py) reads per day 5-minute rows in these fields (lists, ts the slot's end) from
# the recorder's 5-minute statistics (kept purge_keep_days, default 10): HeishaOpt keeps no history file of its own.
# tank, tank_delta, dhw_pel: the hot-water tank (ADR-0012 stage 3): its temperature (TOP10), the reheat delta (TOP22)
# and a run's electricity (TOP41); None without those sources
FIELDS = ["ts", "room", "out", "wind", "irr", "heat", "elec", "dhw", "rh", "boiler", "bact", "tank", "tank_delta",
          "dhw_pel"]
DHW_ON_KW = CFG["statistics"]["dhw_on_kw"]   # kW of hot-water heat in a 5-minute slot: the slot counts as hot water


async def fetch_saving_rows(hass, sources: dict, start, end, house_heat: str | None = None,
                            weather=None) -> list[list]:
    """The measured saving's 5-minute rows (FIELDS) between start and end (datetimes) from the recorder: the room,
    the outdoor temperature, wind, sun, the house heat (house_heat: the integration's own house heat sensor), the heat
    pump's electricity, hot water (1 while the tank is heated), humidity, a second heat source's heat and activity, and
    the tank's temperature, reheat delta and run electricity (where sourced).
    weather (history/weather_history.WeatherHistory): Open-Meteo's outdoor temperature, wind, sun and humidity where it
    covers the rows (the only source of wind, sun and humidity); elsewhere the heat pump's outdoor sensor."""
    keys = {SRC_ROOM, SRC_OUTDOOR, SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_BOILER_HEAT, SRC_BOILER_ACTIVE, SRC_TANK_TEMP,
            SRC_TANK_DELTA, SRC_TANK_ELEC}
    rows, _ = await read_rows(hass, {**sources, **({SRC_HEAT: house_heat} if house_heat else {})}, keys, start, end,
                           "5minute")
    if weather is not None:
        weather.apply(rows, ROW_S)
    out = []
    for r in rows:
        dhw = r.get("dhw")
        out.append([r["ts"] + ROW_S, r.get("room"), r.get("out"), r.get("wind"), r.get("irr"), r.get("q"), r.get("pel"),
                    None if dhw is None else (1.0 if dhw > DHW_ON_KW else 0.0), r.get("rh"), r.get("boiler"),
                    r.get("bact"), r.get("tank"), r.get("tank_delta"), r.get("dhw_pel")])
    return out
