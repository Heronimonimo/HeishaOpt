"""Coordinator mixin: the unit map of this Model (ADR-0009: downloaded per Model, mapfile.py), the Unit outdoor offset
and the live comparison of the map's electricity with the measured one.

The heat pump's numbers come only from the unit map; a Model without one is not supported (no plan). The map is
never fitted or scaled locally (no unit level factor).

  Unit outdoor offset  per hour of the day, the median of (the unit's own outdoor reading − the outdoor temperature the
                       forecast predicts) over the last 30 days; after a jump (a menu change or a moved sensor) only the
                       days since count. Model-free. The plan looks up Frequency limits at forecast + offset.

The live comparison of the map's electricity with the measured one is always on."""
from __future__ import annotations

import logging
import statistics as S
import time as _time
from typing import Callable, Iterable

from . import mapfile as MF
from . import unitmap as UM
from .const import SRC_FREQ, SRC_HUMIDITY, SRC_OUTDOOR, SRC_OUTLET
from .measured_history import FIELDS as HIST_FIELDS, pump_kw

_LOGGER = logging.getLogger(__name__)

UPDATE_S = 86400             # the outdoor offset is updated once a day
RETRY_S = 3600               # without an update yet: try again at most this often
EVAL_S = 60                  # the live comparison: one model evaluation per minute (in the executor)
TRACK_S = 86400              # the live comparison keeps a day
MIN_HEAT_KW = 0.3
MIN_HZ = 16.0
MIN_LPM = 5.0
SWITCH_SETTLE_S = 600        # s: the live comparison waits this long after the valve switched (house ↔ tank)
WINDOW_DAYS = 30             # the outdoor offset uses the last 30 days
JUMP_K = 2.0                 # K: two days in a row this far from the period's median: the outdoor offset jumped
MIN_ROWS_HOUR = 6            # 5-minute rows per hour of the day before that hour has its own offset


# ============================================================================================ pure calculations
def history_rows(rows: Iterable[list]) -> list[dict]:
    """The integration's own 5-minute history rows (lists in measured_history.FIELDS order) as dicts."""
    return [dict(zip(HIST_FIELDS, r)) for r in rows]


def outdoor_offset(rows: list[dict], day_of: Callable[[float], str], hour_of: Callable[[float], int],
                   today: str) -> dict:
    """The Unit outdoor offset from the own 5-minute history: the unit's own reading (hp_out) − the outdoor temperature
    (out), on the periods without the alternative sensor (it lowers the reading on purpose; its own offset is reported
    apart). Daily medians over the last WINDOW_DAYS days; a jump (two days in a row more than JUMP_K from the median
    of the days before) starts a new period. → {value (all hours), by_hour {h: K}, days, jump, alternative}"""
    per_day: dict[str, list[tuple[int, float]]] = {}
    alt_d: list[float] = []
    for r in rows:
        a, b = r.get("hp_out"), r.get("out")
        if a is None or b is None:
            continue
        d = day_of(r["ts"])
        if d >= today:
            continue
        if (r.get("alt") or 0.0) >= 0.5:
            alt_d.append(a - b)
            continue
        per_day.setdefault(d, []).append((hour_of(r["ts"]), a - b))
    days = sorted(per_day)[-WINDOW_DAYS:]
    med = {d: S.median(x for _, x in per_day[d]) for d in days}
    start, jump = 0, None
    for i in range(1, len(days)):
        base = S.median(med[d] for d in days[start:i])
        if abs(med[days[i]] - base) > JUMP_K and i + 1 < len(days) and abs(med[days[i + 1]] - base) > JUMP_K:
            start, jump = i, days[i]
    use = days[start:]
    if not use:
        return {"value": None, "by_hour": {}, "days": 0, "jump": jump, "alternative": None}
    vals = [x for d in use for x in per_day[d]]
    allv = S.median(x for _, x in vals)
    hours: dict[int, list[float]] = {}
    for h, x in vals:
        hours.setdefault(h, []).append(x)
    by_hour = {h: round(S.median(v), 2) if len(v) >= MIN_ROWS_HOUR else round(allv, 2) for h, v in sorted(hours.items())}
    return {"value": round(allv, 2), "by_hour": by_hour, "days": len(use), "jump": jump,
            "alternative": round(S.median(alt_d), 2) if len(alt_d) >= MIN_ROWS_HOUR else None}


def power_for_heat(u, q: float, flow_t: float, lpm: float, air: float, rh: float | None) -> tuple[float, float] | None:
    """(kW electricity incl. the pump and the electronics, Hz) for the measured heat q (kW) at outlet flow_t, flow lpm
    and outdoor air from the unit map (mapfile.MapUnit), the plan's way round; None when the map has no such point."""
    hz, e = u.by_heat(q, air, flow_t, rh, lpm=lpm)
    return (e, hz) if e else None


def _integration_version() -> str:
    import json
    import os
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "manifest.json"), encoding="utf-8") as f:
            return json.load(f).get("version", "?")
    except (OSError, ValueError):
        return "?"


# ============================================================================================ the coordinator part
class UnitMixin:
    def _unit_init(self) -> None:
        self.unit_offset: dict = {}
        self._unit_busy = False
        self._unit_at = 0.0
        self._unit_note = "not computed yet"
        self._track: list[tuple] = []          # (ts, model kW, measured kW, model Hz, measured Hz)
        self._track_busy = False
        self._track_at = 0.0
        self._track_last: dict | None = None
        self._track_tank, self._track_switch_at = False, 0.0
        self.unit_mapfile = None               # the downloaded unit map of this Model (mapfile.MapUnit), not stored
        self._mapfile_note = "no unit map loaded"

    # ---------------------------------------------------------------------------------------------- the outdoor offset
    def _day_of(self, ts: float) -> str:
        from homeassistant.util import dt as dt_util
        return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date().isoformat()

    def _hour_of(self, ts: float) -> int:
        from homeassistant.util import dt as dt_util
        return dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour

    def unit_outdoor_offset(self, ts: float | None = None) -> float | None:
        """K to add to the forecast's outdoor temperature for the unit's own reading at that hour (Frequency limits)."""
        o = self.unit_offset or {}
        if o.get("value") is None:
            return None
        h = self._hour_of(ts if ts is not None else _time.time())
        return (o.get("by_hour") or {}).get(h, (o.get("by_hour") or {}).get(str(h), o["value"]))

    def unit_stored(self) -> dict:
        return {"offset": self.unit_offset, "at": self._unit_at}

    def unit_load(self, data: dict | None) -> None:
        if not isinstance(data, dict):
            return
        if isinstance(data.get("offset"), dict):
            self.unit_offset = data["offset"]
        self._unit_at = float(data.get("at") or 0.0)   # (an old "grid" of the fitted model is ignored)

    async def async_update_unit(self, force: bool = False) -> None:
        """The Unit outdoor offset from the own 5-minute history (daily, in the executor) and the unit map. Never
        breaks the integration."""
        if self._unit_busy:
            return
        now = _time.time()
        if not force and now - self._unit_at < UPDATE_S:
            return
        self._resolve_model()                          # (not resolve_model: that schedules this update on a change)
        self._unit_busy = True
        try:
            own = history_rows(getattr(self, "mhist").rows)
            self.unit_offset = await self.hass.async_add_executor_job(outdoor_offset, own, self._day_of, self._hour_of,
                                                                      self._day_of(now))
            code = getattr(self, "model_code", None)
            self._unit_note = f"Model {code}" if code else "Model unknown or not supported"
            self._unit_at = now if code else 0.0           # model unknown: retry soon
            self._store.async_delay_save(self._stored, 5)
            self.hass.async_create_task(self.async_load_unit_mapfile())
        except Exception as err:  # noqa: BLE001 - never break the integration
            _LOGGER.warning("Unit outdoor offset failed: %s", err)
            self._unit_note = f"failed: {err}"
        finally:
            self._unit_busy = False

    # ---------------------------------------------------------------------------------------------- the unit map
    def _usual_lpm(self) -> float:
        """The pump's usual flow while the compressor runs (the own history's median), else unitmap.DEFAULT_LPM."""
        v = [r["lpm"] for r in history_rows(getattr(self, "mhist").rows)[-12 * 24 * 30:]
             if r.get("lpm") is not None and (r.get("hz") or 0) >= MIN_HZ and r["lpm"] >= MIN_LPM]
        return float(S.median(v)) if len(v) >= 12 else UM.DEFAULT_LPM

    def _limit_rows(self) -> list[dict] | None:
        try:
            lim = self.frequency_limits()
        except Exception:  # noqa: BLE001 - the limits are optional
            return None
        return (lim or {}).get("rows")

    def unit_model(self):
        """The heat pump's numbers in use (Params.unit): the unit map of this Model, else None (not supported, or the
        map not loaded yet: no plan)."""
        mu = self.unit_mapfile
        if mu is None or mu.head.get("code") != getattr(self, "model_code", None):
            return None
        mu.limits, mu.lpm = self._limit_rows(), self._usual_lpm()
        return mu

    # ---------------------------------------------------------------------------------------------- the unit map file
    def _mapfile_path(self, entry: dict) -> str:
        return self.hass.config.path(".storage", "wp_optimizer_maps", entry["map"]["file"])

    async def async_load_unit_mapfile(self) -> bool:
        """The unit map of this Model (maps/manifest.json): from the local cache, else downloaded once, accepted only
        with the manifest's size and SHA-256. True when a map is in use. Never breaks the integration: without a map
        there is no plan. One load at a time (start-up, the daily update and a plan can each ask)."""
        import asyncio
        lock = getattr(self, "_mapfile_lock", None)
        if lock is None:
            lock = self._mapfile_lock = asyncio.Lock()
        async with lock:
            ok, new = await self._load_unit_mapfile()
        if new and getattr(self, "plan", None) is None and hasattr(self, "async_replan"):
            self.hass.async_create_task(self.async_replan())   # the plan waited for the map
        return ok

    async def _load_unit_mapfile(self) -> tuple[bool, bool]:
        """(a map in use, newly loaded)."""
        key_t = getattr(self, "model_code", None)
        entry = MF.entry_for(key_t)
        if entry is None:
            self.unit_mapfile, self._mapfile_note = None, f"no unit map for {key_t or 'this heat pump (model unknown)'}"
            return False, False
        mu, ver = self.unit_mapfile, entry["map"]["version"]
        if mu is not None and mu.head.get("code") == entry["code"] and mu.head.get("map_version") == ver:
            return True, False
        import os
        path = self._mapfile_path(entry)
        try:
            data = await self.hass.async_add_executor_job(_read_bytes, path)
            if data is None or MF.verify(data, entry):
                data = await self._download_mapfile(entry)
                await self.hass.async_add_executor_job(_write_bytes, path, data)
            self.unit_mapfile = await self.hass.async_add_executor_job(
                lambda: MF.load(data, entry, lpm=self._usual_lpm(), pump_kw=pump_kw))
            self._mapfile_note = f"{entry['code']} map {ver} ({os.path.basename(path)})"
            _LOGGER.info("Unit map in use: %s", self._mapfile_note)
            return True, True
        except Exception as err:  # noqa: BLE001 - never break the integration
            self.unit_mapfile = None
            self._mapfile_note = f"unit map {ver} not loaded: {err}"
            _LOGGER.warning("Unit map not loaded (no plan until it is): %s", err)
            return False, False

    async def _download_mapfile(self, entry: dict) -> bytes:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        session = async_get_clientsession(self.hass)
        url = entry["map"]["url"]
        async with session.get(url, timeout=120) as resp:
            resp.raise_for_status()
            data = await resp.read()
        why = MF.verify(data, entry)
        if why:
            raise ValueError(f"download {url}: {why}")
        return data

    # ---------------------------------------------------------------------------------------------- live comparison
    def fitted_track(self, now: float, running: bool, elec_kw: float | None, heat_kw: float | None) -> None:
        """Daily: the outdoor offset and the unit map. Once a minute while heating steadily (house or tank, not
        in the first minutes after the valve switched): the model's electricity and frequency for the measured Heat
        power (all water), outlet, flow and outdoor air, against the measured ones."""
        if now - self._unit_at > (UPDATE_S if self._unit_at else RETRY_S) and not self._unit_busy:
            self.hass.async_create_task(self.async_update_unit(force=True))
        self._track = [t for t in self._track if now - t[0] < TRACK_S]
        if self._track_busy or now - self._track_at < EVAL_S:
            return
        from .util import _float                     # (Home Assistant only; the pure functions above run without it)
        mu = self.unit_model()
        hass, src = self.hass, self.sources
        hz = _float(hass, src.get(SRC_FREQ))
        flow, air = _float(hass, src.get(SRC_OUTLET)), _float(hass, src.get(SRC_OUTDOOR))
        lpm = self.flow_lpm(now)
        tank = bool(getattr(self, "dhw_now", False))
        if tank != self._track_tank:                   # the valve switched: the water settles first
            self._track_tank, self._track_switch_at = tank, now
        if (mu is None or not running or now - self._track_switch_at < SWITCH_SETTLE_S or elec_kw is None or heat_kw is None
                or heat_kw < MIN_HEAT_KW or hz is None or hz < MIN_HZ or flow is None or air is None or not lpm or lpm < MIN_LPM):
            return
        dfr = getattr(self, "_defrost_state", None)
        if dfr is not None and dfr() is not False:
            return
        self._track_at = now
        self._track_busy = True
        args = (mu, heat_kw, flow - self.water_off(now), lpm, air,
                _float(hass, src.get(SRC_HUMIDITY)))
        self.hass.async_create_task(self._fitted_eval(now, args, elec_kw, hz))

    async def _fitted_eval(self, now: float, args: tuple, elec_kw: float, hz: float) -> None:
        from homeassistant.util import dt as dt_util
        try:
            m = await self.hass.async_add_executor_job(power_for_heat, *args)
            if m:
                self._track_last = {"at": dt_util.utc_from_timestamp(now).isoformat(), "power_kw": round(m[0], 3),
                                    "power_measured_kw": round(elec_kw, 3), "hz": round(m[1], 1),
                                    "hz_measured": round(hz, 1), "heat_kw": round(args[1], 3), "flow": round(args[2], 2),
                                    "lpm": round(args[3], 1), "outdoor": round(args[4], 1),
                                    "hot_water": bool(getattr(self, "dhw_now", False))}
                self._track.append((now, m[0], elec_kw, m[1], hz))
        except Exception as err:  # noqa: BLE001 - shadow comparison: never break the integration
            _LOGGER.debug("Unit map evaluation failed: %s", err)
        finally:
            self._track_busy = False

    def _track_stats(self, since: float) -> dict | None:
        tr = [t for t in self._track if t[0] >= since]
        if not tr:
            return None
        e = [100 * (t[1] - t[2]) / t[2] for t in tr if t[2] > 0.05]
        dh = [t[3] - t[4] for t in tr]
        return {"minutes": len(tr), "power_model_kwh": round(sum(t[1] for t in tr) / 60, 3),
                "power_measured_kwh": round(sum(t[2] for t in tr) / 60, 3),
                "abs_err_pct": round(S.median(abs(x) for x in e), 2) if e else None,
                "bias_pct": round(S.median(e), 2) if e else None,
                "hz_bias": round(S.median(dh), 2), "hz_abs": round(S.median(abs(x) for x in dh), 2)}

    def fitted_info(self) -> dict:
        from homeassistant.util import dt as dt_util
        now = _time.time()
        last = self._track_last
        mu = self.unit_model()
        e = MF.entry_for(getattr(self, "model_code", None)) or {}
        return {"status": self._unit_note, "model": getattr(self, "model_code", None), "series": e.get("series"),
                "oem_validated": e.get("oem_validated"), "user_validated": e.get("user_validated"),
                "unit_model": {**(mu.info() if mu else {"source": None}), "map_file": self._mapfile_note},
                "now": last if last and now - dt_util.parse_datetime(last["at"]).timestamp() < 3 * EVAL_S else None,
                "last_hour": self._track_stats(now - 3600), "last_day": self._track_stats(now - 86400)}

    # ---------------------------------------------------------------------------------------------- sensor attributes
    def unit_outdoor_offset_attrs(self) -> dict:
        o = self.unit_offset or {}
        return {"by_hour": o.get("by_hour") or {}, "days_used": o.get("days", 0), "last_jump": o.get("jump"),
                "alternative_sensor_offset": o.get("alternative"),
                "definition": "the unit's own outdoor reading − the outdoor temperature (the forecast's), per hour of "
                              "the day, over the last 30 days (since the last jump); without the alternative sensor"}


def _read_bytes(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _write_bytes(path: str, data: bytes) -> None:
    import os
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
