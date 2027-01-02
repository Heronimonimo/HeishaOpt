"""*Diagnostics for an issue* (the panel's Contribute tab): one file to attach to a GitHub issue, with what Download
diagnostics has (diagnostics.py) plus the last 7 days: the Recorder's 5-minute statistics of the sources HeishaOpt reads
(a counter as its change per 5 minutes), the state history of the sources without statistics (defrost, the three-way
valve, the water target sent, the switches), the prices HeishaOpt logged, the write log (history/write_log.py), the
current plan and the steering's state now; with a buffer tank its own sensors too (#186); and per hour the last 60 days
of what the House model learns from (HOURLY: a fit can be repeated on it, #117). The panel packs it (.json.gz) and the
user attaches it to the issue by hand: GitHub takes no file through a new-issue link, and nothing is sent anywhere else.

Privacy (the issues are public): no location, no HeishaMon address or device, no entity ids: every entity id is replaced
by its role (such as <outlet> or <room>), any other by <entity>; the hourly weather is rounded (WEATHER_STEP), so 60
days of them do not point to a place; the panel says before the download that room temperature and energy use show when
people are home."""
from __future__ import annotations

import logging
import re
import time as _time
from datetime import datetime, timedelta, timezone

from ..config import CFG
from ..const import SRC_OUTDOOR
from ..models.rounding import rnd
from ..models.units import ROW_S

_LOGGER = logging.getLogger(__name__)

FORMAT = 1
_C = CFG["diagnostics"]
DAYS = _C["state_days"]
HOURLY_DAYS = _C["hourly_days"]   # days of hourly rows: more than the House model's 40 heating days
# the hourly columns: name in the file -> (row key of history/recorder, decimals, what it is); outdoor_hp is the heat
# pump's own outdoor reading (some 6 K too low while the alternative outdoor sensor is on), outdoor_weather Open-Meteo's
# temperature, which the House model learns from (empty where the weather history has none: the fit then takes the heat
# pump's); heat_kw, outlet, inlet and flow_lpm are always HeishaMon's, meter_* the heat meter's (history/heat_meter.py),
# which the fit takes instead where it has them; without a meter those columns are left out
HOURLY = {"room": ("room", 2), "outdoor_hp": ("hp_out", 1), "outdoor_weather": ("out_weather", 0), "heat_kw": ("q", 3),
          "house_heat_kw": ("q_house_kw", 3),
          "elec_kw": ("pel", 3), "dhw_kw": ("dhw", 3), "outlet": ("flow", 2), "inlet": ("inlet", 2),
          "flow_lpm": ("lpm", 2),
          "meter_heat_kw": ("m_q", 3), "meter_outlet": ("m_flow", 2), "meter_inlet": ("m_inlet", 2),
          "meter_lpm": ("m_lpm", 2),
          "hz": ("f", 1), "boiler_kw": ("boiler", 2), "sun_wm2": ("irr", 0), "wind_kmh": ("wind", 0)}
WEATHER_STEP = _C["weather_step"]
# what the columns hold: a counter (a meter in kWh, operating hours; state_class total / total_increasing) as the change
# per 5 minutes, all else as the 5-minute mean
_COUNTER_UNITS = ("wh", "kwh", "mwh", "h", "m³", "m3")
# HeishaMon's value for a sensor the unit does not have (a tank temperature without a tank)
NOT_INSTALLED = -128
STATE_MAX = _C["state_max"]   # state changes kept per source (the last ones)
_EID = re.compile(r"\b(?:sensor|binary_sensor|number|switch|select|input_number|input_boolean|input_select|climate|"
                  r"water_heater|weather|text|button)\.[a-z0-9_]+")
REDACT_KEYS = {"heishamon_host", "heishamon_device"}


def _val(v) -> float | None:
    """A number from the Recorder, at the precision of a fitted parameter (the columns hold many kinds); None if not
    one."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return rnd(f, "parameter") if f == f else None


def is_counter(unit, state_class) -> bool:
    return str(state_class or "") in ("total", "total_increasing") or str(unit or "").strip().lower() in _COUNTER_UNITS


def columns(sources: dict, stats: dict, start: float, end: float, units: dict, counters: set | None = None) -> dict:
    """The 5-minute series as columns on one time grid (pure: the tests use it). sources: role -> entity id; stats:
    entity id -> the Recorder's rows; units: entity id -> unit; counters: the entity ids read as their change. {"ts":
    [...], "<role>": [...], "units": {role: unit}, "kind": {role: "mean" | "change"}}; a role without rows, or with only
    HeishaMon's not-installed value (-128), is left out."""
    t0 = int(start // ROW_S * ROW_S)
    n = max(0, int((end - t0) // ROW_S))
    grid = [t0 + i * ROW_S for i in range(n)]
    pos = {t: i for i, t in enumerate(grid)}
    out: dict = {"ts": grid, "units": {}, "kind": {}}
    for role, eid in sorted(sources.items()):
        rows = stats.get(eid) or []
        if not rows:
            continue
        unit = units.get(eid)
        meter = eid in counters if counters is not None else is_counter(unit, None)
        col = [None] * n
        got = False
        for r in rows:
            ts = r.get("start")
            ts = ts.timestamp() if isinstance(ts, datetime) else _val(ts)
            i = pos.get(int(ts // ROW_S * ROW_S)) if ts is not None else None
            if i is None:
                continue
            v = _val(r.get("change") if meter else r.get("mean"))
            if v is not None:
                col[i], got = v, True
        if got and any(v is not None and v != NOT_INSTALLED for v in col):
            out[role] = col
            out["units"][role] = unit
            out["kind"][role] = "change" if meter else "mean"
    return out


def hourly_columns(rows: list[dict], house: dict | None = None) -> dict | None:
    """The hourly rows (recorder.fetch_rows, with the weather history applied) as columns (pure: the tests
    use it). house: {ts: the house heat power, kW}. A column without a value is left out; None without rows."""
    if not rows:
        return None
    out: dict = {"ts": [int(r["ts"]) for r in rows]}
    for name, (key, nd) in HOURLY.items():
        col = [(house or {}).get(r["ts"]) if key == "q_house_kw" else r.get(key) for r in rows]
        step = WEATHER_STEP.get(name)
        col = [None if not isinstance(v, (int, float)) or v != v else
               int(step * round(v / step)) if step else float(f"{v:.{nd}f}") for v in col]
        if any(v is not None for v in col):
            out[name] = col
    return out


async def _hourly(hass, coord) -> dict | None:
    """The last HOURLY_DAYS of hourly rows as columns."""
    from ..const import SRC_HEAT
    from ..history.recorder import HOUSE_HEAT_POWER_ENTITY, fetch_rows
    src = dict(coord.sources or {})
    rows, _ = await fetch_rows(hass, src, HOURLY_DAYS)
    house, _ = await fetch_rows(hass, {SRC_HEAT: HOUSE_HEAT_POWER_ENTITY}, HOURLY_DAYS)
    wx = getattr(coord, "wx_hist", None)
    oh = getattr(coord, "other_heat", None)
    # the Other heat sources' hours
    extra = await oh.history_columns(rows) if oh is not None and rows and oh.sources() else {}

    def work():
        if wx is not None:
            wx.apply(rows, 3600.0)
        for r in rows:
            # the weather history covers this hour (else out is the heat pump's reading)
            if "out_sensor" in r:
                r["out_weather"] = r["out"]
        cols = hourly_columns(rows, {r["ts"]: r["q"] for r in house if r.get("q") is not None})
        return cols if cols is None else {**cols, **extra}
    return await hass.async_add_executor_job(work)


def redact(obj, roles: dict):
    """Every entity id in obj (keys and strings, nested) replaced by <its role>, any other by <entity>; the HeishaMon
    address and device left out (pure: the tests use it). roles: entity id -> role."""
    order = sorted(roles, key=len, reverse=True)

    def s(x: str) -> str:
        for eid in order:
            if eid in x:
                x = x.replace(eid, f"<{roles[eid]}>")
        return _EID.sub("<entity>", x)

    def w(o):
        if isinstance(o, dict):
            return {s(str(k)): ("**redacted**" if k in REDACT_KEYS else w(v)) for k, v in o.items()}
        if isinstance(o, list):
            return [w(v) for v in o]
        return s(o) if isinstance(o, str) else o
    return w(obj)


def states_compact(rows: list, start: float) -> list:
    """[(ts, state), ...] as [[seconds from start, state], ...], a number as a number, the last STATE_MAX (pure)."""
    out = []
    for ts, st in rows[-STATE_MAX:]:
        v = _val(st)
        out.append([rnd(max(0.0, ts - start), "duration"), v if v is not None else st])
    return out


def plan_columns(steps: list) -> dict | None:
    """The plan's 15-minute steps as columns (the union of their fields; numbers at a parameter's precision; pure)."""
    if not steps:
        return None
    keys = sorted({k for st in steps if isinstance(st, dict) for k, v in st.items()
                   if isinstance(v, (int, float, str, bool)) or v is None})
    return {k: [(_val(st.get(k)) if isinstance(st.get(k), (int, float)) and not isinstance(st.get(k), bool)
                 else st.get(k))
                for st in steps] for k in keys}


async def _buffer(hass, coord, start: float, now: float) -> tuple[dict, dict | None]:
    """({name: entity id} of the buffer tank's sensors, what the file says about it) when the heat pump had a buffer
    tank set at any time since start, else ({}, None). missing: the sensors without an entity (switched off in the
    HeishaMon integration)."""
    from ..history.recorder import fetch_states
    ents = coord.heishamon.buffer_entities()
    eid = ents["buffer_installed"]
    if not eid:
        return {}, None
    on = hass.states.get(eid).state == "on"
    if not on:
        rows = await fetch_states(hass, eid, datetime.fromtimestamp(start, timezone.utc),
                                  datetime.fromtimestamp(now, timezone.utc))
        if not any(v == "on" for _, v in rows):
            return {}, None
    return ({k: v for k, v in ents.items() if v},
            {"on": on, "offset_k": coord.heishamon.buffer_offset(), "missing": [k for k, v in ents.items() if not v]})


def _sensor_sources(sources: dict) -> dict:
    """role -> entity id for the sources with statistics (sensors); the outdoor history is the heat pump's own
    sensor."""
    return {k: v for k, v in sources.items()
            if isinstance(v, str) and v.startswith("sensor.") and k != SRC_OUTDOOR}


async def async_build(hass, entry) -> dict:
    from ..diagnostics import _clean, diagnostics
    from ..history.recorder import fetch_states, read_stats
    coord = getattr(entry, "runtime_data", None)
    now = _time.time()
    start = now - DAYS * 86400
    out: dict = {"format": FORMAT, "made": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds"),
                 "days": DAYS, "diagnostics": diagnostics(coord, entry)}
    # no entity ids in a public issue: the roles in use (and every entity id replaced by its role, at the end)
    out["diagnostics"]["sources"] = sorted((coord.sources or {}).keys()) if coord is not None else []
    roles = {v: k for k, v in (getattr(entry, "options", None) or {}).items() if isinstance(v, str)
             and _EID.fullmatch(v)}
    if coord is None:
        return redact(out, roles)
    sources = dict(coord.sources or {})
    try:
        buffer, out["buffer_tank"] = await _buffer(hass, coord, start, now)
        sources = {**buffer, **sources}
    except Exception as err:  # noqa: BLE001
        out["buffer_tank"], out["buffer_tank_error"] = None, str(err)
    roles.update({v: k for k, v in sources.items() if isinstance(v, str) and _EID.fullmatch(v)})
    out["write_log"] = coord.write_log.since(start)
    out["steering_now"] = _clean(getattr(coord.live, "target_info", None) or {})
    out["steering_reason"] = getattr(coord.steer, "target_reason", None)
    out["controller_log"] = _clean(list(coord.live.controller.log)) if getattr(coord.live, "controller", None) else []
    try:                                       # the current plan, as columns
        out["plan"] = plan_columns(coord.planner.plan.steps if coord.planner.plan else [])
    except Exception as err:  # noqa: BLE001
        out["plan"], out["plan_error"] = None, str(err)
    try:                                       # the all-in prices HeishaOpt logged (history/saving.py), the last 7 days
        tr = (hass.data.get("wp_optimizer_saving") or {}).get(entry.entry_id)
        out["prices"] = sorted([[float(k), v[0], v[1]] for k, v in (getattr(tr, "prices", None) or {}).items()
                                if float(k) >= start]) or None
    except Exception as err:  # noqa: BLE001
        out["prices"], out["prices_error"] = None, str(err)
    src = _sensor_sources(sources)
    units, counters = {}, set()
    for eid in src.values():
        st = hass.states.get(eid)
        a = st.attributes if st is not None else {}
        units[eid] = a.get("unit_of_measurement")
        if is_counter(a.get("unit_of_measurement"), a.get("state_class")):
            counters.add(eid)
    try:
        a = datetime.fromtimestamp(start, timezone.utc)
        b = datetime.fromtimestamp(now, timezone.utc) + timedelta(minutes=5)
        report: list = []
        stats = await read_stats(hass, a, b, set(src.values()), "5minute", report)
        out["series"] = columns(src, stats, start, now, units, counters)
        if report:
            out["series_note"] = [{"role": next((k for k, v in src.items() if v == r["entity"]), "?"),
                                   "readable_from": str(r["readable_from"])} for r in report]
    except Exception as err:  # noqa: BLE001 - the rest of the file is still worth attaching
        _LOGGER.warning("Diagnostics for an issue: the 5-minute statistics could not be read: %s", err)
        out["series"] = None
        out["series_error"] = str(err)
    try:                                       # the hours the House model learns from
        out["hourly"] = await _hourly(hass, coord)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Diagnostics for an issue: the hourly statistics could not be read: %s", err)
        out["hourly"], out["hourly_error"] = None, str(err)
    # the state history of the sources without 5-minute statistics: defrost, the three-way valve, the water target sent,
    # the switches and selects (as [seconds from the start, state] changes)
    have = set((out.get("series") or {}).keys())
    a = datetime.fromtimestamp(start, timezone.utc)
    b = datetime.fromtimestamp(now, timezone.utc)
    states: dict = {}
    for role, eid in sorted(sources.items()):
        if role in have or role in _NO_STATES or not isinstance(eid, str) or "." not in eid:
            continue
        rows = await fetch_states(hass, eid, a, b)
        if rows:
            states[role] = states_compact(rows, start)
    out["states"] = {"start": start, "changes": states}
    return redact(out, roles)


_NO_STATES = {"model", "price", SRC_OUTDOOR}      # the model (in the diagnostics), the price (logged), a duplicate
