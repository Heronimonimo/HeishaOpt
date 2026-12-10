"""The weekly fit and applying it: the fitted parameters, the capacity table, the learned frequency-limit
capacity and the start-up ramp the optimiser uses. A mixin of WpoCoordinator (coordinator.py)."""
from __future__ import annotations

import logging
import math
import time as _time

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .capacity import capacity_kw, fit_capacity, learn_steps, plan_limit
from .capacity import capacity_kw as _capacity_kw
from . import frequency_limits as FL
from .config import CFG
from .const import (SRC_HEX_OUT, FITTED_KEYS, NUM_BY_KEY, SRC_ALT, SRC_BOILER_ACTIVE, SRC_BOILER_HEAT, SRC_FREQ, SRC_HEAT, SRC_HP_PRESSURE,
                    SRC_MODEL, SRC_OUT_HP)
from .defrost import defrost_hours
from .fit import FitResult, drop_boiler_hours, fit_all, fit_off_drop, fit_water_loop, heat_scale, house_known, heating_days, scale_heat
from .measured_history import (house_rows_own, merge_house_rows, HOUSE_HEAT_POWER_ENTITY, circuit_ratio, correct_rows, envelope as hyd_envelope, fetch_rows,
                               fetch_rows_5min, fetch_rows_5min_house, house_envelope, seed_from_rows)
from .reference_tables import lookup
from .reference_tables_data import TABLES
from .model import WIND_REF, Params, flow_for, local_air, mass_rows, sun_kw, unit_of
from . import unitmap as UM
from .unitmap import SOURCE_DEFAULTS as UM_DEFAULTS
from . import climate, hardware_config, heishamon_models, reference_tables
from .optimizer import qmax_at

# the parts of the coordinator log under its name, as before the split into modules
_LOGGER = logging.getLogger(__name__.rpartition(".")[0] + ".coordinator")
_FIT, _LIVE = CFG["fit"], CFG["live"]
FIT_FETCH_DAYS = _FIT["fetch_days"]         # hourly statistics fetched for the fit (it uses the last fit_days heating days of them)
CAP_FETCH_DAYS = _FIT["capacity_fetch_days"]  # hourly statistics for the frequency-limit capacity fit
MASS_INIT_H = CFG["house"]["mass_init_h"]   # a building-mass temperature older than this is taken again from the statistics
RAMP_TRIM = (_LIVE["ramp_trim_heat"], _LIVE["ramp_trim_elec"])  # trailing ramp steps this close to steady are dropped
STORE_SAVE_FIT_S = CFG["timing"]["store_save_fit_s"]  # store write delay after Apply fit


FLOW_REF_DEFAULT = 35.0      # °C: the flow the learned capacity holds for when the fit did not record one


class FittingMixin:
    def _fit_weather(self):
        """The local weather history (Open-Meteo, the weather source since step 7) for the fits, when it holds any hours."""
        wx = getattr(self, "wx_hist", None)
        if wx is None or not wx.rows:
            return None
        return wx

    async def async_fit(self, apply: bool | None) -> bool:
        """apply: True/False, or None = follow the 'Apply fit automatically' switch. False when a fit already runs
        (this request is dropped)."""
        if self.activity.running("fit"):
            return False
        self.activity.start("fit")
        self._notify()
        try:
            await self._async_fit(apply)
        finally:
            self.activity.end("fit", self.fit.message if self.fit else "no result")
            self._notify()
        return True

    async def _async_fit(self, apply: bool | None) -> None:
        self._fit_tried = _time.time()
        try:
            src = dict(self.sources)
            # the heat: the corrected measured heat (since step 7 always; the former setting *Heat measurement*: auto)
            used = "heishamon"
            ratio = 1.0
            net_src = {**src, SRC_HEAT: HOUSE_HEAT_POWER_ENTITY}
            net_rows, _ = await fetch_rows(self.hass, net_src, FIT_FETCH_DAYS)
            seed_from_rows(self.flow_zero, net_rows)
            for r in net_rows:
                r["q_net"] = True
            correct_rows(net_rows, self.flow_zero, self.flow_corr_since)   # net heat before the live correction
            net_q = {r["ts"]: r["q"] for r in net_rows if r.get("q") is not None}
            # hybrid: the boiler's heat is not measured, so hours with it on are left out of the fits
            src[SRC_BOILER_HEAT] = "sensor.wpo_boiler_heat"
            # far enough back to find the window's heating days (at the start of a season: last spring)
            rows, self.fit_missing = await fetch_rows(self.hass, src, FIT_FETCH_DAYS)
            # the flow sensor's zero (measured_history.FlowZero): zero events from the hours the pump stood still, then the
            # flow and the flow-based heat corrected (the net heat recorded since the live correction is right already)
            seed_from_rows(self.flow_zero, rows)
            n_corr = correct_rows(rows, self.flow_zero, self.flow_corr_since)
            self.fit_missing = [e for e in self.fit_missing if e != "sensor.wpo_boiler_heat"]
            if net_q:
                # one scale for the whole window: the net heat where recorded, before it HeishaMon's heat × the
                # ratio of the two over the hours with both (HeishaMon's own heat reads a few % low)
                ratio, n_both = heat_scale(rows, net_q)
                n_net = scale_heat(rows, net_q, ratio)
                used = f"net heat ({n_net} h), before that HeishaMon × {ratio:.3f} (ratio from {n_both} h with both)"
            rows5 = await fetch_rows_5min(self.hass, src)
            seed_from_rows(self.flow_zero, rows5)
            correct_rows(rows5, self.flow_zero, None)
            # the water sensors' absolute offset (measured_history.WaterCal): estimated from the 5-minute data (flow-corrected
            # only), then the water part of the one correction (correct_history_rows) on both; every model takes
            # the water temperatures corrected (the steering keeps the heat pump's own readings)
            if src.get(SRC_HEX_OUT):
                await self.hass.async_add_executor_job(self.watercal.estimate, rows5)
            if self.settings.get("correct_water_temps") and self.watercal.days:
                n_w = self.watercal.correct_rows(rows)
                self.watercal.correct_rows(rows5)
                used += f"; water temperatures corrected by {self.watercal.offset(_time.time()):+.2f} K in {n_w} h (sensor offset)"
            if n_corr:
                used += f"; flow corrected for the flow sensor's zero in {n_corr} h (now {self.flow_zero.offset(_time.time()):.2f} l/min)"
            n_boiler = drop_boiler_hours(rows)
            if n_boiler:
                used += f"; {n_boiler} hours with the boiler on left out"
            if src.get(SRC_BOILER_ACTIVE) and src[SRC_BOILER_ACTIVE] in self.fit_missing:
                used += f"; Boiler active ({src[SRC_BOILER_ACTIVE]}) has no statistics (it needs a state class)"
            # one weather source (step 7): the fit's outdoor temperature, wind and sun from the local weather history
            # (Open-Meteo, weather_history.py) where it covers the hours; the user's sensors are diagnostics only
            wx = self._fit_weather()
            if wx is not None:
                n_wx = wx.apply(rows, 3600.0)
                wx.apply(rows5, 300.0)
                used += f"; weather from Open-Meteo's history in {n_wx} of {len(rows)} h"
            self.mass_from_rows(rows)
            oh_note = await self.other_heat_rows(rows)   # Other heat sources: on share and heat per hour (heatsources.py)
            if oh_note:
                used += "; " + oh_note
            # hours with a defrost (from the long-term statistics): left out of the COP fit and the start-up profile
            dh = defrost_hours(rows)
            dts = [h * 3600.0 for h in sorted(dh)]
            self.resolve_table()                       # right after a restart no plan has looked it up yet
            self._loop_dt = self.loop_dt_table() or []  # the water's mean from outlet and inlet (Params.loop_dt)
            table = TABLES.get(self.table_key) if self.table_key else None
            p_in = self.params()
            # all 5-minute statistics in the fit window: net heat where recorded, before that HeishaMon × ratio
            rows5h = await fetch_rows_5min_house(self.hass, src, int(self.settings["fit_days"]), HOUSE_HEAT_POWER_ENTITY,
                                                 ratio if net_q else 1.0)
            self.correct_history(rows5h, self.flow_corr_since)   # the one correction (measured_history)
            # the Water loop model and the off-drop fit: the integration's own 5-minute history (180 days, the
            # water corrected as it was measured) over the House model's window; the recorder only on days before
            # the own history kept the water
            hd = sorted(heating_days(rows))[-int(self.settings["fit_days"]):]
            span = (_time.time() - hd[0] * 86400) / 86400 + 1 if hd else float(self.settings["fit_days"])
            own, own_days = house_rows_own(self.mhist.rows, span, _time.time(), bool(self.settings.get("hybrid")))
            keep = set(hd)
            rows5h = [r for r in merge_house_rows(own, own_days, rows5h) if not keep or int(r["ts"]) // 86400 in keep]
            if wx is not None:
                wx.apply(rows5h, 300.0)
            wl_days = (f"water loop on {len(own_days & keep) if keep else len(own_days)} days of own 5-minute history")
            # first the Water loop model (fit_water_loop: the water's capacity, the emitter law's U and n together),
            # then the House model with its room heat from the water node (the bootstrap: the measured heat until
            # the emitter law is usable)
            n_type, fit_n, n_note = self.emitter_n_choice()
            wl = await self.hass.async_add_executor_job(fit_water_loop, rows5h, p_in, n_type, fit_n, house_known(p_in))
            if wl.get("water_mass") is not None:
                p_in.water_mass = wl["water_mass"]
            if wl.get("emitter_u") is not None:
                p_in.emitter_u, p_in.emitter_n = wl["emitter_u"], wl["emitter_n"]
            self.water_loop = {**wl, "circuit": circuit_ratio(rows5h), "envelope": hyd_envelope(rows5h),
                               "n_note": n_note, "fitted_at": _time.time()}
            fit = await self.hass.async_add_executor_job(fit_all, rows, p_in, rows5, dh, dts, table,
                                                         int(self.settings["fit_days"]), wl.get("emitter_u") is not None,
                                                         self.heat_sources())
            fit.water_loop = wl
            fit.message += "; " + wl_days
            if wl.get("water_mass") is not None:
                fit.params["water_mass"] = wl["water_mass"]
                fit.message += (f"; heating water {wl['water_mass']:.2f} kWh/K from {wl['hours']} h of heating "
                                f"(water error {wl['rmse_steady']} → {wl['rmse']} K)")
            else:
                fit.message += f"; heating water: {wl.get('hours', 0)} h of heating, too few (value in use kept)"
            if wl.get("emitter_u") is not None:
                fit.params.update(emitter_u=wl["emitter_u"], emitter_n=wl["emitter_n"])
                fit.message += f"; emitters U {wl['emitter_u']:g} at n {wl['emitter_n']:g} ({wl.get('n_from')}{n_note})"
            else:
                fit.params.pop("emitter_u", None)
                fit.message += f"; emitter law not used ({wl.get('why')}): the House model on the measured heat"
            fit.message += f"; heat measured with {used}"
            fit.house_envelope = house_envelope(rows, int(self.settings["fit_days"]))   # the house part's own range
            self.hass.async_create_task(self.async_update_unit_factors())   # daily: the unit factors (unit_factors.py)
            self.hass.async_create_task(self.async_learn_frequency_limits())   # the blanks of the Model file's limits
            if fit.ok:
                # the drop after the heat stops, on the same 5-minute rows (the fitted house model)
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
            if src.get(SRC_OUT_HP) and src.get(SRC_FREQ):
                cap_rows, _ = await fetch_rows(self.hass, src, CAP_FETCH_DAYS)
                self.correct_history(cap_rows, self.flow_corr_since)
                if net_q:
                    scale_heat(cap_rows, net_q, ratio)
                known = self.model_freq_steps()
                fs = known or await self.hass.async_add_executor_job(learn_steps, cap_rows)
                fit.capacity = await self.hass.async_add_executor_job(fit_capacity, cap_rows, fs) or {}
                if fs:
                    fit.capacity.update(steps=fs, steps_source="the Model file" if known else "learned from the history")
                if not fit.capacity.get("levels"):
                    fit.message += "; capacity: too few hours at the frequency limit, table kept"
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Fit failed")
            fit = FitResult(ok=False, message=f"error: {err}")
        if self.fit_missing:
            fit.message += "; no statistics for: " + ", ".join(self.fit_missing)
        self.fit, self.fit_at = fit, dt_util.utcnow()
        if apply is None:
            apply = bool(self.settings["fit_auto_apply"])
        good = fit.ok and math.isfinite(fit.house_rmse_24h) and fit.house_rmse_24h <= self.settings["fit_max_rmse"]
        if apply and good:
            self.apply_fit()
        self._notify()
        if apply and good:
            await self.async_replan()
            try:                                       # the heat pump's own heating curve from the new House model
                await self.async_curve_update()
            except Exception as err:  # noqa: BLE001 - the curve is a fallback; never fail the fit for it
                _LOGGER.warning("Heating curve not set: %s", err)

    def mass_from_rows(self, rows: list[dict]) -> None:
        """Building-mass temperature from the hourly room statistics, when there is none yet or it is older
        than MASS_INIT_H (after a restart): the last statistics hour, carried to now with the current reading."""
        if self.t_mass is not None and self.mass_seeded and _time.time() - self.t_mass[0] < MASS_INIT_H * 3600:
            return
        tm = mass_rows(rows)
        last = next(((r["ts"], v) for r, v in zip(reversed(rows), reversed(tm)) if v is not None and r.get("room") is not None), None)
        if last is None:
            return
        ts, v = last[0] + 3600.0, last[1]                # the hour's mean, at its end
        self.t_mass, self.mass_seeded = (ts, v), True
        _LOGGER.info("Building-mass temperature from the statistics: %.2f °C", v)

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
                _LOGGER.warning("Apply fit: %s = %.4g is outside its range [%s, %s]; clipped to %s", n.key, raw, n.min, n.max, v)
            self.set_setting(n.key, v, replan=False)
            ent = self._entities.get(n.key)
            if ent is not None and ent.hass is not None:
                ent.async_write_ha_state()
        if self.fit.capacity.get("levels"):
            self.capacity = {k: self.fit.capacity[k] for k in ("levels", "slope", "hours", "steps", "steps_source")
                             if k in self.fit.capacity}
        if getattr(self.fit, "other_heat", None):      # the Other heat sources' learned kW (heatsources.py)
            self.learn_heat_sources(self.fit.other_heat)
        self._store.async_delay_save(self._stored, STORE_SAVE_FIT_S)   # the learned values (no entities since step 8)
        self._notify()
        return True

    def params_set(self) -> Params:
        """The model parameters as set (the p_ numbers), without the heat pump's ΔT table."""
        return Params(**{f.removeprefix("p_"): self.settings[f] for f in self.settings if f.startswith("p_")})

    def params(self) -> Params:
        """The model parameters, with the heat pump's ΔT per heat (Params.loop_dt: made with each plan and each fit,
        pumping.loop_dt_table)."""
        p = self.params_set()
        if getattr(self, "_loop_dt", None) is None:
            try:
                self._loop_dt = self.loop_dt_table() or []
            except AttributeError:                     # during set-up, before the sources and the pump are known
                return p
        p.loop_dt = self._loop_dt or None
        try:
            p.unit = self.unit_model()                 # the heat pump's numbers (unitmap.py)
        except Exception as err:  # noqa: BLE001 - before the hardware files are read: the defaults
            _LOGGER.debug("Unit model not available yet: %s", err)
        return p

    def resolve_table(self) -> None:
        """Pick the capacity table: selected model, or 'auto' from the HeishaMon model sensor."""
        before = getattr(self, "table_key", None)
        self._resolve_table()
        if self.table_key != before and self.table_key and hasattr(self, "async_update_unit_factors"):
            # The model became known (or changed) after the start, e.g. HeishaMon's model sensor loaded later than
            # HeishaOpt: work out the unit factors and the unit map now instead of after the daily update.
            self.hass.async_create_task(self.async_update_unit_factors(force=True))

    def _resolve_table(self) -> None:
        choice = self.settings["hp_model"]
        if choice == "none":
            self.table_key, self.table_reason = None, "off: min/max heat output settings are used"
        elif choice != "auto":
            self.table_key, self.table_reason = choice, "selected by hand"
        else:
            eid = self.sources.get(SRC_MODEL)
            st = self.hass.states.get(eid) if eid else None
            raw = st.state if st else None
            key, alias = lookup(raw), None
            if not key and raw:
                alias = self._model_alias(raw)
                key = alias
            self.table_key = key
            if key and alias:
                self.table_reason = f"auto: {eid} reports {raw}, taken as {key} (the Model file's heishamon_codes)"
            elif key:
                self.table_reason = f"auto: {eid} reports {raw}"
            elif not eid:
                self.table_reason = "auto: no model sensor configured; min/max heat output settings are used"
            else:
                unit = heishamon_models.outdoor_code(raw)
                self.table_reason = (f"auto: model '{raw}' (outdoor unit WH-{unit}) has no table; min/max heat output "
                                     f"settings are used" if unit else
                                     f"auto: model '{raw}' has no table; min/max heat output settings are used")

    def _model_alias(self, raw: str) -> str | None:
        """The Model (and its reference table) for a HeishaMon model code that has no table of its own, from the Model
        files' heishamon_codes (e.g. WH-MXC09H3E5 → MXC09H3E8); None when no Model claims it."""
        try:
            models = self.fitted_model().models or {}
        except Exception:  # noqa: BLE001 - the hardware files are optional for the table choice
            return None
        code = hardware_config.model_for_report(raw, models)
        if not code:
            return None
        tab = hardware_config.value((models.get(code) or {}).get("reference_table"))
        return tab if tab in TABLES else None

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
        return [(round(h, 3), round(e, 3)) for h, e in out]

    def model_freq_steps(self) -> list | None:
        """The Model file's frequency_max_steps of this heat pump's Model as [(up_to_c or None, max_hz)] when known up
        to the warmest (the single source of the known steps), else None."""
        files = self._limits_files()
        fs = FL.file_steps(files[3]) if files else None
        return fs if fs and fs[-1][0] is None else None

    def freq_steps(self) -> list | None:
        """The compressor's frequency steps: the Model file's (known up to the warmest), else learned by the applied
        fit (hourly), else the frequency limits in use (the Model file with its blanks filled: frequency_limits.resolve)
        as steps."""
        known = self.model_freq_steps()
        learned = [tuple(x) for x in (self.capacity or {}).get("steps") or []]
        if known or learned:
            return known or learned
        lim = self.frequency_limits()
        if not lim:
            return None
        return FL.steps_from_grid(lim["rows"])         # the steps' unknown part filled (learned, Series)

    def _limits_files(self) -> tuple[list, list | None, list | None, list | None] | None:
        """(grid, the Model file's rows, the Series file's rows, the Model file's frequency_max_steps) for this heat
        pump's Model, or None."""
        try:
            fm = self.fitted_model()
        except Exception:  # noqa: BLE001 - the hardware files are optional for the limits
            return None
        code = self.table_key
        model = (fm.models or {}).get(code or "")
        series = (fm.series or {}).get((model or {}).get("series") or "")
        if not model or not series or not series.get("frequency_grid_outdoor_c"):
            return None
        return (list(series["frequency_grid_outdoor_c"]), model.get("frequency_limits"), series.get("frequency_limits"),
                model.get("frequency_max_steps"))

    def _history_rows(self) -> list[dict]:
        from .measured_history import FIELDS
        return [dict(zip(FIELDS, r)) for r in self.mhist.rows]

    async def async_learn_frequency_limits(self) -> None:
        """Learn the frequency limits per grid point from the unit's own 5-minute history (in the executor) and
        resolve the limits in use: the Model file, its Series, the learned values, interpolation."""
        files = self._limits_files()
        if not files:
            self.freq_limits = None
            return
        grid, mrows, srows, msteps = files
        rows = self._history_rows()
        learned = await self.hass.async_add_executor_job(FL.learn, rows, grid)
        res = FL.resolve(mrows, srows, learned, grid, msteps)
        # the Unit frequency factor (unitmap.frequency_factor): a drift diagnostic only, on the same rows
        unit = self.unit_model()
        self.unit_freq = await self.hass.async_add_executor_job(UM.frequency_factor, unit, rows)
        self._store.async_delay_save(self._stored, 5)
        self.freq_limits = {"rows": res, "learned": learned, "status": FL.status(res), "at": _time.time(),
                            "period": (dt_util.utc_from_timestamp(rows[0]["ts"]).date().isoformat(),
                                       dt_util.utc_from_timestamp(rows[-1]["ts"]).date().isoformat()) if rows else None}

    def frequency_limits(self) -> dict | None:
        """The limits in use per grid point, each value with its origin, and the status (which points are not from
        the hardware files). Before the first learning: the hardware files alone."""
        lim = getattr(self, "freq_limits", None)
        if lim is None:
            files = self._limits_files()
            if not files:
                return None
            grid, mrows, srows, msteps = files
            res = FL.resolve(mrows, srows, None, grid, msteps)
            lim = self.freq_limits = {"rows": res, "learned": None, "status": FL.status(res), "at": None,
                                      "period": None}
        return lim

    async def async_hardware_export(self) -> str:
        """The hardware-data export (issue #9): a draft Model-file snippet from the unit's own data, aggregated."""
        await self.async_learn_frequency_limits()
        lim = getattr(self, "freq_limits", None) or {}
        from .unit_factors import _integration_version
        grid = (self._limits_files() or ([-20, -15, -10, -7, -2, 2, 7, 12, 15, 20], None, None, None))[0]
        rows = self._history_rows()
        learned = lim.get("learned") or await self.hass.async_add_executor_job(FL.learn, rows, grid)
        hourly = await self.hass.async_add_executor_job(FL.hourly_max, rows)
        return FL.export_yaml(self.table_key, _integration_version(), lim.get("period"), learned,
                              getattr(self, "unit_factors_export", lambda: None)(), hourly)

    BALANCE_WIND_HIGH = 30.0      # km/h: the windy day (a daily mean wind this high is a stormy day here)
    BALANCE_SUN_HIGH = 80.0       # W/m²: the sunny day (daily mean irradiance of a clear winter day in NL)

    def heat_balance(self) -> dict | None:
        """Heat demand over a day against the most the heat pump can give, per outdoor temperature (the dashboard's
        What it learned). Demand: the house model's steady heat to hold the comfort target, no sun, the mean internal
        gains, at the reference wind (WIND_REF km/h); as a band from a calm sunny day (BALANCE_SUN_HIGH W/m² daily mean)
        to a windy grey day (BALANCE_WIND_HIGH km/h, no sun). Maximum: the learned capacity at the
        frequency limit of the expected heat-pump reading, without and with the alternative sensor (calm reference
        wind), else the capacity table or the min/max output settings; and what the radiators give at the maximum
        water temperature. Below `short_below` (°C) the demand is more than the heat pump without the alternative
        sensor gives over a day, below `short_below_alt` more than with it."""
        p = self.params()
        try:
            s = self.opt_settings()
        except (KeyError, TypeError, ValueError):
            return None
        tin = float(self.settings["target_temp"])
        cap, fs = self.capacity, self.freq_steps()
        by_unit = self._unit_caps(p)
        learned = bool((by_unit or (cap and cap.get("levels"))) and fs and self.sources.get(SRC_OUT_HP))
        alt = learned and bool(self.sources.get(SRC_ALT))       # the switch is a source only with use_alt on

        def demand(t: float, wind: float, sun: float = 0.0, room: float | None = None) -> float:
            room = tin if room is None else room
            return max(0.0, (p.heat_loss + p.heat_loss_wind * wind) * (room - t) - p.internal_gain - sun_kw(p, sun, sun))

        # the learned capacity holds for the flow temperatures of the hours it was learned from (flow_ref); at a
        # warmer flow the heat pump gives less: scaled by the capacity table's ratio between the flow needed for the
        # typical day's demand (radiator law, at most flow_max) and flow_ref. Not learnable from the hours at the
        # limit: there the flow follows the heat (radiators), so it rises with the output instead of limiting it.
        f_ref = (cap or {}).get("flow_ref") or FLOW_REF_DEFAULT

        def flow_scale(t: float, q: float | None = None, room: float | None = None) -> float:
            if not (learned and s.table) or by_unit:   # the unit's numbers take the outlet themselves
                return 1.0
            room = tin if room is None else room
            f = min(s.flow_max, flow_for(p, demand(t, WIND_REF) if q is None else q, room))
            a, b = reference_tables.capacity_kw(s.table, t, max(f, f_ref)), reference_tables.capacity_kw(s.table, t, f_ref)
            return min(1.0, a / b) if a and b else 1.0

        def most(t: float, on: bool, q_need: float | None = None, room: float | None = None) -> float | None:
            if not learned:
                return None if on else qmax_at(p, s, t)
            hz = plan_limit(fs, self.alt_expect(t) if on else t + local_air(p, 0.0, WIND_REF))
            if by_unit:
                room_ = tin if room is None else room
                f = min(s.flow_max, flow_for(p, demand(t, WIND_REF) if q_need is None else q_need, room_))
                q = None if hz is None else unit_of(p).heat(hz, t, f)
            else:
                q = capacity_kw(cap, hz, t)
            if q is not None:
                q *= flow_scale(t, q_need, room)
            if on:
                off = most(t, False, q_need, room)
                return None if q is None else max(q, off or 0.0)
            return q

        def crossing(on: bool, wind: float = WIND_REF, sun: float = 0.0) -> float | None:
            prev = None
            for k in range(250, -301, -1):             # from +25 °C down to −30 °C in 0.1 K
                t = k / 10.0
                q = most(t, on)
                if q is None:
                    return None
                short = demand(t, wind, sun) > q
                if short and prev is not None:
                    return round(t + 0.05, 1)
                prev = t
                if short:
                    return round(t, 1)
            return None
        rad = p.emitter_u * max(0.0, s.flow_max - tin) ** p.emitter_n if p.emitter_u > 0 else None

        def r(v):
            return None if v is None else round(v, 2)

        def max_room(t: float, on: bool, wind: float = WIND_REF, sun: float = 0.0) -> float | None:
            """Highest room temperature (24 h mean, 10…30 °C in 0.1 K) the heat pump holds at outdoor t: the demand at
            that room temperature within the most it can give at the flow it then needs, and that flow within flow_max."""
            best = None
            for k in range(100, 301):
                room = k / 10.0
                q = demand(t, wind, sun, room)
                if p.emitter_u > 0 and q > 0 and flow_for(p, q, room) > s.flow_max + 1e-6:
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
        return {"target": tin, "wind_kmh": [WIND_REF, wh], "sun_wm2": sh, "flow_ref": f_ref if learned else None, "radiators_kw": r(rad), "flow_max": s.flow_max,
                "capacity": "learned" if learned else ("table" if s.table else "settings"),
                "short_below": crossing(False), "short_below_alt": crossing(True) if alt else None,
                "short_below_range": [crossing(False, 0.0, sh), crossing(False, wh)],
                "short_below_alt_range": [crossing(True, 0.0, sh), crossing(True, wh)] if alt else None,
                "points": pts,
                # per °C: highest room temperature held over a day, typical / windy grey (worst) / calm sunny (best),
                # with the alternative sensor when it is in use
                "max_room": [[t, max_room(t, alt), max_room(t, alt, wh), max_room(t, alt, 0.0, sh)] for t in range(-20, 21)],
                # per °C: days per year with that daily mean outdoor temperature here, and the share of winters
                # with a day that cold or colder (None: not fetched yet)
                "climate": ([[t, climate.days_per_year(clim, t), climate.winter_chance(clim, t)] for t in range(-20, 21)]
                            if (clim := getattr(self, "_clim", None)) else None),
                "climate_years": len((clim or {}).get("winter_min") or []) or (clim or {}).get("years")}

    def _set_capacity(self, steps: list) -> None:
        """Learned maximum output per step, from the frequency limit at the expected heat-pump reading
        (real forecast + learned offset), without and (if the switch is a source) with the alternative sensor."""
        cap = self.capacity
        fs = self.freq_steps()
        p = self.params()
        by_unit = self._unit_caps(p)
        self._cap_in_use = bool((by_unit or (cap and cap.get("levels"))) and fs and self.sources.get(SRC_OUT_HP))
        if not self._cap_in_use:
            return
        has_alt = bool(self.sources.get(SRC_ALT))

        def capacity_kw(cap_, hz, t):              # the unit's heat at the limit (its outlet at the warmest allowed)
            if not by_unit:
                return _capacity_kw(cap_, hz, t)
            return None if hz is None else unit_of(p).heat(hz, t, float(self.settings["flow_max"]))
        for st in steps:                           # the reading expected per step: off the air at the unit, on the sensor
            hz_off = plan_limit(fs, st.t_out + local_air(p, st.irr, st.wind))
            q_off = capacity_kw(cap, hz_off, st.t_out)
            if q_off is None:
                continue
            hz_on = plan_limit(fs, self.alt_expect(st.t_out)) if has_alt else None
            q_on = capacity_kw(cap, hz_on, st.t_out) if has_alt else None
            st.qmax_off = q_off if has_alt else None
            st.qmax = max(q_off, q_on or 0.0)
            # the frequency limit behind qmax (the graphs' maximum frequency): the step at the reading the unit sees
            st.hz_lim = hz_on if q_on is not None and q_on > q_off else hz_off
            st.hz_lim_off = hz_off if has_alt else None

    def _unit_caps(self, p) -> bool:
        """Whether the maximum output comes from the heat pump's numbers (unitmap: the fitted model or the table, with
        the local electricity per Hz) rather than the hourly capacity levels (only with the defaults)."""
        return unit_of(p).source != UM_DEFAULTS

    def emitter_n_choice(self) -> tuple[float, bool, str]:
        """The emitter exponent until the Water loop model fits it to ± 0.1, and whether it may fit it: the emitter
        type is fitted, not asked (the setting *Emitter type* that pinned it was removed in step 7): the last certain
        fit, else the neutral start 1.2; n is fitted only on corrected water temperatures. (n_default, fit_n, note)"""
        from .fit import EMITTER_N_START
        h = getattr(self, "water_loop", None) or {}
        last = h.get("emitter_n_fitted") if h.get("emitter_n_ok") else None
        n0, src = (float(last), "the last certain fit") if last is not None else (EMITTER_N_START, "the start value")
        if not (self.settings.get("correct_water_temps") and self.watercal.days):
            return n0, False, f"; {src}: n not fitted, the water temperatures are not corrected"
        return n0, True, f"; else {src}"
