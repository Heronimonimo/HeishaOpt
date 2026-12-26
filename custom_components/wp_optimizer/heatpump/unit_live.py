"""Coordinator part (coord.unit_map): the unit map of this Model (ADR-0009: downloaded per Model, models/unit_map.py)
and the live comparison of the map's electricity with the measured one (always on).

The heat pump's numbers come only from the unit map; a Model without one is not supported (no plan). The map is
never fitted or scaled locally (no unit level factor)."""
from __future__ import annotations

import logging
import statistics as S
import time as _time

from ..models import unit_map as MF
from ..models.aux_loads import AuxLoads
from ..config import CFG
from ..models import unit_view as UM
from ..const import SRC_ANTI_FREEZE, SRC_FREQ, SRC_OUTDOOR, SRC_OUTLET, SRC_PAD_HEATER
from ..models.frequency_limits import RUN_HZ_DEFAULT
from ..models.rounding import rnd
from ..part import Part

_LOGGER = logging.getLogger(__name__)

UPDATE_S = CFG["unit_map"]["update_s"]   # the unit map is checked once a day
RETRY_S = CFG["unit_map"]["retry_s"]   # without an update yet: try again at most this often
EVAL_S = CFG["unit_map"]["eval_s"]   # the live comparison: one model evaluation per minute (in the executor)
TRACK_S = CFG["unit_map"]["track_s"]   # the live comparison keeps a day
MIN_HEAT_KW = CFG["unit_map"]["compare_min_heat_kw"]
MIN_LPM = CFG["unit_map"]["compare_min_lpm"]
RUN_SHARE = CFG["unit_map"]["run_share"]
# s: the live comparison waits this long after the valve switched (house ↔ tank)
SWITCH_SETTLE_S = CFG["unit_map"]["switch_settle_s"]


def _rh_now(coord, now: float) -> float | None:
    """The outdoor humidity now: Open-Meteo's (plan/forecast.Forecast.rh_now), the only humidity source."""
    f = getattr(getattr(coord, "forecast", None), "rh_now", None)
    return f(now) if f else None


# ============================================================================================ pure calculations
def power_for_heat(u, q: float, flow_t: float, lpm: float, air: float, rh: float | None) -> tuple[float, float] | None:
    """(kW electricity incl. the pump and the electronics, Hz) for the measured heat q (kW) at outlet flow_t, flow lpm
    and outdoor air from the unit map (map_file.MapUnit), the plan's way round; None when the map has no such point."""
    hz, e = u.by_heat(q, air, flow_t, rh, lpm=lpm)
    return (e, hz) if e else None


def map_at_measured(u, q: float, flow_t: float, lpm: float, air: float, rh: float | None, hz: float
                    ) -> tuple[float, float, float | None] | None:
    """power_for_heat and the map's heat (kW) at the measured frequency hz: (kW electricity, Hz, kW heat or None).
    The two sides of one comparison: the electricity for the measured heat, and the heat for the measured Hz (#67: a
    unit at its floor that gives less heat than the map shows it here, not as an electricity error)."""
    m = power_for_heat(u, q, flow_t, lpm, air, rh)
    if not m:
        return None
    try:
        qh = u.heat(hz, air, flow_t, rh, lpm=lpm)
    except TypeError:                                   # a unit view without a flow argument
        qh = u.heat(hz, air, flow_t, rh)
    return m[0], m[1], (qh if qh and qh > 0 else None)


def _read_version() -> str:
    import json
    import os
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "manifest.json"),
                  encoding="utf-8") as f:
            return json.load(f).get("version", "?")
    except (OSError, ValueError):
        return "?"


_VERSION = _read_version()   # read once at import (in the executor): never a blocking open in the event loop


def _integration_version() -> str:
    return _VERSION


# ============================================================================================ the coordinator part
class UnitMapLive(Part):
    def _unit_init(self) -> None:
        self.coord.usual_lpm: float | None = None    # the pump's usual flow while running (the Water loop fit's rows)
        self._unit_busy = False
        self._unit_at = 0.0
        self._unit_note = "not computed yet"
        self._track: list[tuple] = []          # (ts, model kW, measured kW, model Hz, measured Hz)
        self._track_busy = False
        self._track_at = 0.0
        self._track_last: dict | None = None
        self._track_tank, self._track_switch_at = False, 0.0
        self.unit_mapfile = None               # the downloaded unit map of this Model (map_file.MapUnit), not stored
        self._mapfile_note = "no unit map loaded"

    def unit_stored(self) -> dict:
        return {"lpm": self.coord.usual_lpm}

    def unit_load(self, data: dict | None) -> None:
        if not isinstance(data, dict):
            return
        if isinstance(data.get("lpm"), (int, float)):  # (an old "offset" or "grid" is ignored)
            self.coord.usual_lpm = float(data["lpm"])

    async def async_update_unit(self, force: bool = False) -> None:
        """The Model and its unit map (daily, or at once when the Model becomes known). Never breaks the integration."""
        if self._unit_busy:
            return
        now = _time.time()
        if not force and now - self._unit_at < UPDATE_S:
            return
        # (not resolve_model: that schedules this update on a change)
        self.coord.local_fit._resolve_model()
        self._unit_busy = True
        try:
            code = getattr(self.coord.local_fit, "model_code", None)
            self._unit_note = f"Model {code}" if code else "Model unknown or not supported"
            self._unit_at = now if code else 0.0           # model unknown: retry soon
            self.hass.async_create_task(self.async_load_unit_mapfile())
        except Exception as err:  # noqa: BLE001 - never break the integration
            _LOGGER.warning("Unit update failed: %s", err)
            self._unit_note = f"failed: {err}"
        finally:
            self._unit_busy = False

    # ---------------------------------------------------------------------------------------------- the unit map
    def manifest_entry(self) -> dict | None:
        """This Model's manifest entry (maps/manifest.json); None for an unsupported Model."""
        return MF.entry_for(getattr(self.coord.local_fit, "model_code", None))

    def aux_loads(self) -> AuxLoads:
        """The Auxiliary loads (ADR-0010): the loaded map header's aux_loads with HeishaMon's TOP109 / TOP114 now;
        empty (nothing counted) without a map."""
        mu = self.unit_mapfile
        head = (mu.head if mu is not None and mu.head.get("code") == getattr(self.coord.local_fit, "model_code", None)
                else {})

        def raw(key):
            eid = self.coord.sources.get(key)
            st = self.hass.states.get(eid) if eid else None
            return None if st is None or st.state in ("unknown", "unavailable", "") else st.state
        return AuxLoads(head.get("aux_loads"), raw(SRC_ANTI_FREEZE), raw(SRC_PAD_HEATER))

    def hz_range(self) -> tuple[float, float] | None:
        """(lowest, highest) compressor frequency of this Model: the unit map's, else the manifest's limits; None
        without either."""
        mu = self.unit_model()
        if mu is not None:
            return float(mu.bottom_hz()), float(mu.top_hz())
        fr = (self.manifest_entry() or {}).get("frequency") or {}
        rows = (fr.get("model_rows") or []) + (fr.get("series_rows") or [])
        lo = [r["min_hz"] for r in rows if isinstance(r.get("min_hz"), (int, float))]
        hi = ([r["max_hz"] for r in rows if isinstance(r.get("max_hz"), (int, float))]
              + [s["max_hz"] for s in fr.get("max_steps") or [] if isinstance(s.get("max_hz"), (int, float))])
        return (float(min(lo)), float(max(hi))) if lo and hi else None

    def run_hz(self) -> float:
        """The frequency from which the compressor counts as running: RUN_SHARE of the Model's lowest (J: 15.6 Hz)."""
        r = self.hz_range()
        return RUN_SHARE * r[0] if r else RUN_HZ_DEFAULT

    def _usual_lpm(self) -> float:
        """The pump's usual flow while the compressor runs (the Water loop fit's 5-minute rows), else
        unit_view.DEFAULT_LPM."""
        return self.coord.usual_lpm or UM.DEFAULT_LPM

    def _limits_and_steps(self) -> tuple[list[dict] | None, list | None]:
        """(the frequency limits' rows, the compressor's maximum-frequency steps); either None when unknown."""
        try:
            return (self.coord.local_fit.frequency_limits() or {}).get("rows"), self.coord.local_fit.freq_steps()
        except Exception:  # noqa: BLE001 - the limits are optional
            return None, None

    def unit_model(self):
        """The heat pump's numbers in use (Params.unit): a view of this Model's unit map with the frequency limits,
        steps and usual flow in force now (the loaded map itself is never changed: a plan in the executor keeps the
        view it was given), else None (not supported, or the map not loaded yet: no plan)."""
        mu = self.unit_mapfile
        if mu is None or mu.head.get("code") != getattr(self.coord.local_fit, "model_code", None):
            return None
        rows, steps = self._limits_and_steps()
        return mu.bound(rows, steps, self._usual_lpm())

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
        if new and getattr(self.coord.planner, "plan", None) is None and hasattr(self.coord.planner, "async_replan"):
            self.hass.async_create_task(self.coord.planner.async_replan())   # the plan waited for the map
        return ok

    async def _load_unit_mapfile(self) -> tuple[bool, bool]:
        """(a map in use, newly loaded)."""
        key_t = getattr(self.coord.local_fit, "model_code", None)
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
                lambda: MF.load(data, entry, lpm=self._usual_lpm(), pump_kw=self.coord.pump.pump_kw_at))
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
        async with session.get(url, timeout=CFG["unit_map"]["download_timeout_s"]) as resp:
            resp.raise_for_status()
            data = await resp.read()
        why = MF.verify(data, entry)
        if why:
            raise ValueError(f"download {url}: {why}")
        return data

    # ---------------------------------------------------------------------------------------------- live comparison
    def unit_map_track(self, now: float, running: bool, elec_kw: float | None, heat_kw: float | None) -> None:
        """Daily: the outdoor offset and the unit map. Once a minute while heating steadily (house or tank, not
        in the first minutes after the valve switched): the model's electricity and frequency for the measured Heat
        power (all water), outlet, flow and outdoor air, against the measured ones."""
        if now - self._unit_at > (UPDATE_S if self._unit_at else RETRY_S) and not self._unit_busy:
            self.hass.async_create_task(self.async_update_unit(force=True))
        self._track = [t for t in self._track if now - t[0] < TRACK_S]
        if self._track_busy or now - self._track_at < EVAL_S:
            return
        # (Home Assistant only; the pure functions above run without it)
        from ..ha.states import _float
        mu = self.unit_model()
        hass, src = self.hass, self.coord.sources
        hz = _float(hass, src.get(SRC_FREQ))
        flow, air = _float(hass, src.get(SRC_OUTLET)), _float(hass, src.get(SRC_OUTDOOR))
        lpm = self.coord.flow_lpm(now)
        tank = bool(getattr(self.coord.live, "dhw_now", False))
        if tank != self._track_tank:                   # the valve switched: the water settles first
            self._track_tank, self._track_switch_at = tank, now
        if (mu is None or not running or now - self._track_switch_at < SWITCH_SETTLE_S or elec_kw is None
            or heat_kw is None
                or heat_kw < MIN_HEAT_KW or hz is None or hz < self.run_hz() or flow is None or air is None or not lpm
            or lpm < MIN_LPM):
            return
        dfr = getattr(self.coord.live, "_defrost_state", None)
        if dfr is not None and dfr() is not False:
            return
        self._track_at = now
        self._track_busy = True
        args = (mu, heat_kw, flow - self.coord.water_off(now), lpm, air,
                _rh_now(self.coord, now))
        self.hass.async_create_task(self._fitted_eval(now, args, elec_kw, hz))

    async def _fitted_eval(self, now: float, args: tuple, elec_kw: float, hz: float) -> None:
        from homeassistant.util import dt as dt_util
        try:
            m = await self.hass.async_add_executor_job(map_at_measured, *args, hz)
            if m:
                self._track_last = {"at": dt_util.utc_from_timestamp(now).isoformat(),
                                    "power_kw": rnd(m[0], "power_kw"),
                                    "power_measured_kw": rnd(elec_kw, "power_kw"), "hz": rnd(m[1], "power_kw"),
                                    "hz_measured": rnd(hz, "frequency_hz"), "heat_kw": rnd(args[1], "power_kw"),
                                    "heat_map_kw": rnd(m[2], "power_kw") if m[2] is not None else None,
                                    "flow": rnd(args[2], "temperature"),
                                    "lpm": rnd(args[3], "flow_lpm"), "outdoor": rnd(args[4], "temperature"),
                                    "hot_water": bool(getattr(self.coord.live, "dhw_now", False))}
                self._track.append((now, m[0], elec_kw, m[1], hz, m[2], args[1]))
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
        # map heat at the measured Hz
        eq = [100 * (t[5] - t[6]) / t[6] for t in tr if len(t) > 6 and t[5] is not None and t[6] > 0.05]
        return {"minutes": len(tr), "power_model_kwh": rnd(sum(t[1] for t in tr) / 60, "energy_kwh"),
                "power_measured_kwh": rnd(sum(t[2] for t in tr) / 60, "energy_kwh"),
                "abs_err_pct": rnd(S.median(abs(x) for x in e), "percent") if e else None,
                "bias_pct": rnd(S.median(e), "percent") if e else None,
                "hz_bias": rnd(S.median(dh), "frequency_hz"),
                "hz_abs": rnd(S.median(abs(x) for x in dh), "frequency_hz"),
                "heat_abs_err_pct": rnd(S.median(abs(x) for x in eq), "percent") if eq else None,
                "heat_bias_pct": rnd(S.median(eq), "percent") if eq else None}

    def _aux_info(self) -> dict:
        """What the plan counts besides the Map electricity now: the Electronics, the Unit heaters at the outdoor
        temperature now (missing: running but their power unknown, never counted as zero) and the pump's basis."""
        from ..ha.states import _float
        air = _float(self.hass, self.coord.sources.get(SRC_OUTDOOR))
        return {**self.aux_loads().info(air), "pump": self.coord.pump.pump_basis()}

    def unit_map_info(self) -> dict:
        from homeassistant.util import dt as dt_util
        now = _time.time()
        last = self._track_last
        mu = self.unit_model()
        e = MF.entry_for(getattr(self.coord.local_fit, "model_code", None)) or {}
        return {"status": self._unit_note, "model": getattr(self.coord.local_fit, "model_code", None),
                "series": e.get("series"),
                "oem_validated": e.get("oem_validated"), "user_validated": e.get("user_validated"),
                "unit_map": {**(mu.info() if mu else {"source": None}), "map_file": self._mapfile_note},
                "auxiliary_loads": self._aux_info(),
                "now": last if last and now - dt_util.parse_datetime(last["at"]).timestamp() < 3 * EVAL_S else None,
                "last_hour": self._track_stats(now - 3600), "last_day": self._track_stats(now - 86400)}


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
