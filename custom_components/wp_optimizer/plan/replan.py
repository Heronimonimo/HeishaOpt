"""Planning: the replan (forecasts, prices, steps, the optimiser), when it is due, the settings handed to the
optimiser and the water target, and the plan step in force. A part of WpoCoordinator (coordinator.py, part.py)."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
import logging
import math
import time as _time

from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from ..heatpump import power_limit_schedule
from . import price_forecast
from . import tariff
from ..ha.price_source import price_attributes
from ..config import CFG
from ..const import SRC_FREQ, SRC_HEAT, SRC_PRICE, SRC_ROOM
from .comfort import ComfortKeeper, comfort_band
from .inputs import build_steps, fill_irr_slow, parse_prices
from . import tank_plan
from ..models.tank_model import run_mode_key
from ..models.house_model import mass_step, qmin_at, smooth_irr, unit_air
from .optimizer import saving_per_k_day
from .plan_rows import nominal
from .plan_types import Plan, Settings
from .step_physics import heat_at
from .style_saving import StyleSaving
from .plan_process import PlanProcess
from ..heatpump.water_target import DIRECT_MIN_C, TargetSettings, as_sent, planned_target
from ..ha.states import _float, _running
from ..models.rounding import rnd
from ..models.units import PLAN_STEP_S
from ..part import Part

# the parts of the coordinator log under its name, as before the split into modules
_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
_TIME = CFG["timing"]
ROOM_SETTLE_S = _TIME["room_settle_s"]      # first plan after start-up waits this long (room averages settle)
TICK_MIN = _TIME["tick_min"]                # tick every 5 min, 30 s before the mark (xx:04:30, xx:09:30, ...)
REPLAN_CATCHUP_S = _TIME["replan_catchup_s"]  # replan anyway when the last plan is older than the interval + this
MIN_PLAN_STEPS = CFG["plan"]["min_steps"]
PLAN_EARLY_S = CFG["plan"]["early_after_s"]
HOLD_FIRST_S = CFG["plan"]["hold_first_after_s"]   # a plan made this long into its first step keeps on/off in it
STARTED_RUNNING_S = CFG["live"]["started_running_s"]  # a compressor already running at start-up: not our start
REHEAT_DELTA_K = CFG["tank"]["reheat_delta_k"]   # K: the reheat delta when TOP22 is not sourced
QMIN_FALLBACK_T_OUT = CFG["plan"]["qmin_fallback_t_out"]  # outdoor °C for the minimum output without a plan step
ROOM_SOURCES = {"pellet_stove", "airco"}      # hybrid: these heat the room directly, not the water ...
ELEC_SOURCES = {"electric_element", "airco"}  # ... these run on electricity (each step's price ÷ COP)


class _NoPlan(Exception):
    """No new plan can be made now, and why (nothing: the message is there already)."""


class Planner(Part):
    def __init__(self, coord) -> None:
        super().__init__(coord)
        self.process = PlanProcess()             # the calculation outside Home Assistant's own process
        self.comfort = ComfortKeeper()           # how heavily the target counts, for the range wanted
        self.styles = StyleSaving()              # what each comfort style saves in this house
        self._style_input: tuple | None = None   # (p, s, steps, room, on, mass) of the plan just made
        self._style_task: asyncio.Task | None = None
        self._holiday: tuple | None = None       # (country, the public-holiday check): tariff_holiday
        self.plan: Plan | None = None
        # previous plan: covers the last seconds before a new plan starts
        self._prev_steps: list = []
        self.plan_at: datetime | None = None
        self.plan_restored = False                     # the plan is the stored one from before a restart
        self.saving_k_day: float | None = None
        self._replan_timer: Callable[[], None] | None = None
        self._last_plan = 0.0
        self._irr_slow: tuple | None = None          # (ts, 3 h smoothed irradiance at ts)
        self._price_note = ""

    def close(self) -> None:
        """No replan to come, and the calculation's own process ended."""
        if self._replan_timer:
            self._replan_timer()
        if self._style_task:
            self._style_task.cancel()
        self.process.stop()

    async def async_replan(self) -> None:
        if self.settings["mode"] == "off":
            self.coord.plan_message = "mode is off"
            self.coord._notify()
            return
        if self.coord._lock.locked():                         # one plan running: at most one more waits
            if getattr(self, "_replan_waiting", False):
                return
            self._replan_waiting = True
            self.coord.activity.queue("plan")
            self.coord._notify()
        async with self.coord._lock:
            self._replan_waiting = False
            self._last_plan = _time.time()
            self.coord.activity.start("plan")
            self.coord._notify()
            try:
                await self._replan()
                self._plan_secs = _time.time() - self._last_plan
            except Exception as err:  # noqa: BLE001 - report every failure on the sensor
                _LOGGER.exception("Replan failed")
                self.coord.plan_message = f"error: {err}"
            finally:
                self.coord.activity.end("plan", getattr(self.coord, "plan_message", None))
            self.coord.live.update_target()
        self._start_style_savings()

    def _start_style_savings(self) -> None:
        """Once a day, after a plan is in use: the plans of the other comfort styles, for the saving the panel shows."""
        now, given, self._style_input = dt_util.now(), self._style_input, None
        busy = self._style_task is not None and not self._style_task.done()
        if given is not None and not busy and self.styles.due(now):
            self._style_task = self.hass.async_create_background_task(
                self._style_savings(now, given), "HeishaOpt saving per comfort style")

    async def _one_style(self, *args) -> Plan:
        """One of those plans. The lock is per plan: a new plan or a fit that waits goes first, never after all."""
        async with self.coord._lock:
            return await self.hass.async_add_executor_job(self.process.run, *args)

    async def _style_savings(self, now: datetime, given: tuple) -> None:
        try:
            self.comfort.firmest(await self.styles.work_out(self._one_style, now, *given))
        except Exception as err:  # noqa: BLE001 - only something to show
            _LOGGER.debug("No saving per comfort style: %s", err)
            return
        self.coord.save_soon()

    async def _replan(self) -> None:
        try:
            await self._make_plan()
        except _NoPlan as why:
            if why.args:
                self.coord.plan_message = why.args[0]

    async def _make_plan(self) -> None:
        """A new plan from the readings, the prices and the weather now, in the order they build on each other; _NoPlan
        when something it needs is missing (the old plan stays)."""
        src, hass, coord = self.coord.sources, self.hass, self.coord
        self._wait_for_room()
        room = _float(hass, src.get(SRC_ROOM))
        if room is None:
            raise _NoPlan(f"room temperature unavailable ({src.get(SRC_ROOM)})")
        on0 = _running(_float(hass, src.get(SRC_FREQ)), coord.live._kw(SRC_HEAT))
        weather = await coord.forecast._weather()
        if weather is None:                            # the forecast has said why
            raise _NoPlan
        forecast, current = weather
        await coord.forecast._ensure_climate()
        steps = await self._steps(forecast, current)
        self._need_unit()
        coord.local_fit._set_frequency_limits(steps)
        # the heat pump's ΔT per heat at the pump flow it will run at
        coord._loop_dt = coord.pump.loop_dt_table() or []
        p, s = coord.local_fit.params(), self.opt_settings()
        await self._resolve_schedules()                # *Power limit schedules*: their blocks over the horizon
        self._set_power_limits(steps)
        self._fill_sun(steps)
        mass = self.update_mass(room)
        p.internal_heat_gain += self._unknown_heat(p, steps[0], room, mass)     # from here on in p, for the plan too
        start = self._start_room(p, steps[0], room, mass)
        own_room = coord.other_heat.own_room           # now: the plan takes minutes, a stove can go off meanwhile
        coord.other_heat.apply(steps)                  # Other heat sources: their heat now, fading out
        # the previous plan's path: for the building mass, and for which values the plan keeps
        path = {row["ts"]: nominal(p, row) for row in (self.plan.steps if self.plan else [])}
        for st in steps:
            for name, value in path.get(st.ts, {}).items():
                setattr(st, name, value)
        boiler_on = (self.boiler_now() or {}).get("on", False)
        # the first step has begun (a catch-up or first plan, not the one made just before its quarter hour): keep the
        # heat pump as it is in it
        hold = _time.time() - steps[0].ts > HOLD_FIRST_S
        # the first plan takes minutes: say so (the old message stood still)
        if self.plan is None or self.plan_restored:
            coord.plan_message = coord._restored_note() + "start-up: computing the first plan (2-5 min)"
            coord._notify()
        tank = self.tank_input(steps, p)
        plan = await hass.async_add_executor_job(self.process.run, p, s, steps, start, on0, mass, boiler_on,
                                                 coord.live.drop, coord.live.water_x, hold, tank,
                                                 *self._run_steps(steps, on0), self._heat_now(steps[0], on0))
        if tank is not None and plan.ok and plan.steps:
            self._compare_tank(plan, tank, steps)
        self._add_targets(plan)
        self._take(plan)
        if plan.ok:
            self.comfort.correct(plan.steps, _time.time())
            heating = any((row.get("q") or 0) > 0 for row in plan.steps)
            if self.settings["mode"] == "on" and heating and not own_room and steps[0].target is not None:
                self.comfort.count(room, steps[0].target, dt_util.now())
        self._style_input = (p, s, steps, start, on0, mass) if plan.ok else None
        coord.plan_message = self._made_note(plan, steps, start, own_room, bool(forecast))
        first, price = steps[0], sum(st.price for st in steps) / len(steps)
        self.saving_k_day = saving_per_k_day(p, s, first.t_out, first.target, price, first.rh, unit_air(first))

    def _heat_now(self, first, on0: bool) -> float | None:
        """kW the plan gives the house until its first step (None: off, or hot water)."""
        now = self.step_at(first.ts - 1) if on0 and not self.coord.live.dhw_now else None
        return (now or {}).get("q") or None

    def _wait_for_room(self) -> None:
        """After a restart the room average can read low for a while: the first plan waits."""
        wait = ROOM_SETTLE_S - (_time.time() - self.coord._started)
        if wait <= 0 or not (self.plan is None or self.plan_restored):
            return
        if not self._replan_timer:
            self._replan_timer = async_call_later(self.hass, wait + 2, self._delayed_replan)
        raise _NoPlan(self.coord._restored_note() +
                      f"start-up: the room temperature settles ({max(1, round(wait / 60))} min), then the "
                      f"models are fitted and the first {'new ' if self.plan_restored else ''}plan follows")

    async def _steps(self, forecast, current) -> list:
        """The plan's steps: the weather and the prices known, or forecast, over the horizon."""
        tz, now = dt_util.get_default_time_zone(), dt_util.now()
        prices, known_end = await self._prices(tz, now)
        steps = build_steps(now, self.settings, prices, forecast, current, tz, known_end,
                            lead_s=getattr(self, "_slot_lead", None))
        self._slot_lead = None
        if len(steps) < MIN_PLAN_STEPS:
            raise _NoPlan(f"only {len(steps)} steps with a known price")
        return steps

    async def _prices(self, tz, now) -> tuple:
        """(the prices, where the known ones end when a forecast follows them, else None)."""
        st, src = self.settings, self.coord.sources
        self._price_note = ""
        if not tariff.is_dynamic(st):
            # fixed or two-rate: the prices come from the tariff, a price sensor is not needed (and ignored)
            self._price_note = ", fixed tariff" if tariff.kind(st) == "fixed" else ", tariff with two rates"
            return tariff.prices(st, tz, now.timestamp() - 3600, now.timestamp() + float(st["horizon_h"]) * 3600 + 3600,
                                 await self.tariff_holiday()), None
        if tariff.from_market(st):
            prices, known_end = await self.coord.forecast.market_prices()
            if not prices:
                raise _NoPlan("no prices from EpexPredictor yet")
            return prices, known_end
        sensor = self.hass.states.get(src[SRC_PRICE]) if src.get(SRC_PRICE) else None
        prices = parse_prices(price_attributes(self.hass, sensor), tz, now)
        if not prices:
            raise _NoPlan(f"no price list found in the attributes of {src[SRC_PRICE]}" if src.get(SRC_PRICE)
                          else "no price sensor (dynamic tariff): set one, or a fixed or two-rate tariff")
        if not st.get("price_forecast"):
            return prices, None
        spot, why = await self.coord.forecast._price_forecast()
        if not spot:
            self._price_note = f", {why}"
            return prices, None
        all_in = None                                  # the forecast is spot without taxes: to the known prices' basis
        if st.get("price_incl"):
            all_in = lambda v: (v + st["markup"] + st["energy_tax"]) * (1 + st["vat"] / 100.0)
        return price_forecast.extend(prices, spot, all_in)

    def _need_unit(self) -> None:
        fit, unit_live = self.coord.local_fit, self.coord.unit_live
        fit.resolve_model()
        if unit_live.unit_model() is not None:
            return
        if not getattr(fit, "model_code", None):
            raise _NoPlan("not supported: " + (fit.model_reason or "no Model"))
        self.hass.async_create_task(unit_live.async_load_unit())
        raise _NoPlan(f"the fitted model of {fit.model_code} is not loaded yet ({unit_live.unit_note})")

    def _fill_sun(self, steps: list) -> None:
        """The smoothed sun of every step: carried from replan to replan (after a restart it starts at the current
        value, and is fully settled after a few hours)."""
        first, sun = steps[0], None
        if self._irr_slow is not None:
            before, value = self._irr_slow
            sun = smooth_irr(value, first.irr, max(0.0, first.ts - before) / 3600)
        fill_irr_slow(steps, sun)
        self._irr_slow = (first.ts, first.irr if sun is None else sun)

    def _unknown_heat(self, p, first, room: float, mass: float | None) -> float:
        """kW the room shows but the model does not know (the observer)."""
        settings, observer = self.settings, self.coord.observer
        if settings["bias_gain"] > 0:
            observer.update(p, _time.time(), room, first.wind, first.irr, settings["bias_gain"], settings["bias_max"],
                            settings["bias_window_min"] / 60, irr_slow=first.irr_slow, t_mass=mass,
                            delta=self.coord.live.drop)
        else:
            observer.reset()
        return observer.bias_kw

    def _start_room(self, p, first, room: float, mass: float | None) -> float:
        """The room temperature the plan starts from: the filtered reading."""
        start = self.coord.room_filter.update(p, _time.time(), room, first.wind, first.irr,
                                              float(self.settings["room_filter"]), irr_slow=first.irr_slow,
                                              t_mass=mass, delta=self.coord.live.drop)
        if self.coord.other_heat.own_room and first.target is not None:
            # a stove heating only its own room: the plan heats the house as without it, from the room reading only when
            # that is lower
            start = min(start, first.target)
        return start

    def _compare_tank(self, plan, tank, steps: list) -> None:
        """The plan comparison with hot water: the heat pump's own reheat (ADR-0012 stage 3)."""
        delta = self.coord.hot_water.delta
        plan.baseline_tank_cost = tank_plan.reheat_cost(tank, steps, abs(delta) if delta else REHEAT_DELTA_K,
                                                        plan.steps[-1].get("tank_temp"))
        plan.baseline_cost += plan.baseline_tank_cost

    def _add_targets(self, plan) -> None:
        """What each planned step sends and shows: the comfort band, the water target, the frequency at minimum load,
        the expected pump flow and return temperature."""
        ts, lowest, off = self.target_settings(), self._min_freq(), self.coord.water_off()
        for st in plan.steps:
            st["band_low"], st["band_high"] = comfort_band(self.settings, st.get("target"))
            st["water_target"] = planned_target(as_sent(st, off), ts)     # as sent (water_target.as_sent)
            if st.get("mode") == "low" and lowest is not None:
                st["hz"] = round(lowest)               # minimum load is the minimum frequency by definition
            st["pump_lpm"], st["ret"] = self.coord.pump.plan_pump(st)

    def _take(self, plan) -> None:
        self._prev_steps = self.plan.steps if self.plan else []
        self.plan, self.plan_at = plan, dt_util.utcnow()
        self.plan_restored = False
        if plan.ok:
            self.coord.save_plan()

    def _made_note(self, plan, steps: list, start: float, own_room, forecast: bool) -> str:
        if not plan.ok:
            return plan.message
        dt_h = steps[0].dt_h
        note = f"ok, {len(steps) * dt_h:g} h"
        if not forecast:
            note += ", no weather forecast (current values held)"
        note += self._price_note
        if any(st.price_est for st in steps):
            note += f", {sum(st.price_est for st in steps) * dt_h:g} h on forecast prices"
        if own_room:
            note += f", {' and '.join(own_room)} heats only its own room: planned from {start:.1f} °C"
        return note

    def tank_input(self, steps: list, p):
        """The hot-water tank for the optimiser (plan/tank_plan.py; ADR-0012), None when the plan leaves it out: no tank
        (tank_present), no usable Tank model, no tank temperature now. Only with *Plan hot water* on: the tank makes a
        plan several times slower (#109). In mode on only while it steers the runs (heatpump/tank_control.py) and not
        blocked by runs that did not start today: without it a plan with runs would keep the house unheated through runs
        that do not happen. In shadow the runs are shown."""
        lf, hw = self.coord.local_fit, self.coord.hot_water
        if not lf.tank_present():
            return None
        if not self.settings.get("plan_hot_water"):
            return None
        if self.settings["mode"] == "on":
            if not hw.steering_on() or hw.steer.blocked:
                return None
        st = self.settings
        return tank_plan.tank_input(lf.tank, steps, p, floor=tank_plan.plan_floor(
                                        st["tank_floor"], hw.delta),
                                    target=float(st["tank_target_normal"]),
                                    min_run_min=float(st["tank_min_run"]), t0=hw.temp,
                                    running=bool(self.coord.live.dhw_now),
                                    mode=run_mode_key(hw.run_mode),
                                    top=float(st.get("tank_target_max") or st["tank_target_normal"]),
                                    hours=(st.get("dhw_from"), st.get("dhw_until")))

    def boiler_now(self) -> dict | None:
        """The second heat source's request in the current plan step (hybrid; the name is from when it was only a
        boiler): {"on", "heat_kw", "water_temperature" (a water-circuit source), "source", "kind", "room"}; None
        without hybrid or a plan."""
        if not self.settings.get("hybrid"):
            return None
        st = self.step_at(_time.time())
        if st is None or "q_boiler" not in st:
            return None
        b = st.get("q_boiler") or 0.0
        kind = self.settings.get("hybrid_source") or "gas_boiler"
        return {"on": b > 0, "heat_kw": b, "water_temperature": st.get("boiler_flow") if b > 0 else None,
                "source": st.get("source"), "kind": kind, "room": kind in ROOM_SOURCES}

    def update_mass(self, room: float | None) -> float | None:
        """The building-mass temperature now: the room reading smoothed with the mass time constant
        (house_model.mass_step), carried from tick to tick and set from the statistics by the fit. Held
        while a source heats only its own room (history/other_heat_live.py): the stove's warm room is not the
        building's."""
        now = _time.time()
        oh = getattr(self.coord, "other_heat", None)
        if oh is not None and oh.own_room and self.coord.t_mass is not None:
            self.coord.t_mass = (now, self.coord.t_mass[1])
            return self.coord.t_mass[1]
        if room is None:
            return self.coord.t_mass[1] if self.coord.t_mass else None
        if self.coord.t_mass is None:                        # until the fit seeds it from the statistics
            self.coord.t_mass, self.coord.mass_seeded = (now, room), False
        else:
            ts, v = self.coord.t_mass
            self.coord.t_mass = (now, mass_step(v, room, max(0.0, now - ts) / 3600))
        return self.coord.t_mass[1]

    def _replan_due(self, local: datetime) -> bool:
        """Replan on the clock: 30 s before every multiple of the replan interval past midnight (with
        15 min: xx:14:30 for the step from xx:15, so its decision applies on the quarter hour), or to catch up when the
        last plan is older than the interval (e.g. a tick was skipped)."""
        every = max(TICK_MIN, int(self.settings["replan_min"]))
        # a plan that takes longer than PLAN_EARLY_S starts a tick earlier (xx:09:30 for the step from xx:15), so it
        # is ready on the quarter hour; until then the previous plan's step stays in force (step_at)
        early = getattr(self, "_plan_secs", 0.0) > PLAN_EARLY_S
        ahead = 1 + (TICK_MIN if early else 0)
        on_slot = (local.hour * 60 + local.minute + ahead) % every < TICK_MIN   # e.g. xx:14:30 for the plan from xx:15
        self._slot_lead = (ahead * 60 + 30) if (on_slot and early) else None
        return on_slot or _time.time() - self._last_plan >= every * 60 + REPLAN_CATCHUP_S

    @property
    def holiday(self):
        """The public-holiday check made last (tariff_holiday); None before one was needed."""
        return self._holiday[1] if self._holiday else None

    async def tariff_holiday(self):
        """The public-holiday check of a two-rate tariff whose holidays are off-peak (None otherwise), for the
        country Home Assistant is set to; made once in the executor (the `holidays` package imports its data)."""
        if not self.settings.get("tariff_offpeak_holidays") or tariff.kind(self.settings) != "two_rate":
            return None
        country = getattr(self.hass.config, "country", None)
        if self._holiday is None or self._holiday[0] != country:
            self._holiday = (country, await self.hass.async_add_executor_job(tariff.holiday_checker, country))
        return self._holiday[1]

    @callback
    def _on_quarter(self, _now=None) -> None:
        """On the quarter hour the step of the plan made 30 s earlier takes over: apply it now."""
        self.coord.live.update_target()

    async def _delayed_replan(self, _now=None) -> None:
        self._replan_timer = None
        await self.async_replan()

    def opt_settings(self) -> Settings:
        s, step = self.settings, int(self.settings["step_min"])
        return Settings(below_min_penalty=s["below_min_penalty"], comfort_weight=self.comfort.weight(s),
                        flow_max=s["flow_max"],
                        min_on_steps=max(1, math.ceil(s["min_on"] / step)),
                        min_off_steps=max(1, math.ceil(s["min_off"] / step)),
                        ramp=self.coord.local_fit.build_ramp(step),
                        minload_margin=s["minload_margin"],
                        off_kw=self.coord.pump.off_step_kw(self.coord.frequency_report.steering_live()
                                                           and self.coord.pump.pump_stops()),
                        hybrid=bool(s["hybrid"]),
                        # an electric element supplements the heat pump: always alongside it (a room source too)
                        hybrid_parallel=bool(s["hybrid_parallel"]) or s.get("hybrid_source") == "electric_element",
                        source_available=bool(s.get("hybrid_available", True)),
                        boiler_modulating=bool(s["hybrid_modulating"]),
                        gas_eur_kwh=tariff.gas_heat_price(s),
                        gas_kwh_m3=float(s["hybrid_gas_kwh_m3"]), boiler_eff=float(s["hybrid_boiler_eff"]) / 100.0,
                        boiler_min_kw=float(s["hybrid_boiler_min_kw"]), boiler_max_kw=float(s["hybrid_boiler_max_kw"]),
                        boiler_flow_max=float(s["hybrid_boiler_flow_max"]),
                        source_room=s.get("hybrid_source") in ROOM_SOURCES,
                        source_elec=s.get("hybrid_source") in ELEC_SOURCES,
                        src_cop7=float(s.get("hybrid_cop_7") or 1.0), src_copm7=float(s.get("hybrid_cop_m7") or 1.0),
                        src_min_on_steps=math.ceil(s["hybrid_min_on"] / step) if s.get("hybrid_min_on") else None,
                        src_min_off_steps=math.ceil(s["hybrid_min_off"] / step) if s.get("hybrid_min_off") else None,
                        pump_flows=self.coord.pump.pump_flows())

    def target_settings(self) -> TargetSettings:
        s = self.settings
        # the heat pump takes 20 °C or more and adds its buffer delta: with one, the lowest target it can follow is
        # higher
        t_low = DIRECT_MIN_C + self.coord.heishamon.buffer_offset()
        return TargetSettings(start_boost=s["start_boost"], soft_below=s["soft_below"], step_down=s["step_down"],
                              minload_margin=s["minload_margin"], t_low=t_low,
                              t_high=s["flow_max"],
                              # frequency control (the select Control by was removed in 0.28); the water-temperature
                              # rules remain only for an install without a compressor-frequency source
                              control="frequency" if self.coord.sources.get(SRC_FREQ) else "water_temperature")

    def _min_freq(self) -> float | None:
        """The Model's Minimum stable frequency (Frequency limits: the table shipped with HeishaOpt)."""
        unit = self.coord.unit_live.unit_model()
        return unit.min_hz(None) if unit is not None else None

    def plan_age_min(self) -> float | None:
        return None if not self.plan_at else (dt_util.utcnow() - self.plan_at).total_seconds() / 60

    def plan_stale(self) -> bool:
        age = self.plan_age_min()
        return age is None or age > self.settings["plan_stale_min"]

    def current_step(self) -> dict | None:
        if not self.plan or not self.plan.steps or self.plan_stale():
            return None
        now = _time.time()
        return self._guard_power(self._guard_on_off(self.step_at(now), now))

    def _guard_power(self, st: dict | None) -> dict | None:
        """*Power limit now*: off when the limit is below the minimum load's electricity (power_limit.PowerLimiter);
        above it the limit is a frequency limit (live._decide), the step itself stays. Not while the tank heats."""
        limit = self.power_limit_w()
        if st is None or limit <= 0 or self.coord.live.dhw_now:
            self.coord.plimit.off = False if limit <= 0 else self.coord.plimit.off
            return st
        return self.coord.plimit.apply(st, limit, self.pel_model(st)(self._qmin_now(st)))

    def power_limit_w(self) -> float:
        """The limit in force now: the lowest of *Power limit now*, *Power limit for the plan* and every *Power limit
        schedule* that is on now (W; 0: none)."""
        lims = [float(self.settings.get(k) or 0.0) for k in ("power_limit", "power_limit_plan")]
        lims += [kw * 1000.0 for _, kw in self.schedules_on_now()]
        lims = [v for v in lims if v > 0]
        return min(lims) if lims else 0.0

    def schedule_links(self) -> list[dict]:
        """The linked *Power limit schedules* from the options: [{"entity_id", "kw"}]
        (power_limit_schedule.parse_links)."""
        return power_limit_schedule.parse_links((getattr(self.entry, "options", None)
                                                 or {}).get(power_limit_schedule.OPT_KEY))

    def schedules_on_now(self) -> list[tuple[str, float]]:
        """(entity id, kW) of the linked schedules that are on now (their state; a missing or unavailable one is
        ignored)."""
        out = []
        for lk in self.schedule_links():
            st = self.hass.states.get(lk["entity_id"])
            if st is not None and str(st.state).lower() == "on":
                out.append((lk["entity_id"], lk["kw"]))
        return out

    async def _resolve_schedules(self) -> None:
        """Each linked schedule with its weekly blocks (the service schedule.get_schedule; power_limit_schedule.py) or,
        when those cannot be read, its state until next_event. Kept on self.power_schedules for the plan and the
        sensors."""
        links = self.schedule_links()
        conf: dict = {}
        if links:
            ids = [lk["entity_id"] for lk in links if self.hass.states.get(lk["entity_id"]) is not None]
            if ids:
                try:
                    r = await self.hass.services.async_call("schedule", "get_schedule", {"entity_id": ids},
                                                            blocking=True, return_response=True)
                    conf = r if isinstance(r, dict) else {}
                except Exception as err:  # noqa: BLE001 - an older HA or a failing helper: the fallback holds
                    _LOGGER.debug("schedule.get_schedule failed: %s", err)
        now = _time.time()
        self.power_schedules = [power_limit_schedule.resolve_link(lk, self.hass.states.get(lk["entity_id"]),
                                                        conf.get(lk["entity_id"]), now) for lk in links]

    def power_schedule_info(self) -> list[dict]:
        """The linked schedules for the sensor attributes: limit, on now, where the blocks come from, a note."""
        res = {lk["entity_id"]: lk for lk in getattr(self, "power_schedules", None) or []}
        out = []
        for lk in self.schedule_links():
            st = self.hass.states.get(lk["entity_id"])
            s = None if st is None else str(st.state).lower()
            r = res.get(lk["entity_id"]) or {}
            note = ("not found: ignored" if st is None else f"{s}: ignored" if s not in ("on", "off")
                    else r.get("note"))
            out.append({"entity_id": lk["entity_id"], "kw": lk["kw"],
                        "on": None if s not in ("on", "off") else s == "on",
                        "blocks_from": r.get("blocks_from"), "note": note})
        return out

    def _set_power_limits(self, steps: list) -> None:
        """*Power limit for the plan* (W, 0: none) and the *Power limit schedules* (power_limit_schedule.step_limits):
        each step's limit is the lowest of the plan's limit and every schedule on in that step. The plan caps the
        step's maximum output there (plan/step_limits.py)."""
        plan_kw = float(self.settings.get("power_limit_plan") or 0.0) / 1000.0
        if not steps:
            return
        dt_s = steps[0].dt_h * 3600.0
        per = power_limit_schedule.step_limits([st.ts for st in steps], dt_s, plan_kw,
                                     getattr(self, "power_schedules", None) or [], dt_util.get_default_time_zone())
        for st, (limit, by) in zip(steps, per):
            st.p_limit, st.limit_by = limit, tuple(by)

    def pel_model(self, st: dict | None):
        """The plan's own model of the electricity for heat q in this step (step_physics.heat_at: heat ÷ COP at the
        water temperature that heat needs, the outdoor air, the low-output gain): a function q → kW, None where the
        radiators cannot take that heat. For the power limit. The model's settings are cached for a minute."""
        now = _time.time()
        cache = getattr(self, "_pel_cache", None)
        if cache is None or now - cache[0] > 60:
            cache = self._pel_cache = (now, self.coord.local_fit.params(), self.opt_settings())
        _, p, s = cache
        st = st or {}
        room, t_out = st.get("t_room"), unit_air(st)             # the fitted model at the air at the unit
        if room is None or t_out is None:
            return lambda q: None
        rh = st.get("rh")

        def pel(q: float):
            r = heat_at(p, s, q, room, t_out, rh)
            return None if r is None else r[2]
        return pel

    def _run_steps(self, steps: list, on0: bool) -> tuple[int | None, bool | None]:
        """For the plan's min on / min off time: the whole plan steps the house's heating has been on or off before the
        first plan step, and which of the two (#83, #142): the same runs _guard_on_off holds. None: long enough or not
        known (a start or stop seen right after the integration started); None: as the compressor."""
        live = self.coord.live
        on, since = live.heating.counts_from(steps[0].ts if steps else 0.0)
        if on0 != live._was_running and live.heating.interrupted is None:     # started or stopped a moment ago
            return None, None
        seen = live.heating.start if on else since
        if seen is None or not steps or seen - self.coord._started < STARTED_RUNNING_S:
            return None, on
        dt = (steps[1].ts - steps[0].ts) if len(steps) > 1 else PLAN_STEP_S
        return max(0, math.ceil((steps[0].ts - since) / dt - 0.05)), on

    def _guard_on_off(self, st: dict | None, now: float) -> dict | None:
        """Min on and min off time as hard limits on the heat pump itself, whatever the plan says: heating that started
        less than *Min on time* ago goes on at minimum load, heating that stopped less than *Min off time* ago stays
        off. The plan respects them too, but from the heat pump's state when it started computing, minutes before it
        arrives (4 Dec 08:26 and 08:30: a plan started with the compressor off stopped it 46-55 s after a start the
        previous plan had ordered). Starts and stops seen right after the integration started do not count (not ours, or
        not known: 4 Dec 11:00 a reconnecting HeishaMon looked like a stop), nor does hot water (heating_run.py)."""
        if st is None:
            return None
        live, heating = self.coord.live, self.coord.live.heating
        on, running = (st.get("q_set") or 0) > 0, live._was_running
        start, stop = heating.start, heating.stop
        if running and not on and start is not None and not live.dhw_now and not st.get("tank") \
                and start - self.coord._started >= STARTED_RUNNING_S and now - start < self.settings["min_on"] * 60:
            left = (start + self.settings["min_on"] * 60 - now) / 60
            return {**st, "q_set": rnd(self._qmin_now(st), "power_kw"), "mode": "low", "flow": None,
                    "guard": f"min on time: {left:.0f} min more at minimum load"}
        if not running and on and start is None and stop is not None \
                and stop - self.coord._started >= STARTED_RUNNING_S and now - stop < self.settings["min_off"] * 60:
            left = (stop + self.settings["min_off"] * 60 - now) / 60
            return {**st, "q_set": 0.0, "mode": "off", "flow": None,
                    "guard": f"min off time: {left:.0f} min more off"}
        return st

    def step_at(self, now: float) -> dict | None:
        """The plan step at this time. A plan made just before a quarter hour starts at it; until
        then the step of the previous plan stays in force (else the first step)."""
        if not self.plan or not self.plan.steps:
            return None
        steps = self.plan.steps
        dt = (steps[1]["ts"] - steps[0]["ts"]) if len(steps) > 1 else PLAN_STEP_S
        if now < steps[0]["ts"]:
            for st in self._prev_steps:
                if st["ts"] <= now < st["ts"] + dt:
                    return st
            return steps[0]
        for st in steps:
            if st["ts"] <= now < st["ts"] + dt:
                return st
        return None

    def _step_ts(self, st: dict) -> float:
        v = st.get("ts", st.get("start"))
        if isinstance(v, (int, float)):
            return float(v)
        return dt_util.parse_datetime(str(v)).timestamp()

    def _step_end(self, st: dict) -> float:
        steps = self.plan.steps if self.plan else []
        dt = (self._step_ts(steps[1]) - self._step_ts(steps[0])) if len(steps) > 1 else PLAN_STEP_S
        return self._step_ts(st) + dt

    def _qmin_now(self, step: dict | None) -> float:
        p = self.coord.local_fit.params()
        if p.unit is None:                             # a restored plan before the fitted model is loaded
            from ..models.house_model import QMIN_FLOOR_KW
            return QMIN_FLOOR_KW
        air = unit_air(step or {})
        return qmin_at(p, QMIN_FALLBACK_T_OUT if air is None else air, None, (step or {}).get("rh"),
                       (step or {}).get("t_reading"))
