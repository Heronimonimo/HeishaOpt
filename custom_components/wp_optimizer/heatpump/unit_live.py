"""Coordinator part (coord.unit_live): the heat pump's numbers of this Model (ADR-0013: the fitted model that ships with
HeishaOpt, models/fitted_unit.py) and the live comparison of its electricity with the measured one (always on).

The numbers come only from the fitted model; a Model that is not in the catalogue is not supported (no plan). They are
never fitted or scaled locally (no unit level factor)."""
from __future__ import annotations

import asyncio
import logging
import shutil
import statistics as S
import time as _time

from ..models import catalogue as CAT
from ..models.aux_loads import AuxLoads
from ..models.fitted_unit import VERSION, FittedUnit
from ..config import CFG
from ..models import unit_view as UM
from ..const import SRC_ANTI_FREEZE, SRC_FREQ, SRC_OUTLET, SRC_PAD_HEATER
from ..models.frequency_limits import of_entry
from ..models.rounding import rnd
from ..part import Part

_LOGGER = logging.getLogger(__name__)

EVAL_S = CFG["unit"]["eval_s"]   # the live comparison: one model evaluation per minute (in the executor)
TRACK_S = CFG["unit"]["track_s"]   # the live comparison keeps a day
MIN_HEAT_KW = CFG["unit"]["compare_min_heat_kw"]
MIN_LPM = CFG["house"]["water_pump_min_lpm"]
RUN_HZ_DEFAULT = CFG["unit"]["run_hz_default"]   # the running frequency (run_hz) without a Model
RUN_SHARE = CFG["unit"]["run_share"]
# s: the live comparison waits this long after the valve switched (house ↔ tank)
SWITCH_SETTLE_S = CFG["unit"]["switch_settle_s"]


def _rh_now(coord, now: float) -> float | None:
    """The outdoor humidity now: Open-Meteo's (plan/forecast.Forecast.rh_now), the only humidity source."""
    f = getattr(getattr(coord, "forecast", None), "rh_now", None)
    return f(now) if f else None


# ============================================================================================ pure calculations
def model_at_measured(u, q: float, flow_t: float, lpm: float, air: float, rh: float | None, hz: float
                      ) -> tuple[float, float, float]:
    """The two sides of one comparison from the unit view, at the measured outlet flow_t, flow lpm and outdoor air:
    (kW electricity incl. the pump and the electronics and Hz for the measured heat q, kW heat at the measured hz).
    A unit at its floor that gives less heat than the model shows it in the heat, not as an electricity error (#67)."""
    model_hz, power = u.by_heat(q, air, flow_t, rh, lpm)
    return power, model_hz, u.heat(hz, air, flow_t, rh, lpm)


def _manifest_path() -> str:
    import os
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "manifest.json")


def _read_version() -> str:
    import json
    try:
        with open(_manifest_path(), encoding="utf-8") as f:
            return json.load(f).get("version", "?")
    except (OSError, ValueError):
        return "?"


_VERSION = _read_version()   # read once at import (in the executor): never a blocking open in the event loop

_DISK: tuple[float, str] | None = None      # (mtime, version) of the manifest on disk as last read


def disk_version() -> str:
    """The version of the files on disk (read again only when the manifest changed: an update wrote it).
    After an update Home Assistant keeps the old modules loaded until it restarts, so _VERSION (the running code)
    is still the old one while this is the new one."""
    global _DISK
    import json
    import os
    try:
        mtime = os.stat(_manifest_path()).st_mtime
        if _DISK is None or _DISK[0] != mtime:
            with open(_manifest_path(), encoding="utf-8") as f:
                _DISK = (mtime, str(json.load(f).get("version", "?")))
        return _DISK[1]
    except (OSError, ValueError):
        return "?"


def version_state() -> dict:
    """The version of the running code beside the one on disk: restart_pending when an update is waiting for the
    Home Assistant restart that loads it (no restart_pending when the manifest cannot be read)."""
    on_disk = disk_version()
    return {"running": _VERSION, "on_disk": on_disk, "restart_pending": on_disk not in ("?", _VERSION)}


def _integration_version() -> str:
    return _VERSION


# ============================================================================================ the coordinator part
class UnitLive(Part):
    def __init__(self, coord) -> None:
        super().__init__(coord)
        self._track: list[tuple] = []          # (ts, model kW, measured kW, model Hz, measured Hz)
        self._track_busy = False
        self._track_at = 0.0
        self._track_last: dict | None = None
        self._track_tank, self._track_switch_at = False, 0.0
        self.unit: FittedUnit | None = None    # this Model from the fitted model, not stored
        self.unit_note = "no fitted model loaded"
        self._load_lock = asyncio.Lock()

    def stored(self) -> dict:
        return {"lpm": self.coord.usual_lpm, "off_lpm": self.coord.off_lpm}

    def load(self, data: dict | None) -> None:
        if not isinstance(data, dict):
            return
        if isinstance(data.get("lpm"), (int, float)):  # (an old "offset" or "grid" is ignored)
            self.coord.usual_lpm = float(data["lpm"])
        if isinstance(data.get("off_lpm"), (int, float)):
            self.coord.off_lpm = float(data["off_lpm"])

    # ---------------------------------------------------------------------------------------------- the numbers
    def catalogue_entry(self) -> dict | None:
        """This Model's catalogue entry (models/catalogue.json); None for an unsupported Model."""
        return CAT.entry_for(getattr(self.coord.local_fit, "model_code", None))

    def aux_loads(self) -> AuxLoads:
        """The Auxiliary loads (ADR-0010): the Model's (its catalogue entry) with HeishaMon's TOP109 / TOP114
        now; empty (nothing counted) for an unsupported Model."""

        def raw(key):
            eid = self.coord.sources.get(key)
            st = self.hass.states.get(eid) if eid else None
            return None if st is None or st.state in ("unknown", "unavailable", "") else st.state
        return AuxLoads((self.catalogue_entry() or {}).get("aux_loads"), raw(SRC_ANTI_FREEZE), raw(SRC_PAD_HEATER))

    def hz_range(self) -> tuple[float, float] | None:
        """(lowest, highest) compressor frequency of this Model: the catalogue's limits; None without."""
        limits = of_entry(self.catalogue_entry())
        return limits.range if limits else None

    def run_hz(self) -> float:
        """The frequency from which the compressor counts as running: RUN_SHARE of the Model's lowest (J: 15.6 Hz)."""
        r = self.hz_range()
        return RUN_SHARE * r[0] if r else RUN_HZ_DEFAULT

    def _usual_lpm(self) -> float:
        """The pump's usual flow while the compressor runs (the Water loop fit's 5-minute rows), else
        unit_view.DEFAULT_LPM."""
        return self.coord.usual_lpm or UM.DEFAULT_LPM

    def unit_model(self):
        """The heat pump's numbers in use (Params.unit): a view of this Model with the usual flow in force
        now (the loaded one itself is never changed: a plan in the executor keeps the view it
        was given), else None (not supported, or not loaded yet: no plan)."""
        mu = self.unit
        if mu is None or mu.code != getattr(self.coord.local_fit, "model_code", None):
            return None
        return mu.with_flow(self._usual_lpm())

    async def async_load_unit(self) -> bool:
        """This Model from the fitted model that ships with HeishaOpt. True when it is in use. Never breaks the
        integration: without it there is no plan. One load at a time (start-up, a changed Model and a plan can each
        ask)."""
        async with self._load_lock:
            new = await self._load_unit()
        if new and getattr(self.coord.planner, "plan", None) is None and hasattr(self.coord.planner, "async_replan"):
            self.hass.async_create_task(self.coord.planner.async_replan())   # the plan waited for it
        return self.unit is not None

    async def _load_unit(self) -> bool:
        """Newly loaded."""
        code, entry = getattr(self.coord.local_fit, "model_code", None), self.catalogue_entry()
        if entry is None:
            self.unit, self.unit_note = None, f"no fitted model for {code or 'this heat pump (model unknown)'}"
            return False
        if self.unit is not None and self.unit.code == code:
            return False
        try:
            self.unit = await self.hass.async_add_executor_job(
                lambda: FittedUnit(entry, self._usual_lpm(), self.coord.pump.pump_kw_at))
            self.unit_note = f"{code} fitted model {VERSION}"
            _LOGGER.info("Heat pump model in use: %s", self.unit_note)
            await self.hass.async_add_executor_job(self._remove_old_maps)
            return True
        except Exception as err:  # noqa: BLE001 - never break the integration
            self.unit, self.unit_note = None, f"fitted model {VERSION} not loaded: {err}"
            _LOGGER.warning("Heat pump model not loaded (no plan until it is): %s", err)
            return False

    def _remove_old_maps(self) -> None:
        """The unit maps HeishaOpt downloaded up to 2026.12.0b57 (5 MB each)."""
        shutil.rmtree(self.hass.config.path(".storage", "wp_optimizer_maps"), ignore_errors=True)

    # ---------------------------------------------------------------------------------------------- live comparison
    def _air_now(self) -> float | None:
        """The air at the outdoor unit now (live.outdoor_air_now), as the plan counts it; None without Open-Meteo. Never
        the heat pump's own reading: with the alternative sensor on that is several K low, and the model then seems to
        need too much electricity and give too little heat."""
        return (getattr(self.coord.live, "outdoor_air", None) or {}).get("value")

    def unit_track(self, now: float, running: bool, elec_kw: float | None, heat_kw: float | None) -> None:
        """Once a minute while heating steadily (house or tank, not
        in the first minutes after the valve switched): the model's electricity and frequency for the measured Heat
        power (all water), outlet, flow and the air at the outdoor unit, against the measured ones."""
        self._track = [t for t in self._track if now - t[0] < TRACK_S]
        if self._track_busy or now - self._track_at < EVAL_S:
            return
        # (Home Assistant only; the pure functions above run without it)
        from ..ha.states import _float
        mu = self.unit_model()
        hass, src = self.hass, self.coord.sources
        hz = _float(hass, src.get(SRC_FREQ))
        flow, air = _float(hass, src.get(SRC_OUTLET)), self._air_now()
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
            m = await self.hass.async_add_executor_job(model_at_measured, *args, hz)
            self._track_last = {"at": dt_util.utc_from_timestamp(now).isoformat(),
                                "power_kw": rnd(m[0], "power_kw"),
                                "power_measured_kw": rnd(elec_kw, "power_kw"), "hz": rnd(m[1], "power_kw"),
                                "hz_measured": rnd(hz, "frequency_hz"), "heat_kw": rnd(args[1], "power_kw"),
                                "heat_model_kw": rnd(m[2], "power_kw"),
                                "flow": rnd(args[2], "temperature"),
                                "lpm": rnd(args[3], "flow_lpm"), "outdoor": rnd(args[4], "temperature"),
                                "hot_water": bool(getattr(self.coord.live, "dhw_now", False))}
            self._track.append((now, m[0], elec_kw, m[1], hz, m[2], args[1]))
        except Exception as err:  # noqa: BLE001 - shadow comparison: never break the integration
            _LOGGER.debug("Fitted model evaluation failed: %s", err)
        finally:
            self._track_busy = False

    def _track_stats(self, since: float) -> dict | None:
        tr = [t for t in self._track if t[0] >= since]
        if not tr:
            return None
        e = [100 * (t[1] - t[2]) / t[2] for t in tr if t[2] > 0.05]
        dh = [t[3] - t[4] for t in tr]
        # the model's heat at the measured Hz
        eq = [100 * (t[5] - t[6]) / t[6] for t in tr if t[6] > 0.05]
        return {"minutes": len(tr), "power_model_kwh": rnd(sum(t[1] for t in tr) / 60, "energy_kwh"),
                "power_measured_kwh": rnd(sum(t[2] for t in tr) / 60, "energy_kwh"),
                "abs_err_pct": rnd(S.median(abs(x) for x in e), "percent") if e else None,
                "bias_pct": rnd(S.median(e), "percent") if e else None,
                "hz_bias": rnd(S.median(dh), "frequency_hz"),
                "hz_abs": rnd(S.median(abs(x) for x in dh), "frequency_hz"),
                "heat_abs_err_pct": rnd(S.median(abs(x) for x in eq), "percent") if eq else None,
                "heat_bias_pct": rnd(S.median(eq), "percent") if eq else None}

    def _aux_info(self) -> dict:
        """What the plan counts besides the fitted model's electricity now: the Electronics, the Unit heaters at the
        outdoor temperature now (missing: running, their power unknown, never counted as zero) and the pump's basis."""
        return {**self.aux_loads().info(self._air_now()), "pump": self.coord.pump.pump_basis()}

    def unit_info(self) -> dict:
        from homeassistant.util import dt as dt_util
        now = _time.time()
        last = self._track_last
        mu = self.unit_model()
        code, e = getattr(self.coord.local_fit, "model_code", None), self.catalogue_entry() or {}
        return {"status": f"Model {code}" if code else "Model unknown or not supported", "model": code,
                "series": e.get("series"), "user_validated": e.get("user_validated"),
                "unit_map": {**(mu.info() if mu else {"source": None}), "note": self.unit_note},
                "auxiliary_loads": self._aux_info(),
                "now": last if last and now - dt_util.parse_datetime(last["at"]).timestamp() < 3 * EVAL_S else None,
                "last_hour": self._track_stats(now - 3600), "last_day": self._track_stats(now - 86400)}
