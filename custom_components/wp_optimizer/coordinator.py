"""Holds settings, runs the weekly fit and the periodic replan, notifies entities.

WpoCoordinator is put together from mixins, one module each: forecast.py (weather, humidity and price forecasts),
planning.py (the replan and the plan step in force), fitting.py (the fit and applying it), live.py (measuring,
the water target and steering) and testmode.py. This module keeps the state (__init__), the sources and their
health, listeners, settings, start / stop, storage and the clock ticks."""
from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime, time as dtime
import logging
import time as _time
from typing import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import (async_call_later, async_track_state_change_event,
                                         async_track_time_change)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .activity import Activity
from .capacity import AltDecider, AltState
from .checkctl import CheckClock
from .config import CFG
from .const import (INTERNAL_SETTINGS, LEARNED_KEYS, NUMBERS, SELECTS, SRC_ALT, SRC_DEFROST, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_INLET, SRC_IRR, SRC_OUT_HP,
                    SRC_ERROR, SRC_OUTDOOR, SRC_OUTLET, SRC_PIPE, SRC_PUMP, SRC_ROOM, SRC_VALVE, SRC_WIND, SWITCHES, TIMES,
                    NO_REPLAN)
from .control import Controller
from .defrost import DeltaTOffset
from .defrost_guard import DefrostGuardMixin
from .rules_delivery import RulesCheckMixin
from .discovery import resolve
from .errors import ErrorsMixin, ErrorWatch
from .model_report import ModelReportMixin
from .frequency_report import FrequencyReportMixin
from .settings_migrate import coerce, entry_settings
from .fit import FitResult
from .fitting import FittingMixin
from .forecast import ForecastMixin
from .freqctl import FreqEstimator, HzAvg, Model as FreqModel, MoveLog, Pulse
from .heaterctl import HeaterDecider
from .heatsources import HeatSourcesMixin
from .altoffset import AltOffset
from .measured_history import FlowZero, HeatCounters, WaterCal, correct_history_rows
from .hplink import HpLinkMixin
from .weather_history import WeatherHistory
from .live import LiveMixin
from .powerlimit import PowerLimiter
from .pumping import PumpMixin
from .unit import UnitMixin
from .observer import BIAS_KEEP_H, HISTORY_KEEP as BIAS_HISTORY_KEEP, BiasObserver, RoomFilter
from .optimizer import Plan
from .planning import TICK_MIN, PlanningMixin
from .power import EnergyRate
from .testmode import TestModeMixin
from . import tariff
from .const import entry_setting_defaults
from .util import _float, _is_unknown


# sources that only refine something with a fallback: their unavailability is not a health problem. The heater
# capacity (HeishaMon TOP147) is in HeishaMon's installer group, off by default: then the model code gives it
INFO_SOURCES = {"error", "heater_capacity", "hex_outlet", "discharge_temp", "inside_pipe", "eva_outlet", "ipm_temp", "fan_speed"}
_LOGGER = logging.getLogger(__name__)
# tunable values: settings.yaml (sections fit, live, timing); the parts' own in their modules
_TIME = CFG["timing"]
FIT_FALLBACK_H = CFG["fit"]["fallback_h"]   # learn anyway when no new prices arrived for this long
FREQ_AVG_S = CFG["live"]["freq_avg_s"]      # mean frequency for diagnostics
TICK_SECOND = _TIME["tick_second"]          # the tick (planning.TICK_MIN) runs at this second
FIRST_RUN_S = _TIME["first_run_s"]          # the first fit and plan after start-up
PLAN_SAVE_S = _TIME["plan_save_s"]          # a new plan is stored within this many seconds (restored after a restart)
REPLAN_DELAY_S = _TIME["replan_delay_s"]    # a changed setting replans after this
STORE_SAVE_S = _TIME["store_save_s"]        # store write delay at each tick
HISTORY_SAVE_S = _TIME["history_save_s"]    # the store (heat counters) is written at most this often
MASS_INIT_H = CFG["house"]["mass_init_h"]    # a stored building-mass temperature older than this is not restored


# learned model values renamed to the glossary's terms (11 Dec 2026): the stored old key → the new one
LEARNED_RENAMED = {"p_sun_gain": "p_sun_heat_gain", "p_sun_gain_slow": "p_sun_heat_gain_slow",
                   "p_internal_gain": "p_internal_heat_gain", **{f"p_gain_{k}": f"p_internal_heat_gain_{k}"
                                                                 for k in ("c1", "c2", "s1", "s2")}}


class WpoCoordinator(ForecastMixin, PlanningMixin, FittingMixin, LiveMixin, TestModeMixin, PumpMixin, UnitMixin,
                     HpLinkMixin, HeatSourcesMixin, DefrostGuardMixin, ErrorsMixin, ModelReportMixin, FrequencyReportMixin,
                     RulesCheckMixin):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass, self.entry = hass, entry
        self.settings: dict = {n.key: n.default for n in NUMBERS}
        self.settings.update({k: dtime.fromisoformat(v[1]) for k, v in TIMES.items()})
        self.settings.update({k: v[2] for k, v in SELECTS.items()})
        self.settings.update({k: v[1] for k, v in SWITCHES.items()})
        self.settings.update(INTERNAL_SETTINGS)                 # fixed since step 7 (no entity)
        self.settings.update(entry_settings(getattr(entry, "options", None)))   # setup and Configure (step 8)
        self.errors = ErrorWatch()                     # heat-pump errors (HeishaMon TOP44; errors.py)
        self.learned_migrated: dict = {}               # learned values from the old p_* entities (first start, step 8)
        # the tariff, asked in the setup (config entry, not entities; tariff.py); none stored: dynamic
        self.settings.update(tariff.entry_values(getattr(entry, "options", None), entry_setting_defaults()))
        self.settings.update(test_mode=False, test_target=None, test_freq=0.0, test_max_min=0.0)   # test_run service
        self.plan: Plan | None = None
        self._prev_steps: list = []                    # previous plan: covers the last seconds before a new plan starts
        self.plan_at: datetime | None = None
        self.plan_message = "not run yet"
        self.plan_restored = False                     # the plan is the stored one from before a restart
        self.saving_k_day: float | None = None
        self.fit: FitResult | None = None
        self.fit_at: datetime | None = None
        self._fit_tried = 0.0                        # last fit attempt (also a failed one), for the fallback
        self.fit_missing: list[str] = []
        self._listeners: list[Callable[[], None]] = []
        self._entities: dict = {}
        self._lock = asyncio.Lock()
        self.activity = Activity()                       # what it is busy with (fit, plan): sensor.wpo_activity
        self._unsubs: list[Callable[[], None]] = []
        self._replan_timer: Callable[[], None] | None = None
        self._last_plan = 0.0
        self._price_end: float | None = None           # end of the price list seen (fit when it grows)
        self._fit_due = False
        self.model_code: str | None = None
        self.model_reason = "not resolved yet"
        self._start_ts: float | None = None
        self._started = _time.time()                  # integration start: the room sensor may still be settling
        self._was_running = False
        self._stop_ts: float | None = None            # when the compressor last stopped (min off time)
        self._ramp_done = False                        # the start ramp of the current run has ended
        self._pulse = Pulse()                        # step-down pulses: at most 2 min, then 1 min at the hold
        self._pulse_timer = None
        self._pulse_at: float | None = None
        self._hz_avg = HzAvg(FREQ_AVG_S)             # 30-s mean frequency (the reading alternates between two values)
        self.fmodel = FreqModel()                    # identified model of the heat pump's frequency controller (+ learned scales)
        self.fest = FreqEstimator()                  # Kalman estimate of the real frequency
        self.clock = CheckClock()                    # when the heat pump checks its gap (once a minute), from its steps
        self._aim_timer = None
        self._aim_at: float | None = None
        self._test_deep = False                      # test mode: target more than 2 K below the outlet (latched)
        self._kind, self._level = "none", 0.0        # previous decision: a move or pulse in progress survives a postponed change
        self._kind_t = 0.0                           # since when that kind
        self._test_since: float | None = None        # test mode (identification): since when, fixed-gap step input
        self._test_msg: str | None = None
        self.moves = MoveLog()                       # frequency-control moves, for evaluation
        self._target_changed_at = 0.0
        self.target_now: int | None = None
        self.target_reason = "not computed yet"
        self.target_info: dict = {}
        self.observer = BiasObserver()
        self.room_filter = RoomFilter()               # the room temperature the plan starts from
        self._outlets: list[tuple[float, float]] = []  # outlet readings of the last minute (frequency control)
        self.alt = AltState()                       # actual alternative-sensor state (judged from the reading)
        self.alt_offset = AltOffset()               # its reading with the sensor on, learned (altoffset.py)
        self.drop = 0.0                             # the drop of the room reading after the heat stops (model.drop_step)
        self.water_x: float | None = None           # the heating water's excess over the room (model.water_step)
        self._water_ts: float | None = None
        self._lpm_heating: float | None = None      # pump flow last measured while heating (pumping.loop_dt_table)
        self._loop_dt: list | None = None           # the heat pump's ΔT per heat (model.Params.loop_dt; [] none)
        self._drop_ts: float | None = None
        self._off_since: float | None = None
        self.alt_decider = AltDecider()             # steering it: needed for the wanted frequency (capacity.alt_need)
        self.alt_want: bool | None = None
        self.alt_needs: list = []
        self.alt_reported: str | None = None        # what the switch (HeishaMon) reports
        self._irr_slow: tuple | None = None          # (ts, 3 h smoothed irradiance at ts)
        self.t_mass: tuple | None = None             # (ts, building-mass temperature at ts): planning.update_mass
        self.mass_seeded = False                     # t_mass from the statistics or the store, not just the reading
        self._sources: dict | None = None
        self._defrost_end: float | None = None
        self._was_defrost = False
        self.controller = Controller()
        self._hplink_init()
        self.control_last: list = []                 # commands of the last decision (sent in mode on, else would-send)
        self._was_live = False
        self.heat_power: float | None = None           # kW Heat power: all into the water incl. the tank, flow × ΔT corrected; < 0 in a defrost
        self.house_heat_power: float | None = None     # kW House heat power: into the house only (0 while heating the tank)
        self.hot_water_heat_power: float | None = None   # kW Hot water heat power: into the tank only
        self.water_corrected: dict = {}                # the corrected water now: flow / inlet (°C), lpm (measured_history)
        self.outdoor_air: dict = {}                    # the air at the outdoor unit now (live.outdoor_air_now)
        self.heat_counters = HeatCounters()            # heat delivered, removed by cooling, removed by defrost (kWh)
        self.cop_now: float | None = None              # measured: heat power / electricity over 15 min (space heating only)
        self.elec_now: float | None = None             # kW electricity now (the power source)
        self.plimit = PowerLimiter()                   # *Power limit now*: off below the minimum load (powerlimit.py) ...
        self.hz_power: float | None = None             # ... and above it a frequency limit now (live._decide)
        self.heater = HeaterDecider()                  # *Steer the backup heater*: free / blocked (heaterctl.py)
        self.heater_outdoor_want: float | None = None  # Heater on outdoor temp to set (20 while steered, yours after)
        self.heater_outdoor_user: float | None = None  # your own Heater on outdoor temp, put back when steering stops
        self._cop_win: list[tuple[float, float, float]] = []
        self.dt_offset = DeltaTOffset()
        self.flow_zero = FlowZero()                    # the flow sensor's zero offset, measured at every pump stop (measured_history.FlowZero)
        self.watercal = WaterCal()                     # the water sensors' absolute offset (measured_history.WaterCal)
        self.flow_corr_since: float | None = None      # from when the live flow (and so the heat power) is corrected
        self._unit_init()                      # the unit map, the outdoor offset and the live comparison (unit.py)
        self.water_loop: dict | None = None            # the Water loop model's last fit (fitting: fit_water_loop)
        self._meters: dict[str, EnergyRate] = {}
        self._unavailable: dict[str, float] = {}
        self._weather_fallback: str | None = None
        self._pfc: tuple | None = None                # (checked ts, hourly price forecast, ETag)
        self._price_note = ""
        self._om: tuple | None = None                 # (fetched ts, forecast, current) from Open-Meteo
        self._clim: dict | None = None                # days per year per daily mean °C (climate.py), stored
        self._clim_loaded = False
        self._clim_tried = 0.0
        self._clim_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.climate")
        self._wx_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.weather")     # the local weather history
        self.wx_hist = WeatherHistory()
        self.dhw_now = False
        # named ".defrost" for history: it holds the ΔT offset, capacity, bias, frequency model and moves
        self._store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.defrost")
        self._entry_id = entry.entry_id
        self._plan_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.plan")      # the last plan, for a restart
        self._pump_init()
        self.rules_state: dict = {}                  # HeishaMon's rules, read-only check (rules_delivery.py)
        self._guard_init()                           # the alternative-sensor boost's defrost guard (defrost_guard.py)
        self._heat_sources_init()                      # Other heat sources: observed, not steered (heatsources.py)
        self.source_notes: dict = {}

    # ------------------------------------------------------------ plumbing
    @property
    def sources(self) -> dict:
        """Configured sources, with empty ones filled by auto-discovery (refreshed every tick). The
        alternative outdoor sensor switch only with *Use the alternative outdoor sensor* on."""
        if self._sources is None:
            self.refresh_sources()
        if not self.settings.get("use_alt"):
            return {k: v for k, v in self._sources.items() if k != SRC_ALT}
        return self._sources

    @callback
    def refresh_sources(self) -> None:
        self._sources, self.source_notes = resolve(self.hass, dict(self.entry.options))
        self.check_availability()

    @callback
    def check_availability(self) -> None:
        now = _time.time()
        for key, eid in self.sources.items():
            if key in INFO_SOURCES:                    # informational only (a fallback exists): never degrades health
                continue
            if key == "price" and not tariff.is_dynamic(self.settings):   # fixed / two-rate: the sensor is ignored
                self._unavailable.pop(key, None)
                continue
            st = self.hass.states.get(eid) if eid else None
            bad = _is_unknown(st)
            if bad:
                self._unavailable.setdefault(key, now)
            else:
                self._unavailable.pop(key, None)

    def health(self) -> tuple[str, dict]:
        """('ok' | 'degraded' | 'no plan', details) for the sensor-health sensor."""
        src = self.sources
        unav = {k: dt_util.utc_from_timestamp(t).isoformat() for k, t in sorted(self._unavailable.items())}
        reduced = []
        if self._weather_fallback:
            reduced.append(self._weather_fallback)
        if src.get(SRC_DEFROST) and self._defrost_state() is None:
            reduced.append("defrost state unknown: water target left unchanged")
        if not src.get(SRC_FREQ) or SRC_FREQ in self._unavailable:
            reduced.append("compressor running judged from heat output")
        if any(k in self._unavailable for k in (SRC_PUMP, SRC_OUTLET, SRC_INLET)) or self.heat_power is None:
            reduced.append("house heat power unavailable: HeishaMon heat sensor used")
        if SRC_HEAT in self._unavailable:
            reduced.append("heat output unavailable: bias correction pauses")
        if SRC_ELEC in self._unavailable:
            reduced.append("power consumption unavailable: measured COP pauses")
        age = self.plan_age_min()
        stale = self.plan_stale()
        if stale:
            reduced.append("plan stale or missing: " + self.plan_message)
        state = "no plan" if stale else ("degraded" if unav or reduced else "ok")
        return state, {"unavailable_since": unav, "reduced": reduced,
                       "plan_age_min": None if age is None else round(age), "plan_stale": stale}

    @callback
    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    @callback
    def register_entity(self, key: str, entity) -> None:
        self._entities[key] = entity

    @callback
    def persist_option_setting(self, key: str, value) -> None:
        """A Configure / setup setting changed by HeishaOpt itself (the boost switched off by the defrost guard): into
        the entry's options too, without the reload an options change otherwise brings (__init__._reload)."""
        from .const import OPT_SETTINGS
        opts = dict(self.entry.options or {})
        s = dict(opts.get(OPT_SETTINGS) or {})
        if s.get(key) == value:
            return
        s[key] = value
        opts[OPT_SETTINGS] = s
        try:
            self.skip_reload = True
            self.hass.config_entries.async_update_entry(self.entry, options=opts)
        except Exception as err:  # noqa: BLE001 - the setting stays off for this run at least
            self.skip_reload = False
            _LOGGER.warning("Could not store %s=%s in the options: %s", key, value, err)

    @callback
    def set_setting(self, key: str, value, replan: bool = True) -> None:
        changed = self.settings.get(key) != value
        self.settings[key] = value
        if replan and changed and key in ("alt_offset_k", "alt_slope"):
            self.guard_settings_changed()             # the defrost guard's rules carry them: check again
        if key in NO_REPLAN:
            if replan:                                 # a test setting: apply at once, no new plan
                self.update_target()
            return
        if replan and self.settings["mode"] != "off":
            if self._replan_timer:
                self._replan_timer()
            self._replan_timer = async_call_later(self.hass, REPLAN_DELAY_S, self._delayed_replan)

    @callback
    def _on_room(self, event) -> None:
        """The room sensor came back (e.g. Node-RED reconnecting after a restart): replan at once."""
        new = event.data.get("new_state")
        if new is None or new.state in ("unknown", "unavailable"):
            return
        # only when a plan failed for want of the room temperature: during the start-up wait the plan follows its own
        # timer. Before 0.26 every room change without a plan queued a replan: a restart (12 min without a plan, the room
        # average changing every few seconds) queued dozens, which then ran back to back for hours (3-4 Dec)
        if "room temperature unavailable" in (self.plan_message or ""):
            self.hass.async_create_task(self.async_replan())

    @callback
    def _on_error(self, event) -> None:
        if self.error_reading():
            self._notify()

    def start(self) -> None:
        self._started = _time.time()
        ids = [self.sources.get(k) for k in (SRC_FREQ, SRC_OUTLET, SRC_HEAT, SRC_DEFROST, SRC_INLET, SRC_PUMP, SRC_ELEC,
                                             SRC_VALVE, SRC_PIPE, SRC_OUT_HP)]
        ids = [i for i in ids if i]
        if ids:
            self._unsubs.append(async_track_state_change_event(self.hass, ids, self.update_target))
        if self.sources.get(SRC_ERROR):                  # heat-pump errors: at once (errors.py)
            self._unsubs.append(async_track_state_change_event(self.hass, [self.sources[SRC_ERROR]], self._on_error))
            self.error_reading()
        if self.sources.get(SRC_ROOM):                   # replan as soon as the room temperature is back
            self._unsubs.append(async_track_state_change_event(self.hass, [self.sources[SRC_ROOM]], self._on_room))
        self._unsubs.append(async_track_time_change(self.hass, self._tick, minute=list(range(TICK_MIN - 1, 60, TICK_MIN)),
                                                    second=TICK_SECOND))
        self._unsubs.append(async_track_time_change(self.hass, self._on_quarter, minute=[0, 15, 30, 45], second=0))
        self._unsubs.append(async_call_later(self.hass, FIRST_RUN_S, self._first))
        # the alternative sensor's fail-safe: off when Home Assistant stops, and now if HeishaOpt left it on
        from homeassistant.const import EVENT_HOMEASSISTANT_STOP

        async def _on_stop(_event) -> None:
            await self.async_alt_failsafe("Home Assistant stops")
        self._unsubs.append(self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _on_stop))
        if self.alt_on_by_us:
            self.hass.async_create_task(self.async_alt_failsafe("start-up: left on by HeishaOpt"))
        self.rules_check_start()                     # HeishaMon's rules: out of date, conflicts (read-only)
        self.guard_start()                           # the defrost guard: after the start (boost on) and daily
        self.hass.async_create_task(self.async_load_unit_mapfile())   # the cached map, else downloaded once

    @callback
    def stop(self) -> None:
        for u in self._unsubs:
            u()
        self._unsubs.clear()
        if self._replan_timer:
            self._replan_timer()
        if self._pulse_timer:
            self._pulse_timer()
            self._pulse_timer = None
        if self._aim_timer:
            self._aim_timer()
            self._aim_timer = None

    async def _first(self, _now=None) -> None:
        if self.plan is None or self.plan_restored:
            self.plan_message = (self._restored_note() + "start-up: fitting the models (1-3 min), then the first "
                                 "new plan" if self.plan_restored else "start-up: fitting the models (1-3 min), then the first plan")
            self._notify()
        await self.async_fit(apply=False)
        await self.async_replan()

    def water_off(self, now: float | None = None) -> float:
        """K to subtract from an inlet/outlet reading for the models (the sensors' absolute offset, measured_history.WaterCal); 0
        with *Correct the water temperatures* off or no estimate. The steering keeps the heat pump's own readings."""
        if not self.settings.get("correct_water_temps"):
            return 0.0
        return self.watercal.offset(_time.time() if now is None else now)

    def correct_history(self, rows: list[dict], house_since: float | None = None) -> dict:
        """The one correction of history rows (measured_history.correct_history_rows): the flow sensor's zero on the
        flow and the flow-based heat, the water sensors' offset of each row's day on outlet, inlet and lowest outlet
        (with *Correct the water temperatures* on)."""
        wc = self.watercal if self.settings.get("correct_water_temps") and self.watercal.days else None
        return correct_history_rows(rows, self.flow_zero, wc, house_since=house_since)

    def flow_lpm(self, now: float | None = None) -> float | None:
        """The pump flow now, corrected for the flow sensor's zero offset (measured_history.FlowZero): the flow every model
        and the pump steering use."""
        return self.flow_zero.corrected(now if now is not None else _time.time(), _float(self.hass, self.sources.get(SRC_PUMP)))

    def _restored_note(self) -> str:
        return f"restored plan from {dt_util.as_local(self.plan_at):%H:%M} in use; " if self.plan_restored and self.plan_at else ""

    def _stored(self) -> dict:
        return {"dt_offset": self.dt_offset.offset, "dt_offset_hours": self.dt_offset.hours,
                "bias": {"kw": self.observer.bias_kw, "history": self.observer.history, "ts": _time.time()},
                "price_end": self._price_end, "moves": self.moves.done,
                "fmodel": self.fmodel.to_dict(), "check_clock": self.clock.to_dict(),
                "t_mass": list(self.t_mass) if self.t_mass else None, "pump": self._pump_stored(),
                "drop": [self.drop, self._drop_ts], "pmin_kw": self.plimit.pmin_kw,
                "heater_outdoor_user": self.heater_outdoor_user,
                "flow_zero": [list(e) for e in self.flow_zero.events[-400:]], "flow_corr_since": self.flow_corr_since,
                "watercal": [list(d) for d in self.watercal.days[-60:]], "heat_counters": self.heat_counters.to_list(),
                "water_loop": self.water_loop, "unit": self.unit_stored(),
                "hplink": self.hplink_stored(), "other_heat": self.heat_sources_stored(),
                "learned": {k: self.settings[k] for k in LEARNED_KEYS if k in self.settings},
                "errors": self.errors.to_dict(), "alt_offset": self.alt_offset.to_dict()}

    def learned_load(self, stored: dict | None) -> None:
        """The learned model values (p_*) from the store; before step 8 they were number entities: their old values
        (settings_migrate.migrate) are used once."""
        src = stored if isinstance(stored, dict) and stored else self.learned_migrated
        for k, v in (src or {}).items():
            k = LEARNED_RENAMED.get(k, k)         # names from before the glossary's "heat gain" (11 Dec 2026)
            v = coerce(k, v) if k in LEARNED_KEYS else None
            if v is not None:
                self.settings[k] = v

    async def async_set_learned(self, values: dict) -> list[str]:
        """A manual override of learned values (Configure → Learned values): set, stored at once, and a new plan.
        The keys changed."""
        changed = []
        for k, v in values.items():
            v = coerce(k, v) if k in LEARNED_KEYS else None
            if v is not None and v != self.settings.get(k):
                self.settings[k] = v
                changed.append(k)
        if changed:
            _LOGGER.info("Learned values set by hand: %s", ", ".join(f"{k}={self.settings[k]}" for k in changed))
            await self._store.async_save(self._stored())
            self._notify()
            if self.settings["mode"] != "off":
                self.hass.async_create_task(self.async_replan())
        return changed

    def _record_history(self) -> None:
        """The heat counters into the store (written at most hourly; flushed on shutdown)."""
        self._store.async_delay_save(self._stored, HISTORY_SAVE_S)

    async def _remove_old_files(self) -> None:
        """Files of earlier versions that are no longer kept: the own 5-minute history (the recorder's statistics are
        used instead) and the forecast log. Removed once; nothing else depends on them."""
        import os

        def _rm() -> list[str]:
            gone = []
            for path in (self.hass.config.path(".storage", f"wp_optimizer.{self._entry_id}.history"),
                         self.hass.config.path("wp_optimizer", f"forecast_log_{self._entry_id}.jsonl")):
                if os.path.exists(path):
                    os.remove(path)
                    gone.append(os.path.basename(path))
            folder = self.hass.config.path("wp_optimizer")
            if os.path.isdir(folder) and not os.listdir(folder):
                os.rmdir(folder)
            return gone
        try:
            gone = await self.hass.async_add_executor_job(_rm)
            if gone:
                _LOGGER.info("Removed files no longer used: %s", ", ".join(gone))
        except OSError as err:
            _LOGGER.warning("Old files could not be removed: %s", err)

    async def async_load(self) -> None:
        await self._remove_old_files()
        await self._restore_plan()
        try:
            self.wx_hist.load(await self._wx_store.async_load())
        except Exception as err:  # noqa: BLE001 - rebuilt from Open-Meteo's past days
            _LOGGER.warning("Weather history could not be loaded: %s", err)
        data = await self._store.async_load() or {}
        self.learned_load(data.get("learned"))
        self.errors.load(data.get("errors"))
        self.alt_offset.load(data.get("alt_offset"))
        self.dt_offset.offset = float(data.get("dt_offset", 0.0))
        self.dt_offset.hours = float(data.get("dt_offset_hours", 0.0))
        self._price_end = data.get("price_end")
        if isinstance(data.get("moves"), list):
            self.moves = MoveLog(done=data["moves"])
        self.fmodel.load(data.get("fmodel"))
        self._pump_load(data.get("pump"))
        self.hplink_load(data.get("hplink"))
        self.heat_sources_load(data.get("other_heat"))
        v = data.get("pmin_kw")
        self.plimit.pmin_kw = float(v) if isinstance(v, (int, float)) and v > 0 else None
        try:
            for d in data.get("watercal") or []:
                if isinstance(d, (list, tuple)) and len(d) == 3:
                    self.watercal.days.append((float(d[0]), float(d[1]), int(d[2])))
            if self.watercal.days:
                self.watercal.note = "restored"
            for ev in data.get("flow_zero") or []:
                self.flow_zero.add_event(float(ev[0]), float(ev[1]))
        except (TypeError, ValueError, IndexError):
            pass
        if data.get("heat_counters") is not None:
            self.heat_counters = HeatCounters.from_list(data["heat_counters"])
        self.unit_load(data.get("unit") or data.get("unit_factors"))   # (the old "refrigerant" and "series" fits are dropped)
        wl = data.get("water_loop", data.get("hydraulic"))   # stored as "hydraulic" before 0.28
        if isinstance(wl, dict):
            self.water_loop = wl
        v = data.get("flow_corr_since")
        self.flow_corr_since = float(v) if isinstance(v, (int, float)) else _time.time()
        v = data.get("heater_outdoor_user")
        self.heater_outdoor_user = float(v) if isinstance(v, (int, float)) else None
        try:
            dv, dts = data.get("drop") or (0.0, None)
            if dts is not None and _time.time() - float(dts) < 6 * 3600:
                self.drop = min(0.0, float(dv))
        except (TypeError, ValueError):
            pass
        if self.clock.load(data.get("check_clock"), _time.time()):
            _LOGGER.info("Check clock restored (confirmed %.0f min ago)", (_time.time() - self.clock.confirmed) / 60)
        tm = data.get("t_mass")
        try:
            if tm and _time.time() - float(tm[0]) < MASS_INIT_H * 3600:
                self.t_mass, self.mass_seeded = (float(tm[0]), float(tm[1])), True
        except (TypeError, ValueError, IndexError):
            pass
        bias = data.get("bias") or {}
        if bias and _time.time() - float(bias.get("ts", 0)) < BIAS_KEEP_H * 3600:   # a restart keeps the correction
            self.observer.bias_kw = float(bias.get("kw", 0.0))
            self.observer.history = [tuple(h) for h in bias.get("history", [])][-BIAS_HISTORY_KEEP:]

    def _plan_stored(self) -> dict:
        return {"plan": dataclasses.asdict(self.plan) if self.plan else None,
                "plan_at": self.plan_at.isoformat() if self.plan_at else None}

    def save_plan(self) -> None:
        """Store the new plan (written within seconds, and at shutdown): after a restart it steers until the
        first new plan (fit and plan take a few minutes, and the room average settles first)."""
        self._plan_store.async_delay_save(self._plan_stored, PLAN_SAVE_S)

    async def _restore_plan(self) -> None:
        """The stored plan, when it is younger than *Plan counts as stale after* and covers the current step:
        the heat pump follows it until the first new plan, instead of keeping its last target for minutes."""
        try:
            data = await self._plan_store.async_load() or {}
            at = dt_util.parse_datetime(data.get("plan_at") or "")
            d = data.get("plan")
            if not d or at is None or not d.get("ok") or not d.get("steps"):
                return
            age_min = (dt_util.utcnow() - at).total_seconds() / 60
            if age_min > self.settings["plan_stale_min"]:
                return
            plan = Plan(**{k: v for k, v in d.items() if k in Plan.__dataclass_fields__})
            now = _time.time()
            dt = plan.steps[1]["ts"] - plan.steps[0]["ts"] if len(plan.steps) > 1 else 900
            # it covers now, or starts within a step (a plan made just before its quarter hour)
            if not (plan.steps[0]["ts"] <= now + dt and now < plan.steps[-1]["ts"] + dt):
                return
            self.plan, self.plan_at, self.plan_restored = plan, at, True
            self.plan_message = f"restored plan from {dt_util.as_local(at):%H:%M}, in use until the first new plan"
            _LOGGER.info("Plan from %s restored (%.0f min old): it steers until the first new plan", at, age_min)
        except Exception as err:  # noqa: BLE001 - a broken store only means waiting for the first plan as before
            _LOGGER.warning("The stored plan could not be restored: %s", err)

    async def _tick(self, _now=None) -> None:
        self._record_history()
        self.update_mass(_float(self.hass, self.sources.get(SRC_ROOM)))
        self.refresh_sources()
        self.hplink_tick(_time.time())
        self.errors.touch(_time.time())
        self.error_issue(_time.time())
        self._store.async_delay_save(self._stored, STORE_SAVE_S)
        local = dt_util.now()
        last = max(self.fit_at.timestamp() if self.fit_at else 0.0, self._fit_tried)
        if self._fit_tried and _time.time() - last > FIT_FALLBACK_H * 3600:
            _LOGGER.info("No new prices for %d h: fitting anyway", FIT_FALLBACK_H)
            await self.async_fit(apply=None)
        if self.settings["mode"] != "off" and self._replan_due(local):
            await self.async_replan()
        else:
            self.update_target()
