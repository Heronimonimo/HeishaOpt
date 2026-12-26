"""The Local fit (nightly) and applying it: the fitted parameters and the start-up ramp the optimiser uses; the Model
(the manifest, models/unit_map.py) and its frequency limits. A part of WpoCoordinator (coordinator.py, part.py)."""
from __future__ import annotations

import copy
import dataclasses
import functools
import logging
import math
import statistics
import time as _time

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from ..models.capacity import alt_reading, plan_limit
from ..models import frequency_limits as FL
from ..config import CFG
from ..const import (SRC_HEX_OUT, FITTED_KEYS, NUM_BY_KEY, SRC_ALT, SRC_BOILER_ACTIVE, SRC_BOILER_HEAT, SRC_HEAT,
                    SRC_TANK_TEMP,
                    SRC_MODEL, SRC_OUT_HP, SRC_ROOM, SRC_OUTDOOR)
from ..models.defrost import defrost_hours
from ..models.fit import FitResult, drop_boiler_hours, fit_all, fit_off_drop, heat_scale, scale_heat
from ..models.water_loop_fit import fit_water_loop, house_known
from . import heat_meter
from .measured_history import (tsat_from, HOUSE_HEAT_POWER_ENTITY, circuit_ratio, correct_history_rows,
                               envelope as water_loop_envelope, fetch_rows,
                               fetch_rows_5min, fetch_rows_5min_house, house_envelope, seed_history,
                               RecorderUnreadable, unreadable_note, DHW_ON_KW, fetch_rows_5min_tank)
from ..models.tank_model import TankModel, fit_tank, run_mode_key
from ..models.house_model import WIND_REF, Params, flow_for, local_air, local_hour, mass_rows, sun_kw, unit_of
from . import climate
from ..models import unit_map as MF
from ..heatpump.model_bytes import effective_raw
from ..plan.step_physics import qmax_at
from ..plan import tank_plan
from ..models.rounding import rnd
from ..part import Part

# the parts of the coordinator log under its name, as before the split into modules
_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
_FIT, _LIVE = CFG["fit"], CFG["live"]
STATS_ISSUE = "no_statistics"                 # the repair issue for chosen sensors without long-term statistics
STATS_BLOCKING = {SRC_ROOM, SRC_OUTDOOR, SRC_HEAT}   # without these the House model cannot learn at all
# a start keeps the stored fit when it is younger than this (LocalFit.async_reuse_fit)
REUSE_S = _FIT["reuse_h"] * 3600.0
# the settings a fit is made with: another value makes the stored fit's inputs different (min on / off time only select
# the off blocks of the drop's fit: the next daily fit takes them)
REUSE_SETTINGS = ("fit_days", "correct_water_temps", "heating_liquid", "glycol_pct", "hp_model")
# hourly statistics fetched for the fit (it uses the last fit_days heating days of them)
FIT_FETCH_DAYS = _FIT["fetch_days"]
# a building-mass temperature older than this is taken again from the statistics
MASS_INIT_H = CFG["house"]["mass_init_h"]
RAMP_TRIM = (_LIVE["ramp_trim_heat"], _LIVE["ramp_trim_elec"])  # trailing ramp steps this close to steady are dropped
# d of the recorder's 5-minute statistics for the Water loop model and the off-drop fit
WATER_LOOP_DAYS = _FIT["water_loop_days"]
STORE_SAVE_FIT_S = CFG["timing"]["store_save_fit_s"]  # store write delay after Apply fit
CAPACITY_ITER = CFG["capacity"]["max_heat_iter"]   # the plan's maximum heat: outlet ↔ heat at the frequency limit
TANK_FIT_DAYS = CFG["tank"]["fit_days"]     # d of 5-minute statistics for the tank model (models/tank_model.py)


BALANCE_CACHE_S = 900.0                     # s: the heat balance is computed again at most this often (same fit)

_NAN_FIELDS = {k for k, v in FitResult.__dataclass_fields__.items() if isinstance(v.default, float)
               and math.isnan(v.default)}


def _plain(v):
    """v as the JSON store gives it back: lists for tuples, text keys, None for a number that is not finite."""
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_plain(x) for x in v]
    if v is None or isinstance(v, (bool, int, str)):
        return v
    try:
        return float(v) if math.isfinite(v) else None
    except TypeError:
        return str(v)


class LocalFit(Part):
    fit_applied_at: float | None = None        # the last applied fit (time.time()); None: none yet on this install

    def _fit_weather(self):
        """The local weather history (Open-Meteo, the weather source since step 7) for the fits, when it holds any
        hours."""
        wx = getattr(self.coord, "wx_hist", None)
        if wx is None or not wx.rows:
            return None
        return wx

    async def async_fit(self, apply: bool | None) -> bool:
        """apply: True/False, or None = follow the 'Apply fit automatically' switch. False when a fit already runs
        (this request is dropped)."""
        if self.coord.activity.running("fit"):
            return False
        self.coord.activity.start("fit")
        self.coord._notify()
        try:
            await self._async_fit(apply)
        finally:
            self.coord.activity.end("fit", self.fit.message if self.fit else "no result")
            self.coord._notify()
        return True

    async def _async_fit(self, apply: bool | None) -> None:
        """The Local fit: the measured history fetched and corrected, the hourly rows completed, then the Water loop
        model, the House model and the drop after the heat stops; applied when it learned a house (and asked)."""
        self._fit_tried = _time.time()
        try:
            src, house_rows, rows, rows5, wc = await self._fit_history()
            used, ratio, house_q, wx, dh, dts = await self._fit_hourly(src, house_rows, rows, rows5, wc)
            self.resolve_model()                       # right after a restart no plan has looked it up yet
            # the water's mean from outlet and inlet (Params.loop_dt)
            self.coord._loop_dt = self.coord.pump.loop_dt_table() or []
            p_in = self.params()
            wl, rows5h, n_note, wl_days = await self._fit_water_loop(src, p_in, ratio if house_q else 1.0, wx)
            fit = await self._fit_house(rows, rows5, dh, dts, p_in, wl, n_note, wl_days, used)
            if fit.ok:
                await self._fit_off_drop(fit, rows5h, p_in)
        except RecorderUnreadable as err:              # a damaged Recorder database (issue #8): say so, keep the model
            _LOGGER.error("Fit stopped: %s", err)
            fit = FitResult(ok=False, message=f"not fitted: {err}")
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Fit failed")
            fit = FitResult(ok=False, message=f"error: {err}")
        try:                                           # the tank model: on its own, never fails the house fit
            note = await self._fit_tank()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Tank model not fitted: %s", err)
            note = f"tank model not fitted: {err}"
        if note:
            fit.message += "; " + note
        await self._fit_finish(fit, apply)

    def tank_sourced(self) -> bool:
        """A tank: HeishaMon's DHW installed (TOP100) says Installed and the tank temperature is a source."""
        return bool(self.coord.sources.get(SRC_TANK_TEMP)) and self.coord.pump.tank_installed()

    def tank_present(self) -> bool:
        """A hot-water tank on the heat pump (ADR-0012): only when HeishaMon's DHW installed (TOP100) says Installed
        (owner, 21 Dec 2026, #39), with the tank temperature as a source. Without it everything about the tank stays
        out of the plan and the panel."""
        return self.tank_sourced()

    async def _fit_tank(self) -> str:
        """The tank model (models/tank_model.py) from the 5-minute statistics, only when a tank may be there. A fit with
        too little data keeps the last usable model (a week away, a purged recorder). The fit's note ('' without)."""
        if not self.tank_sourced():
            return ""
        rows = await fetch_rows_5min_tank(self.hass, self.coord.sources, TANK_FIT_DAYS)
        m = (await self.hass.async_add_executor_job(lambda: fit_tank(rows, local_hour, dhw_on_kw=DHW_ON_KW,
                                                                     now=_time.time())))
        if m.ok or not (self.tank and self.tank.ok):
            self.tank = m
            return "tank model: " + m.why if m.ok else "no tank model yet: " + m.why
        return "tank model kept (" + m.why + ")"

    def tank_info(self) -> dict | None:
        """The tank model and the tank now, for the panel and the diagnostics; None without a tank."""
        if not self.tank_present():
            return None
        m: TankModel | None = self.tank
        lv = self.coord.live
        out = m.to_dict() if m else {"ok": False, "why": "no fit yet"}
        return {**out, "use_k_day": rnd(m.daily_use_k(), "temperature") if m else None,
                "temp": getattr(lv, "tank_temp", None), "target": getattr(lv, "tank_target", None),
                # the run mode set now (read only): the plan takes that mode's learned runs (model.run_heat(t, mode=))
                "run_mode_state": getattr(lv, "tank_run_mode", None),
                "run_mode": run_mode_key(getattr(lv, "tank_run_mode", None)),
                "steer": self._tank_steer_info()}

    def _tank_steer_info(self) -> dict | None:
        """*Plan hot water* (ADR-0012 stage 4) for the panel: switched on, available (else why not), steering now, the
        steering's state, runs that did not start today; outside_run: when a run outside the hot-water hours is planned
        (None: none); night_block: an L all-in-one, whose *Smart DHW* (customer
        menu, not readable) blocks tank heating 20:00-05:00."""
        lv = self.coord.live
        if not hasattr(lv, "tank_steer_available"):
            return None
        ok, why = lv.tank_steer_available()
        series = str((MF.entry_for(getattr(self, "model_code", None)) or {}).get("series") or "")
        return {"switch": bool(self.settings.get("plan_hot_water")), "available": ok, "why": why or None,
                "on": lv.tank_steering_on(), **lv.tank_steer.info(), "night_block": series.upper().startswith("L"),
                "outside_run": self._outside_run(),
                "park": {**lv.park.info(), "switch": bool(self.settings.get("control_dhw_only")),
                         "unavailable": lv.park_unavailable() or None}}

    def _outside_run(self) -> float | None:
        """When the plan's next run outside the hot-water hours starts (tank_plan.outside_run), for the tank card."""
        plan, s = self.coord.planner.plan, self.settings
        if plan is None or not plan.ok or not s.get("plan_hot_water"):
            return None
        return tank_plan.outside_run(plan.steps, s.get("dhw_from"), s.get("dhw_until"), _time.time())

    async def _fit_history(self):
        """The measured history for the fit, every row set through the one correction (measured_history.
        correct_history_rows) in this order: the flow sensor's zero, the water sensors' offset (WaterCal), then the
        hourly rows. (sources, house rows, hourly rows, 5-minute rows, water correction)"""
        src = dict(self.coord.sources)
        house_src = {**src, SRC_HEAT: HOUSE_HEAT_POWER_ENTITY}
        # sensors whose older Recorder statistics cannot be read (issue #8)
        self.fit_unreadable = []
        house_rows, _ = await fetch_rows(self.hass, house_src, FIT_FETCH_DAYS, self.fit_unreadable)
        for r in house_rows:
            r["q_house"] = True
        # hybrid: the boiler's heat is not measured, so hours with it on are left out of the fits
        src[SRC_BOILER_HEAT] = "sensor.wpo_second_heat_source_heat"
        # far enough back to find the window's heating days (at the start of a season: last spring)
        rows, self.fit_missing = await fetch_rows(self.hass, src, FIT_FETCH_DAYS, self.fit_unreadable)
        self.fit_missing = [e for e in self.fit_missing if e != "sensor.wpo_second_heat_source_heat"]
        rows5 = await fetch_rows_5min(self.hass, src, self.fit_unreadable)
        # the one correction (measured_history.correct_history_rows) on every row set, in this order:
        # (each step in the executor: seconds of work on small hardware, #80)
        job = self.hass.async_add_executor_job
        # 1. the flow sensor's zero (FlowZero): its events from the hours the pump stood still, from every set first.
        #    On a copy: a pump stop measured live meanwhile is kept
        fz = copy.copy(self.coord.flow_zero)
        fz.events, fz.rejected = list(fz.events), list(fz.rejected)
        await job(seed_history, fz, house_rows, rows, rows5)
        self.coord.flow_zero.events = sorted(set(fz.events) | set(self.coord.flow_zero.events))
        self.coord.flow_zero.rejected = fz.rejected
        # 2. the flow part on the 5-minute rows, then the water sensors' absolute offset (WaterCal) estimated from
        #    them (flow-corrected only) and their water part
        await job(correct_history_rows, rows5, self.coord.flow_zero, None)
        if src.get(SRC_HEX_OUT):
            self.coord.watercal.tsat = tsat_from(((MF.entry_for(self.model_code) or {}).get("refrigerant")
                                                  or {}).get("tsat"))
            rng = self.coord.unit_map.hz_range()
            self.coord.watercal.set_model_range(self.coord.unit_map.run_hz(), rng[0] if rng else None)
            await job(self.coord.watercal.estimate, rows5)
        wc = self.coord.water_correction()
        # a heat meter's rows: its values, not corrected (history/heat_meter.py)
        if self.coord.meter_on:
            await job(heat_meter.correct_meter_rows, rows5,
                      self.coord.meter_house_since(self.coord.flow_corr_since))
        await job(correct_history_rows, rows5, None, wc)
        await self.coord.pump.async_fit_pump_passive(rows5)       # the pump's electricity from the history (ADR-0010)
        # 3. the hourly rows: flow and water in one (the house heat power recorded since the live flow correction
        #    is right already); every model takes the water temperatures corrected (the steering keeps the heat
        #    pump's own readings)
        # recorded with another liquid factor (history/liquid.py)
        await job(self.coord.liquid.rescale_rows, house_rows)
        await job(functools.partial(correct_history_rows, house_rows, self.coord.flow_zero, None,
                                    house_since=self.coord.flow_corr_since))
        return src, house_rows, rows, rows5, wc

    async def _fit_hourly(self, src: dict, house_rows: list, rows: list, rows5: list, wc):
        """The hourly rows completed: the heat scaled to the house heat power, the second heat source's hours left
        out, the weather, the building mass, the Other heat sources and the defrost hours.
        (what the heat was measured with, the heat ratio, the house heat per hour, the weather history, defrost hours,
        their time stamps)"""
        job = self.hass.async_add_executor_job
        wx = self._fit_weather()
        used, ratio, house_q = await job(self._hourly_heat, src, house_rows, rows, rows5, wc, wx)
        if self._mass_due():
            self._seed_mass(await job(self._mass_last, rows))
        # Other heat sources: on share and heat per hour (history/other_heat_live.py)
        oh_note = await self.coord.other_heat.rows(rows)
        if oh_note:
            used += "; " + oh_note
        # hours with a defrost (from the long-term statistics): left out of the COP fit and the start-up profile
        dh = await job(defrost_hours, rows)
        dts = [h * 3600.0 for h in sorted(dh)]
        return used, ratio, house_q, wx, dh, dts

    def _hourly_heat(self, src: dict, house_rows: list, rows: list, rows5: list, wc, wx) -> tuple[str, float, dict]:
        """_fit_hourly's work on the rows themselves (in place), in the executor: the corrections, the heat's scale, the
        second heat source's hours and the weather. (what the heat was measured with, the heat ratio, the house heat per
        hour)"""
        used = "heishamon"                             # the corrected measured heat (since step 7 always)
        ratio = 1.0
        house_q = {r["ts"]: r["q"] for r in house_rows if r.get("q") is not None}
        n = self.coord.correct_history(rows, self.coord.flow_corr_since)
        ms = self.coord.meter_since
        # recorded before the heat meter was added: the meter's history instead
        if ms is not None:
            for r in rows:
                if r.get("meter") and r["ts"] < ms:
                    house_q.pop(r["ts"], None)
        if house_q:
            # one scale for the whole window: the house heat power where recorded, before it HeishaMon's heat × the
            # ratio of the two over the hours with both (HeishaMon's own heat reads a few % low)
            ratio, n_both = heat_scale([r for r in rows if not r.get("meter")], house_q)   # HeishaMon's own heat only
            n_house = scale_heat(rows, house_q, ratio)
            used = (f"house heat power ({n_house} h), before that HeishaMon × {ratio:.3f} (ratio from {n_both} h with "
                    f"both)")
        if wc is not None:
            used += (f"; water temperatures corrected by {wc.offset(_time.time()):+.2f} K in {n['water']} h (sensor "
                     f"offset)")
        if n.get("meter"):
            used += f"; flow, water and heat from the heat meter in {n['meter']} h"
        if n["flow"]:
            used += (f"; flow corrected for the flow sensor's zero in {n['flow']} h (now "
                     f"{self.coord.flow_zero.offset(_time.time()):.2f} l/min)")
        n_boiler = drop_boiler_hours(rows)
        if n_boiler:
            used += f"; {n_boiler} hours with the boiler on left out"
        if src.get(SRC_BOILER_ACTIVE) and src[SRC_BOILER_ACTIVE] in self.fit_missing:
            used += f"; Second heat source active ({src[SRC_BOILER_ACTIVE]}) has no statistics (it needs a state class)"
        # one weather source (step 7): the fit's outdoor temperature, wind and sun from the local weather history
        # (Open-Meteo, history/weather_history.py) where it covers the hours; elsewhere the heat pump's outdoor reading
        if wx is not None:
            n_wx = wx.apply(rows, 3600.0)
            wx.apply(rows5, 300.0)
            used += f"; weather from Open-Meteo's history in {n_wx} of {len(rows)} h"
        return used, ratio, house_q

    async def _fit_water_loop(self, src: dict, p_in: Params, ratio: float, wx):
        """The Water loop model on the 5-minute statistics of the last WATER_LOOP_DAYS (house heat power where recorded,
        before that HeishaMon × ratio), corrected like the hourly rows; also the usual pump flow. p_in takes the fitted
        water mass and emitter law. (water loop result, its 5-minute rows, the emitter exponent's note, the days
        note)"""
        rows5h = await fetch_rows_5min_house(self.hass, src, WATER_LOOP_DAYS, HOUSE_HEAT_POWER_ENTITY, ratio)
        job = self.hass.async_add_executor_job
        # the one correction (measured_history)
        await job(self.coord.correct_history, rows5h, self.coord.flow_corr_since)
        if wx is not None:
            await job(wx.apply, rows5h, 300.0)
        lpm_run = [r["lpm"] for r in rows5h if (r.get("f") or 0) >= self.coord.unit_map.run_hz()
                   and (r.get("lpm") or 0) >= 5.0
                   and not (r.get("dhw") or 0) > 0.3]
        if len(lpm_run) >= 12:
            # the unit map's flow (heatpump/unit_live.py)
            self.coord.usual_lpm = rnd(float(statistics.median(lpm_run)), "flow_lpm")
        n_days = len({int(r["ts"]) // 86400 for r in rows5h})
        wl_days = f"water loop on {n_days} days of 5-minute statistics"
        # first the Water loop model (fit_water_loop: the water's capacity, the emitter law's U and n together),
        # then the House model with its room heat from the water node (the bootstrap: the measured heat until
        # the emitter law is usable)
        n_type, fit_n, n_note = self.emitter_n_choice(rows5h)
        wl = await job(fit_water_loop, rows5h, p_in, n_type, fit_n, house_known(p_in))
        if wl.get("water_mass") is not None:
            p_in.water_mass = wl["water_mass"]
        if wl.get("emitter_u") is not None:
            p_in.emitter_u, p_in.emitter_n = wl["emitter_u"], wl["emitter_n"]
        self.water_loop = {**wl, "circuit": circuit_ratio(rows5h), "envelope": water_loop_envelope(rows5h),
                           "n_note": n_note, "fitted_at": _time.time()}
        return wl, rows5h, n_note, wl_days

    async def _fit_house(self, rows, rows5, dh, dts, p_in: Params, wl: dict, n_note: str, wl_days: str, used: str):
        """The House model (fit_all) on the hourly rows, with the Water loop model's result and the fit message."""
        fit = await self.hass.async_add_executor_job(fit_all, rows, p_in, rows5, dh, dts,
                                                     int(self.settings["fit_days"]), wl.get("emitter_u") is not None,
                                                     self.coord.other_heat.fit_sources())
        fit.water_loop = wl
        fit.message += "; " + wl_days
        # the water and the house fitted together (fit._Loop): its U and store
        joint = "water_resistance" in fit.params
        if wl.get("water_mass") is not None:
            if not joint:
                fit.params.update(water_mass=wl["water_mass"], water_resistance=0.0)
            fit.message += (f"; heating water {wl['water_mass']:.2f} kWh/K from {wl['hours']} h of heating "
                            f"(water error {wl['rmse_steady']} → {wl['rmse']} K)")
        else:
            fit.message += f"; heating water: {wl.get('hours', 0)} h of heating, too few (value in use kept)"
        if wl.get("emitter_u") is not None:
            fit.params.update(emitter_u=fit.params["emitter_u"] if joint else wl["emitter_u"],
                              emitter_n=wl["emitter_n"])
            fit.message += f"; emitters U {wl['emitter_u']:g} at n {wl['emitter_n']:g} ({wl.get('n_from')}{n_note})"
        else:
            fit.params.pop("emitter_u", None)
            fit.message += f"; emitter law not used ({wl.get('why')}): the House model on the measured heat"
        fit.message += f"; heat measured with {used}"
        # the house part's own range
        fit.house_envelope = (await self.hass.async_add_executor_job(house_envelope, rows,
                                                                     int(self.settings["fit_days"])))
        # daily: the outdoor offset and the unit map (heatpump/unit_live.py)
        self.hass.async_create_task(self.coord.unit_map.async_update_unit())
        return fit

    def _stats_issue(self, missing: list[str]) -> None:
        """The repair issue "no statistics": chosen sensors without Recorder long-term statistics (no state_class),
        so the fits cannot read their history. Raised at each fit with the sensors and their roles, gone when none."""
        try:
            from homeassistant.helpers import issue_registry as ir
            from ..const import DOMAIN
            if not missing:
                ir.async_delete_issue(self.hass, DOMAIN, STATS_ISSUE)
                return
            roles = {}
            for role, ent in dict(self.coord.sources).items():
                if isinstance(ent, str) and ent in missing:
                    roles.setdefault(ent, role)
            lines = "\n".join(f"- `{e}` ({roles.get(e, '?').replace('_', ' ')})" for e in missing)
            blocks = any(roles.get(e) in STATS_BLOCKING for e in missing)
            ir.async_create_issue(self.hass, DOMAIN, STATS_ISSUE, is_fixable=False, is_persistent=False,
                                  severity=ir.IssueSeverity.ERROR if blocks else ir.IssueSeverity.WARNING,
                                  translation_key=STATS_ISSUE, translation_placeholders={"sensors": lines})
        except Exception as err:  # noqa: BLE001 - a notice only: never break the fit
            _LOGGER.debug("statistics issue: %s", err)

    async def _fit_off_drop(self, fit, rows5h, p_in: Params) -> None:
        """The drop after the heat stops, on the same 5-minute rows (the fitted House model)."""
        p_fit = Params(**{**p_in.as_dict(), **fit.params})
        od = await self.hass.async_add_executor_job(fit_off_drop, rows5h, p_fit, float(self.settings["min_off"]),
                                                    float(self.settings["min_on"]))
        fit.off_drop = od
        if od.get("off_drop") is not None:
            fit.params["off_drop"] = od["off_drop"]
            fit.message += (f"; drop after the heat stops {od['off_drop']:.2f} K from {od['blocks']} off blocks "
                            f"in {od['days']} d of 5-minute data "
                            f"(error {od.get('rmse_before')} → {od.get('rmse_after')} K)")
        else:
            fit.message += f"; drop after the heat stops: {od['blocks']} off blocks, too few (value in use kept)"

    async def _fit_finish(self, fit, apply: bool | None) -> None:
        """Store the fit, apply it (when asked and it learned a house), then replan and set the heating curve. Its 24 h
        error is no limit: on held-out days even a rough fit predicted the room better than the default house (4
        houses)."""
        if self.fit_missing:
            # first in the message: at its end the panel cut it off (#43: a room sensor without statistics, 0 hours)
            fit.message = "no statistics for: " + ", ".join(self.fit_missing) + "; " + fit.message
        self._stats_issue(self.fit_missing)
        short = unreadable_note(getattr(self, "fit_unreadable", None))
        if short:
            fit.message += "; " + short
        self.fit, self.fit_at = fit, dt_util.utcnow()
        await self._store_fit(short)
        if apply is None:                              # a fit from a shortened period is applied only by hand
            apply = bool(self.settings["fit_auto_apply"]) and not short
        applied = bool(apply) and self.apply_fit()
        self.coord._notify()
        if applied:
            await self.coord.planner.async_replan()
            try:                                       # the heat pump's own heating curve from the new House model
                await self.coord.heat_curve.async_update()
            except Exception as err:  # noqa: BLE001 - the curve is a fallback; never fail the fit for it
                _LOGGER.warning("Heating curve not set: %s", err)

    def _fit_inputs(self) -> dict:
        """What a fit is made on besides the history itself, as stored with it: the sources, the settings and the
        version."""
        from ..heatpump.unit_live import _integration_version
        s = self.settings
        return _plain({"version": _integration_version(), "sources": dict(self.coord.sources),
                       "meter": self.coord.meter_on,
                       "other_heat": self.coord.other_heat.sources(),
                       "settings": {k: s.get(k) for k in REUSE_SETTINGS}})

    async def _store_fit(self, short: str) -> None:
        """The fit into its store, with what it was made on. One that failed, was cut short by the Recorder or misses a
        sensor's statistics is marked not to be reused: the next start looks again."""
        try:
            await self.coord._fit_store.async_save({
                "fit": _plain({**dataclasses.asdict(self.fit),
                               "house_envelope": getattr(self.fit, "house_envelope", None)}),
                "fit_at": self.fit_at.timestamp(), "inputs": self._fit_inputs(), "model": self.model_code,
                "reuse": bool(self.fit.ok and not short and not self.fit_missing)})
        except Exception as err:  # noqa: BLE001 - only means a new fit at the next start
            _LOGGER.warning("The fit could not be stored: %s", err)

    async def async_reuse_fit(self) -> bool:
        """At a start or reload: the stored fit taken back instead of a new one, when it is younger than REUSE_S and was
        made on the same sources, settings, Model and version, and the building mass is known (#80: every reload, so
        every changed setting, cost a full fit: minutes on small hardware). What a fit also does at a start is done
        here: the Model looked up and the unit map checked; the Water loop model, the tank model, the water and flow
        corrections and the passive pump fit are in the coordinator's own store."""
        try:
            d = await self.coord._fit_store.async_load() or {}
            age = _time.time() - float(d.get("fit_at") or 0.0)
            if (not d.get("reuse") or not 0 <= age < REUSE_S or d.get("inputs") != self._fit_inputs()
                or self._mass_due()):
                return False
            self.resolve_model()
            if self.model_code is not None and self.model_code != d.get("model"):   # None: not reported yet
                return False
            got = d["fit"]
            fit = FitResult(**{k: math.nan if v is None and k in _NAN_FIELDS else v for k, v in got.items()
                               if k in FitResult.__dataclass_fields__})
            fit.house_envelope = got.get("house_envelope")
        except Exception as err:  # noqa: BLE001 - a broken store only means a new fit
            _LOGGER.warning("The stored fit could not be used: %s", err)
            return False
        self.fit, self.fit_at = fit, dt_util.utc_from_timestamp(float(d["fit_at"]))
        self.fit_missing = []
        self._fit_tried = float(d["fit_at"])           # the fallback (a missed night) counts from it
        self.hass.async_create_task(self.coord.unit_map.async_update_unit())
        _LOGGER.info("The fit of %.1f h ago is still valid: no new fit at this start", age / 3600)
        self.coord._notify()
        return True

    def _mass_due(self) -> bool:
        """No building-mass temperature from the statistics yet, or one older than MASS_INIT_H (after a restart)."""
        return (self.coord.t_mass is None or not self.coord.mass_seeded
                or _time.time() - self.coord.t_mass[0] >= MASS_INIT_H * 3600)

    @staticmethod
    def _mass_last(rows: list[dict]) -> tuple[float, float] | None:
        """(ts, building-mass temperature) at the end of the last statistics hour with a room reading."""
        tm = mass_rows(rows)
        last = next(((r["ts"], v) for r, v in zip(reversed(rows), reversed(tm)) if v is not None
                     and r.get("room") is not None), None)
        return None if last is None else (last[0] + 3600.0, last[1])                # the hour's mean, at its end

    def _seed_mass(self, last: tuple[float, float] | None) -> None:
        if last is None:
            return
        self.coord.t_mass, self.coord.mass_seeded = last, True
        _LOGGER.info("Building-mass temperature from the statistics: %.2f °C", last[1])

    def mass_from_rows(self, rows: list[dict]) -> None:
        """Building-mass temperature from the hourly room statistics, when there is none yet or it is older
        than MASS_INIT_H (after a restart): the last statistics hour, carried to now with the current reading."""
        if self._mass_due():
            self._seed_mass(self._mass_last(rows))

    @callback
    def apply_fit(self) -> bool:
        if not self.fit or not self.fit.ok:
            return False
        # the bias is kept: a fit averages a year of heating days, so it does not take over what the bias
        # learned in the last days (replayed: keeping it cut the 6 h room forecast error 0.138 → 0.123 K)
        for k in FITTED_KEYS + (["emitter_n"] if "emitter_n" in self.fit.params else []):
            if k not in self.fit.params:
                continue
            n = NUM_BY_KEY[f"p_{k}"]
            raw = self.fit.params[k]
            v = round(min(n.max, max(n.min, round(raw / n.step) * n.step)), 6)
            if raw < n.min or raw > n.max:
                _LOGGER.warning("Apply fit: %s = %.4g is outside its range [%s, %s]; clipped to %s", n.key, raw, n.min,
                                n.max, v)
            self.coord.set_setting(n.key, v, replan=False)
            ent = self.coord._entities.get(n.key)
            if ent is not None and ent.hass is not None:
                ent.async_write_ha_state()
        if getattr(self.fit, "other_heat", None):      # the Other heat sources' learned kW (history/other_heat_live.py)
            self.coord.other_heat.learn(self.fit.other_heat)
        # the first days' notice ends after the first applied fit (ha/panel.py)
        self.fit_applied_at = _time.time()
        # the learned values (no entities since step 8)
        self.coord._store.async_delay_save(self.coord._stored, STORE_SAVE_FIT_S)
        self.coord._notify()
        return True

    def params_set(self) -> Params:
        """The model parameters as set (the p_ numbers), without the heat pump's ΔT table."""
        return Params(**{f.removeprefix("p_"): self.settings[f] for f in self.settings if f.startswith("p_")})

    def params(self) -> Params:
        """The model parameters, with the heat pump's ΔT per heat (Params.loop_dt: made with each plan and each fit,
        pumping.loop_dt_table)."""
        p = self.params_set()
        if getattr(self.coord, "_loop_dt", None) is None:
            try:
                self.coord._loop_dt = self.coord.pump.loop_dt_table() or []
            except AttributeError:                     # during set-up, before the sources and the pump are known
                return p
        p.loop_dt = self.coord._loop_dt or None
        try:
            p.unit = self.coord.unit_map.unit_model()                 # the heat pump's numbers (models/unit_view.py)
        except Exception as err:  # noqa: BLE001 - before the Model and its map are known
            _LOGGER.debug("Unit model not available yet: %s", err)
        return p

    def resolve_model(self) -> None:
        """The Model: selected by hand, or 'auto' from the HeishaMon model sensor (the manifest, unit_map.identify)."""
        before = getattr(self, "model_code", None)
        self._resolve_model()
        if self.model_code != before and self.model_code and hasattr(self.coord.unit_map, "async_update_unit"):
            # The model became known (or changed) after the start, e.g. HeishaMon's model sensor loaded later than
            # HeishaOpt: load its unit map now instead of after the daily update.
            self.hass.async_create_task(self.coord.unit_map.async_update_unit(force=True))

    def _resolve_model(self) -> None:
        choice = self.settings["hp_model"]
        if choice == "none":
            self.model_code, self.model_reason = None, "off: no Model, no plan"
        elif choice != "auto":
            ok = MF.entry_for(choice) is not None
            self.model_code = choice if ok else None
            self.model_reason = "selected by hand" if ok else f"{choice} is not supported (not in the manifest)"
        else:
            eid = self.coord.sources.get(SRC_MODEL)
            st = self.hass.states.get(eid) if eid else None
            sig = getattr(getattr(self.coord, "model_bytes", None), "signature", None)
            raw = effective_raw(st.state if st else None, sig)
            e = MF.identify(raw)
            self.model_code = e["code"] if e else None
            if e and raw == sig:
                self.model_reason = f"auto: HeishaMon's model bytes {raw} (MQTT; {eid} does not know this Model)"
            elif e:
                self.model_reason = f"auto: {eid} reports {raw}"
            elif not eid:
                self.model_reason = "auto: no model sensor configured"
            else:
                self.model_reason = f"auto: model '{raw}' is not supported (no unit map for it)"

    def build_ramp(self, step: int) -> list[tuple[float, float]]:
        """(heat, electricity) fraction of steady state per plan step after a compressor start."""
        prof = self.fit.start_profile if self.fit and self.fit.start_profile else None   # else linear
        out: list[tuple[float, float]] = []
        if prof:
            per = max(1, step // 5)
            for k in range(0, len(prof) - per + 1, per):
                chunk = prof[k:k + per]
                out.append((sum(c["heat"] for c in chunk) / per, sum(c["elec"] for c in chunk) / per))
        else:
            R = float(self.settings["start_ramp_min"])
            a = 0.0
            while a < R:
                b = a + step
                if b <= R:
                    h = (a + b) / (2 * R)
                else:
                    h = ((R - a) * (a + R) / (2 * R) + (b - R)) / step
                out.append((h, h))                     # linear: electricity follows heat
                a = b
        while out and abs(out[-1][0] - 1) < RAMP_TRIM[0] and abs(out[-1][1] - 1) < RAMP_TRIM[1]:
            out.pop()                                  # trailing steps already at steady state
        return [(rnd(h, "ratio"), rnd(e, "ratio")) for h, e in out]

    def model_freq_steps(self) -> list | None:
        """The Model file's frequency_max_steps of this heat pump's Model as [(up_to_c or None, max_hz)] when known up
        to the warmest (the single source of the known steps), else None."""
        files = self._limits_files()
        fs = FL.file_steps(files[3]) if files else None
        return fs if fs and fs[-1][0] is None else None

    def freq_steps(self) -> list | None:
        """The compressor's frequency steps: the Model's frequency_max_steps (known up to the warmest), else the
        frequency limits in use (the Model's rows with their blanks filled: frequency_limits.resolve) as steps."""
        known = self.model_freq_steps()
        if known:
            return known
        lim = self.frequency_limits()
        if not lim:
            return None
        return FL.steps_from_grid(lim["rows"])         # the steps' unknown part filled (Series, interpolated)

    def _limits_files(self) -> tuple[list, list | None, list | None, list | None] | None:
        """(grid, the Model's rows, the Series' rows, the Model's frequency_max_steps) of this heat pump's Model from
        the manifest, or None."""
        fr = (MF.entry_for(getattr(self, "model_code", None)) or {}).get("frequency") or {}
        if not fr.get("grid"):
            return None
        return list(fr["grid"]), fr.get("model_rows"), fr.get("series_rows"), fr.get("max_steps")

    def _max_monotonic(self) -> bool:
        """Whether this Model's maximum frequency never decreases as it gets colder (R410A / R32; an R290 unit may dip;
        the manifest's frequency.max_monotonic, missing: yes)."""
        fr = (MF.entry_for(getattr(self, "model_code", None)) or {}).get("frequency") or {}
        return fr.get("max_monotonic", True) is not False

    def frequency_limits(self) -> dict | None:
        """The limits in use per grid point, each value with its origin, and the status (which points are interpolated
        or unknown): the Model's and Series' rows from the manifest alone (ADR-0011: nothing is learned on site; the
        unit's own history goes into the frequency report). Kept per Model and manifest entry."""
        entry = MF.entry_for(getattr(self, "model_code", None))
        key = (getattr(self, "model_code", None), id(entry))
        lim = getattr(self, "freq_limits", None)
        if lim is not None and lim.get("key") == key:
            return lim
        files = self._limits_files()
        if not files:
            self.freq_limits = None
            return None
        grid, mrows, srows, msteps = files
        res = FL.resolve(mrows, srows, grid, msteps, self._max_monotonic())
        lim = self.freq_limits = {"rows": res, "status": FL.status(res), "key": key}
        return lim

    BALANCE_WIND_HIGH = 30.0      # km/h: the windy day (a daily mean wind this high is a stormy day here)
    BALANCE_SUN_HIGH = 80.0       # W/m²: the sunny day (daily mean irradiance of a clear winter day in NL)

    def _balance_key(self, p: Params) -> tuple:
        """What the heat balance depends on, by value (#80: the unit view is a new copy with every params(), so its
        id never matched and the balance was computed with every sensor update): the fit, the comfort target, the
        unit map with its limits, steps and usual flow, the alternative sensor and the climate (refetched yearly)."""
        u = p.unit
        unit = None if u is None else (repr(u.key()), repr(getattr(u, "limits", None)), repr(getattr(u, "steps", None)),
                                       round(float(getattr(u, "lpm", 0.0) or 0.0), 1))
        return (id(self.fit), self.fit_at, self.settings.get("target_temp"), unit, self._alt_boost(),
                id(getattr(getattr(self.coord, "forecast", None), "_clim", None)))

    def heat_balance(self) -> dict | None:
        """The heat balance for the Fit status sensor, whose attributes are built with every update: the last one
        computed, again after BALANCE_CACHE_S or sooner after a fit, a new comfort target, unit map or climate. The
        calculation takes seconds on small hardware (#80: 8 s on a Home Assistant Green), so in Home Assistant it runs
        in the executor and the sensor shows the previous balance until it is done; without a running event loop
        (tests) it is computed at once."""
        import asyncio
        p = self.params()
        key = self._balance_key(p)
        hit = getattr(self, "_balance_cache", None)
        now = _time.monotonic()
        if hit is not None and hit[0] == key and now - hit[1] < BALANCE_CACHE_S:
            return hit[2]
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            out = self.heat_balance_now()
            self._balance_cache = (key, now, out)
            return out
        if getattr(self, "_balance_busy", None) != key:
            self._balance_busy = key
            inputs = self._balance_inputs(p)
            self.hass.async_create_task(self._async_balance(key, inputs))
        return None if hit is None else hit[2]

    async def _async_balance(self, key: tuple, inputs: dict | None) -> None:
        """The balance in the executor; then the sensors are updated."""
        try:
            out = None if inputs is None else await self.hass.async_add_executor_job(self._balance_calc, inputs)
        except Exception as err:  # noqa: BLE001 - the balance is for the dashboard only
            _LOGGER.warning("Heat balance failed: %s", err)
            out = None
        finally:
            self._balance_busy = None
        self._balance_cache = (key, _time.monotonic(), out)
        self.coord._notify()

    def heat_balance_now(self) -> dict | None:
        """The heat balance, computed now (heat_balance keeps it): _balance_calc on _balance_inputs."""
        inputs = self._balance_inputs(self.params())
        return None if inputs is None else self._balance_calc(inputs)

    def _balance_inputs(self, p: Params) -> dict | None:
        """Everything the balance reads from Home Assistant and the coordinator, gathered in the event loop, so
        _balance_calc can run in the executor; None: no unit map or plan settings (no balance)."""
        if p.unit is None:                             # no unit map: not supported (no plan, no balance)
            return None
        try:
            s = self.coord.planner.opt_settings()
        except (KeyError, TypeError, ValueError):
            return None
        fs = self.freq_steps()
        learned = bool(p.unit is not None and fs and self.coord.sources.get(SRC_OUT_HP))
        alt = learned and self._alt_boost()       # the switch is a source only with use_alt on
        a, b, _ = self.coord.live.alt_params() if alt else (0.0, 0.0, None)
        return {"p": p, "s": s, "tin": float(self.settings["target_temp"]), "fs": fs, "learned": learned, "alt": alt,
                "alt_ab": (a, b), "clim": getattr(getattr(self.coord, "forecast", None), "_clim", None)}

    def _balance_calc(self, inp: dict) -> dict:
        """Heat demand over a day against the most the heat pump can give, per outdoor temperature (the dashboard's What
        it learned). Demand: the house model's steady heat to hold the comfort target, no sun, the mean internal gains,
        at the reference wind (WIND_REF km/h); as a band from a calm sunny day (BALANCE_SUN_HIGH W/m² daily mean) to a
        windy grey day (BALANCE_WIND_HIGH km/h, no sun). Maximum: the learned capacity at the frequency limit of the
        expected heat-pump reading, without and with the alternative sensor (calm reference wind; the unit map's heat at
        that frequency), else the min/max output settings; and what the radiators give at the maximum water temperature.
        Below `short_below` (°C) the demand is more than the heat pump without the alternative sensor gives over a day,
        or needs hotter water than Max flow temperature; below `short_below_alt` the same with it; `short_below_hp`: by
        the heat pump alone (with the sensor when it is in use). Pure: runs in the executor (_balance_inputs gathers
        what it reads)."""
        p, s, tin, fs, learned, alt = inp["p"], inp["s"], inp["tin"], inp["fs"], inp["learned"], inp["alt"]
        alt_a, alt_b = inp["alt_ab"]

        def demand(t: float, wind: float, sun: float = 0.0, room: float | None = None) -> float:
            room = tin if room is None else room
            return max(0.0, (p.heat_loss + p.heat_loss_wind * wind) * (room - t) - p.internal_heat_gain
                       - sun_kw(p, sun, sun))

        def most(t: float, on: bool, q_need: float | None = None, room: float | None = None) -> float | None:
            air = t + local_air(p, 0.0, WIND_REF)       # the air at the unit (the map's) = its reading, sensor off
            if not learned:
                return None if on else qmax_at(p, s, air, None, air)
            hz = plan_limit(fs, alt_reading(t, alt_a, alt_b) if on else air)
            room_ = tin if room is None else room
            f = min(s.flow_max, flow_for(p, demand(t, WIND_REF) if q_need is None else q_need, room_))
            q = None if hz is None else unit_of(p).heat(hz, air, f)
            if on:
                off = most(t, False, q_need, room)
                return None if q is None else max(q, off or 0.0)
            return q

        def too_hot(q: float, room: float) -> bool:
            """The emitters need hotter water than Max flow temperature for this heat."""
            return p.emitter_u > 0 and q > 0 and flow_for(p, q, room) > s.flow_max + 1e-6

        def crossing(on: bool, wind: float = WIND_REF, sun: float = 0.0, water: bool = True) -> float | None:
            prev = None
            for k in range(250, -301, -1):             # from +25 °C down to −30 °C in 0.1 K
                t = k / 10.0
                q = most(t, on)
                if q is None:
                    return None
                need = demand(t, wind, sun)
                short = need > q or (water and too_hot(need, tin))
                if short and prev is not None:
                    return rnd(t + 0.05, "temperature")
                prev = t
                if short:
                    return rnd(t, "temperature")
            return None
        rad = None
        if p.emitter_u > 0:                            # the most the emitters give at Max flow temperature
            rad, hi = 0.0, p.emitter_u * max(0.0, s.flow_max - tin) ** p.emitter_n
            for _ in range(30):
                mid = 0.5 * (rad + hi)
                rad, hi = (rad, mid) if too_hot(mid, tin) else (mid, hi)

        def r(v):
            return None if v is None else rnd(v, "power_kw")

        def max_room(t: float, on: bool, wind: float = WIND_REF, sun: float = 0.0) -> float | None:
            """Highest room temperature (24 h mean, 10…30 °C in 0.1 K) the heat pump holds at outdoor t: the demand at
            that room temperature within the most it can give at the flow it then needs, and that flow within
            flow_max."""
            best = None
            for k in range(100, 301):
                room = k / 10.0
                q = demand(t, wind, sun, room)
                if too_hot(q, room):
                    break
                m = most(t, on, q, room)
                if m is None:
                    return None
                if q > m:
                    break
                best = room
            return 10.0 if best is None else best
        wh, sh = self.BALANCE_WIND_HIGH, self.BALANCE_SUN_HIGH
        # per °C: typical day (reference wind, no sun), windy grey day (worst), the max without and with the
        # alternative sensor, calm sunny day (best)
        pts = [[t, r(demand(t, WIND_REF)), r(demand(t, wh)), r(most(t, False)), r(most(t, True) if alt else None),
                r(demand(t, 0.0, sh))] for t in range(-20, 21)]
        return {"target": tin, "wind_kmh": [WIND_REF, wh], "sun_wm2": sh, "radiators_kw": r(rad),
                "flow_max": s.flow_max,
                "capacity": "unit map" if learned else "settings",
                "short_below": crossing(False), "short_below_alt": crossing(True) if alt else None,
                "short_below_hp": crossing(alt, water=False),
                "short_below_range": [crossing(False, 0.0, sh), crossing(False, wh)],
                "short_below_alt_range": [crossing(True, 0.0, sh), crossing(True, wh)] if alt else None,
                "points": pts,
                # per °C: highest room temperature held over a day, typical / windy grey (worst) / calm sunny (best),
                # with the alternative sensor when it is in use
                "max_room": [[t, max_room(t, alt), max_room(t, alt, wh), max_room(t, alt, 0.0, sh)]
                             for t in range(-20, 21)],
                # per °C: days per year with that daily mean outdoor temperature here, and the share of winters
                # with a day that cold or colder (None: not fetched yet)
                "climate": ([[t, climate.days_per_year(clim, t), climate.winter_chance(clim, t)]
                             for t in range(-20, 21)]
                            if (clim := inp["clim"]) else None),
                "climate_years": len((clim or {}).get("winter_min") or []) or (clim or {}).get("years")}

    def _set_readings(self, steps: list) -> None:
        """Per step the air at the outdoor unit (Step.t_air_unit: every unit-map lookup of the step is read there, owner
        14 Dec 2026; the house's weather stays the forecast t_out) and the heat pump's own outdoor reading the plan
        expects (Step.t_reading, Step.t_reading_alt): the frequency limits go by it, as the heat pump's do (owner, 14
        Dec 2026: the limits only bound the map's grid; per plan period the forecast reading sets them). The same
        definition as the live steering's for the steps ahead (live._alt_decide): sensor off the forecast + the local
        shift (model.local_air: offset, sun, wind, learned from the heat pump's own reading against the station, so its
        sensor's offset is in it); sensor on (the switch a source, i.e. *Use the alternative outdoor sensor* on) T +
        offset + slope·T (live.alt_expect: learned, else the settings). Without a learned shift (the defaults 0) the
        reading is the forecast itself."""
        p = self.params()
        has_alt = self._alt_boost()
        aux = self.coord.unit_map.aux_loads() if hasattr(self.coord.unit_map, "aux_loads") else None
        for st in steps:
            st.t_air_unit = st.t_reading = st.t_out + local_air(p, st.irr, st.wind)
            st.t_reading_alt = self.coord.live.alt_expect(st.t_out) if has_alt else None
            if aux is not None:                       # the Unit heaters (ADR-0010)
                st.aux_on_kw = aux.heaters_kw(st.t_air_unit, True).kw
                st.aux_off_kw = aux.heaters_kw(st.t_air_unit, False).kw

    def _alt_boost(self) -> bool:
        """The alternative sensor is in use (a source only with use_alt on) and reads with an offset."""
        return bool(self.coord.sources.get(SRC_ALT)) and self.coord.live.alt_boost()

    def _set_capacity(self, steps: list) -> None:
        """Maximum output per step: the unit map's heat at the frequency limit at the expected heat-pump reading
        (_set_readings: real forecast + learned offset), without and (if the switch is a source) with the
        alternative sensor."""
        self._set_readings(steps)
        fs = self.freq_steps()
        p = self.params()
        if not (p.unit is not None and fs and self.coord.sources.get(SRC_OUT_HP)):
            return
        has_alt = self._alt_boost()
        flow_max, flow_min = float(self.settings["flow_max"]), float(self.settings["flow_min"])
        unit = unit_of(p)

        def capacity_kw(hz, t, room):
            """The unit's heat at the frequency limit hz, with its outlet at what the emitters need for that heat at the
            room the plan aims for (model.flow_for), between flow_min and flow_max: the frequency limit leads. Until 11
            Dec 2026 the outlet was flow_max, so at a cooler outlet the heat cap was reached below the limit."""
            if hz is None:
                return None
            q = unit.heat(hz, t, flow_max)
            for _ in range(CAPACITY_ITER):
                f = min(flow_max, max(flow_min, flow_for(p, q, room)))
                q_new = unit.heat(hz, t, f)
                if abs(q_new - q) < 0.005:
                    return q_new
                q = q_new
            return q
        # the reading expected per step: off the air at the unit, on the sensor
        for st in steps:
            room = next((x for x in (st.tmax, st.target, st.tmin) if x is not None), None)
            if room is None:
                room = float(self.settings.get("target_low") or 20.0)
            hz_off = plan_limit(fs, st.t_reading)      # the heat at the air at the unit, the limit at the reading
            q_off = capacity_kw(hz_off, st.t_air_unit, room)
            if q_off is None:
                continue
            hz_on = plan_limit(fs, st.t_reading_alt) if has_alt else None
            q_on = capacity_kw(hz_on, st.t_air_unit, room) if has_alt else None
            st.qmax_off = q_off if has_alt else None
            st.qmax = max(q_off, q_on or 0.0)
            # the frequency limit behind qmax (the graphs' maximum frequency): the step at the reading the unit sees
            st.hz_lim = hz_on if q_on is not None and q_on > q_off else hz_off
            st.hz_lim_off = hz_off if has_alt else None

    def emitter_n_choice(self, rows: list[dict] | None = None) -> tuple[float, bool, str]:
        """The emitter exponent until the Water loop model fits it to ± 0.1, and whether it may fit it: the emitter
        type is fitted, not asked (the setting *Emitter type* that pinned it was removed in step 7): the last certain
        fit, else the neutral start 1.2; n is fitted only on water temperatures that are
        right: corrected ones, or a heat meter's own (#103) where nearly all the rows are the meter's: before it the
        rows are HeishaMon's, uncorrected with the correction off. (n_default, fit_n, note)"""
        from ..models.water_loop_fit import EMITTER_N_START
        h = getattr(self, "water_loop", None) or {}
        last = h.get("emitter_n_fitted") if h.get("emitter_n_ok") else None
        n0, src = (float(last), "the last certain fit") if last is not None else (EMITTER_N_START, "the start value")
        metered = (self.coord.meter_on and bool(rows)
                   and sum(1 for r in rows if r.get("meter")) >= heat_meter.FIT_N_SHARE * len(rows))
        if not metered and not (self.settings.get("correct_water_temps") and self.coord.watercal.days):
            return n0, False, f"; {src}: n not fitted, the water temperatures are not corrected"
        return n0, True, f"; else {src}"
