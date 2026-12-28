"""Holds settings and every part, runs the Local fit (nightly) and the replan, notifies entities.

WpoCoordinator is composed of parts (part.py), each owning its state and methods: forecast (plan/forecast.py), planner
(plan/replan.py), local_fit (history/fit_run.py), live (heatpump/live.py), test_mode, pump (heatpump/pump_live.py),
unit_live (heatpump/unit_live.py), heishamon (heatpump/heishamon_link.py), defrost_guard, frequency_report, rules,
errors and other_heat. This module keeps the shared state, the sources and their health, listeners, settings,
start / stop, storage and the clock ticks."""
from __future__ import annotations

import asyncio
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

from .ha.activity import Activity
from .models.capacity import AltDecider, AltState
from .config import CFG
from .const import (INTERNAL_SETTINGS, LEARNED_KEYS, NUMBERS, SELECTS, SRC_ALT, SRC_DEFROST, SRC_ELEC, SRC_FREQ,
                    SRC_HEAT, SRC_INLET, SRC_OUT_HP,
                    SRC_ERROR, SRC_MODEL, SRC_OUTLET, SRC_PIPE, SRC_PUMP, SRC_ROOM, SRC_VALVE, SWITCHES, TIMES,
                    NO_REPLAN, OPT_DEVICE)
from .heatpump.controller import Controller
from .models.defrost import DeltaTOffset
from .heatpump.defrost_guard import DefrostGuard
from .heatpump.elec_check import ElecCheck
from .heatpump.rules_delivery import RulesCheck
from .heatpump.model_bytes import ModelBytes
from .ha import panaproxy
from .ha.discovery import TANK_BY_TEMP, device_entries, entities_from_hass, resolve
from .heatpump.errors import HeatPumpErrors
from .heatpump.frequency_report import FrequencyReport
from .ha.settings_migrate import coerce, entry_settings
from .models.fit import FitResult
from .history.fit_run import LocalFit
from .plan.forecast import Forecast
from .heatpump.heating_run import HeatingRun
from .heatpump.steering import Steering
from .heatpump.heater_control import HeaterDecider
from .history.other_heat_live import OtherHeat
from .models.alt_offset import AltOffset
from .history.measured_history import FlowZero, HeatCounters, WaterCal, correct_history_rows
from .history import heat_meter, room_sensor
from .history.liquid import Liquid
from .history.write_log import SAVE_S as WRITE_LOG_SAVE_S, WriteLog
from .heatpump.heat_curve_live import HeatCurveLive
from .heatpump.heishamon_link import HeishaMonLink
from .history.weather_history import WeatherHistory
from .heatpump.live import LiveControl
from .heatpump.power_limit import PowerLimiter
from .heatpump.dhw_only import ModePark
from .heatpump.tank_control import TankSteer
from .heatpump.pump_live import Pump
from .heatpump.unit_live import UnitLive
from .models.observer import BIAS_KEEP_H, HISTORY_KEEP as BIAS_HISTORY_KEEP, BiasObserver, RoomFilter
from .plan.plan_types import Plan
from .plan.replan import TICK_MIN, Planner
from .models.power_units import EnergyRate
from .heatpump.test_mode import TestMode
from .plan import tariff
from .const import entry_setting_defaults
from .ha.states import _float, _is_unknown
from .history.fit_run import MASS_INIT_H   # a stored building-mass temperature older than this is not restored
from .models.tank_model import TankModel
from .models.units import HOUR_S, PLAN_STEP_S


# sources that only refine something with a fallback: their unavailability is not a health problem. The heater
# capacity (HeishaMon TOP147) is in HeishaMon's installer group, off by default: then the model code gives it
INFO_SOURCES = {"error", "liquid_type", "pump_mode", "ext_heater_on", "sterilization", "quiet_mode", "powerful_mode",
                "heater_capacity", "hex_outlet", "discharge_temp", "inside_pipe", "eva_outlet", "expansion_valve",
                "ipm_temp", "fan_speed",
                "anti_freeze", "pad_heater", "tank_temp", "tank_target", "tank_delta", "tank_elec",
                # the tank (ADR-0012): Plan hot water says when it lacks them
                "tank_run_mode", "force_dhw", "operating_mode"}
_LOGGER = logging.getLogger(__name__)
# tunable values: tuning.yaml (sections fit, live, timing); the parts' own in their modules
_TIME = CFG["timing"]
FIT_FALLBACK_H = CFG["fit"]["fallback_h"]   # fit anyway when the last one is this old
FIT_NIGHTLY_AT = CFG["fit"]["nightly_at"]   # the daily fit: local hour, minute, second
TICK_SECOND = _TIME["tick_second"]          # the tick (replan.TICK_MIN) runs at this second
DROP_KEEP_H = CFG["house"]["off_drop_keep_h"]   # after a restart the room's stored drop holds this long
FIRST_RUN_S = _TIME["first_run_s"]          # the first fit and plan after start-up
PLAN_SAVE_S = _TIME["plan_save_s"]          # a new plan is stored within this many seconds (restored after a restart)
REPLAN_DELAY_S = _TIME["replan_delay_s"]    # a changed setting replans after this
STORE_SAVE_S = _TIME["store_save_s"]        # store write delay at each tick
HISTORY_SAVE_S = _TIME["history_save_s"]    # the store (heat counters) is written at most this often
# the steering's learned state (check clock, moves, frequency model) handed from a stopping coordinator to the next one
# of the same entry: a reload or Reconfigure starts with it even when the store on disk is a few minutes old
_HANDOFF = "wp_optimizer_steer_handoff"


# learned model values renamed to the glossary's terms (11 Dec 2026): the stored old key → the new one
LEARNED_RENAMED = {"p_sun_gain": "p_sun_heat_gain", "p_sun_gain_slow": "p_sun_heat_gain_slow",
                   "p_internal_gain": "p_internal_heat_gain", **{f"p_gain_{k}": f"p_internal_heat_gain_{k}"
                                                                 for k in ("c1", "c2", "s1", "s2")}}


class WpoCoordinator:
    """Holds the settings and the parts (each owns its state: part.py), wires them, runs the tick and notifies the
    entities."""
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass, self.entry = hass, entry
        self.settings: dict = {n.key: n.default for n in NUMBERS}
        self.settings.update({k: dtime.fromisoformat(v[1]) for k, v in TIMES.items()})
        self.settings.update({k: v[2] for k, v in SELECTS.items()})
        self.settings.update({k: v[1] for k, v in SWITCHES.items()})
        self.settings.update(INTERNAL_SETTINGS)                 # fixed since step 7 (no entity)
        self.settings.update(entry_settings(getattr(entry, "options", None)))   # setup and Configure (step 8)
        # the parts (part.py): created first, so the state below can be set on them
        self.forecast = Forecast(self)                   # weather and price forecasts (plan/forecast.py)
        self.planner = Planner(self)                     # the Plan and the Replan (plan/replan.py)
        self.local_fit = LocalFit(self)                  # the Local fit and the Model in use (history/fit_run.py)
        self.live = LiveControl(self)                    # live measurement and steering (heatpump/live.py)
        self.test_mode = TestMode(self)                  # the Test mode (heatpump/test_mode.py)
        self.pump = Pump(self)                           # Pump duty and Pump calibration (heatpump/pump_live.py)
        # TOP92 bytes from MQTT (heatpump/model_bytes.py)
        self.model_bytes = ModelBytes(hass, lambda: self.local_fit.resolve_model())
        self.unit_live = UnitLive(self)                # the Fitted model live (heatpump/unit_live.py)
        # the HeishaMon link: writes, fail-safe (heatpump/heishamon_link.py)
        self.heishamon = HeishaMonLink(self)
        self.heat_curve = HeatCurveLive(self)            # the heat pump's heating curve (heatpump/heat_curve_live.py)
        self.defrost_guard = DefrostGuard(self)          # the Defrost guard (heatpump/defrost_guard.py)
        # steering support and frequency data (heatpump/frequency_report.py)
        self.frequency_report = FrequencyReport(self)
        # heat-pump errors (HeishaMon TOP44; heatpump/errors.py)
        self.errors = HeatPumpErrors(hass, lambda: self.sources)
        self.learned_migrated: dict = {}               # learned values from the old p_* entities (first start, step 8)
        # the tariff, asked in the setup (config entry, not entities; plan/tariff.py); none stored: dynamic
        self.settings.update(tariff.entry_values(getattr(entry, "options", None), entry_setting_defaults()))
        self.settings.update(test_mode=False, test_target=None, test_freq=0.0, test_max_min=0.0)   # test_run service
        self.planner.plan: Plan | None = None
        # previous plan: covers the last seconds before a new plan starts
        self.planner._prev_steps: list = []
        self.planner.plan_at: datetime | None = None
        self.plan_message = "not run yet"
        self.planner.plan_restored = False                     # the plan is the stored one from before a restart
        self.planner.saving_k_day: float | None = None
        self.local_fit.fit: FitResult | None = None
        self.local_fit.fit_at: datetime | None = None
        self.local_fit._fit_tried = 0.0                        # last fit attempt (also a failed one), for the fallback
        self.local_fit.fit_missing: list[str] = []
        self._listeners: list[Callable[[], None]] = []
        self._entities: dict = {}
        self._lock = asyncio.Lock()
        self.activity = Activity()                       # what it is busy with (fit, plan): sensor.wpo_activity
        self._unsubs: list[Callable[[], None]] = []
        self.planner._replan_timer: Callable[[], None] | None = None
        self.planner._last_plan = 0.0
        self.local_fit.model_code: str | None = None
        self.local_fit.model_reason = "not resolved yet"
        self.live._start_ts: float | None = None
        self.first_start: float | None = None             # when this install first ran (the first days' notice)
        # the last applied Local fit (None: none yet on this install)
        self.local_fit.fit_applied_at: float | None = None
        self._started = _time.time()                  # integration start: the room sensor may still be settling
        self.live._was_running = False
        self.live.heating = HeatingRun()              # for the min on and min off time
        self.steer = Steering()                       # the water-target steering's own state (heatpump/steering.py)
        self.live._pulse_timer = None
        self.live._pulse_at: float | None = None
        self.live._aim_timer = None
        self.live._aim_at: float | None = None
        # test mode: target more than 2 K below the outlet (latched)
        self.test_mode._test_deep = False
        # test mode (identification): since when, fixed-gap step input
        self.test_mode._test_since: float | None = None
        self.test_mode._test_msg: str | None = None
        self.live.target_info: dict = {}
        self.observer = BiasObserver()
        self.room_filter = RoomFilter()               # the room temperature the plan starts from
        self.alt = AltState()                       # actual alternative-sensor state (judged from the reading)
        self.alt_offset = AltOffset()               # its reading with the sensor on, learned (models/alt_offset.py)
        # the drop of the room reading after the heat stops (model.drop_step)
        self.live.drop = 0.0
        self.live.water_x: float | None = None           # the heating water's excess over the room (model.water_step)
        self.live._water_ts: float | None = None
        self.live._lpm_heating: float | None = None      # pump flow last measured while heating (pumping.loop_dt_table)
        self._loop_dt: list | None = None           # the heat pump's ΔT per heat (model.Params.loop_dt; [] none)
        self.live._drop_ts: float | None = None
        self.live._off_since: float | None = None
        self.alt_decider = AltDecider()             # steering it: needed for the wanted frequency (capacity.alt_need)
        self.live.alt_want: bool | None = None
        self.live.alt_needs: list = []
        self.live.alt_reported: str | None = None        # what the switch (HeishaMon) reports
        self.planner._irr_slow: tuple | None = None          # (ts, 3 h smoothed irradiance at ts)
        self.t_mass: tuple | None = None             # (ts, building-mass temperature at ts): replan.update_mass
        self.mass_seeded = False                     # t_mass from the statistics or the store, not just the reading
        self._sources: dict | None = None
        self.panaproxy: dict | None = None      # a PanaProxy instead of HeishaMon: its entities by HeishaMon name
        self.live.controller = Controller()
        # commands of the last decision (sent in mode on, else would-send)
        self.live.control_last: list = []
        self.live._was_live = False
        self.live._buffer_used = 0.0               # the buffer delta the water target was last sent with
        # kW Heat power: all into the water incl. the tank, flow × ΔT corrected; < 0 in a defrost
        self.live.heat_power: float | None = None
        # kW House heat power: into the house only (0 while heating the tank)
        self.live.house_heat_power: float | None = None
        self.live.hot_water_heat_power: float | None = None   # kW Hot water heat power: into the tank only
        # the corrected water now: flow / inlet (°C), lpm (measured_history)
        self.live.water_corrected: dict = {}
        self.live.outdoor_air: dict = {}                    # the air at the outdoor unit now (live.outdoor_air_now)
        self.heat_counters = HeatCounters()            # heat delivered, removed by cooling, removed by defrost (kWh)
        # the electricity sensor at 0 W while the compressor runs (the panel's banner)
        self.elec_check = ElecCheck()
        # measured: heat power / electricity over 15 min (space heating only)
        self.live.cop_now: float | None = None
        self.live.elec_now: float | None = None             # kW electricity now (the power source)
        # the backup heater now: (kW, how) (heatpump/live.py _heater_power)
        self.live.heater_now: tuple = (0.0, None)
        # *Power limit now*: off below the minimum load (heatpump/power_limit.py) ...
        self.plimit = PowerLimiter()
        self.live.hz_power: float | None = None             # ... and above it a frequency limit now (live._decide)
        # *Steer the backup heater*: free / blocked (heatpump/heater_control.py)
        self.heater = HeaterDecider()
        # Heater on outdoor temp to set (20 while steered, yours after)
        self.live.heater_outdoor_want: float | None = None
        # your own Heater on outdoor temp, put back when steering stops
        self.live.heater_outdoor_user: float | None = None
        self.live._cop_win: list[tuple[float, float, float]] = []
        self.dt_offset = DeltaTOffset()
        # the flow sensor's zero offset, measured at every pump stop (measured_history.FlowZero)
        self.flow_zero = FlowZero()
        self.watercal = WaterCal()                     # the water sensors' absolute offset (measured_history.WaterCal)
        self.flow_corr_since: float | None = None      # from when the live flow (and so the heat power) is corrected
        # water or glycol: the factor on every flow × ΔT (history/liquid.py)
        self.liquid = Liquid()
        # *I have a heat meter* (history/heat_meter.py)
        self.meter_on = heat_meter.active(getattr(entry, "options", None))
        # HeishaMon's raw outlet − the meter's: the raw scale for every write
        self.meter_offset = heat_meter.MeterOffset()
        self.meter_since: float | None = None          # from when the live heat is this meter's (heat_meter.since)
        # the fitted model, the outdoor offset and the live comparison (heatpump/unit_live.py)
        self.unit_live._unit_init()
        # the Water loop model's last fit (fitting: fit_water_loop)
        self.local_fit.water_loop: dict | None = None
        # the tank model's last fit (models/tank_model.py; ADR-0012)
        self.local_fit.tank: TankModel | None = None
        self._meters: dict[str, EnergyRate] = {}
        self._unavailable: dict[str, float] = {}
        self.forecast._weather_fallback: str | None = None
        self.forecast._pfc: tuple | None = None                # (fetched ts, price forecast in €, zone)
        self.forecast._pfc_try: dict = {}                      # zone: the last try
        self.forecast._rates: tuple | None = None              # (fetched ts, {currency: per €})
        self.forecast._rates_try = 0.0
        self.planner._price_note = ""
        self.forecast._om: tuple | None = None                 # (fetched ts, forecast, current) from Open-Meteo, stored
        # days per year per daily mean °C (history/climate.py), stored
        self.forecast._clim: dict | None = None
        self.forecast._clim_loaded = False
        self.forecast._clim_tried = 0.0
        self._clim_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.climate")
        self._wx_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.weather")     # the local weather history
        # the last forecast (plan/forecast.py)
        self._om_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.open_meteo")
        self.wx_hist = WeatherHistory()
        self.live.dhw_now = False
        # °C the tank now (HeishaMon TOP10; None without a tank source)
        self.live.tank_temp: float | None = None
        self.live.tank_target: float | None = None        # °C the Tank target now (TOP9 / SET11)
        self.live.tank_delta: float | None = None         # K the reheat delta now (TOP22)
        self.live.park = ModePark()                      # DHW only between runs (heatpump/dhw_only.py)
        # Plan hot water: the Tank target and Force DHW (ADR-0012 stage 4)
        self.live.tank_steer = TankSteer()
        self.live.tank_run_mode: str | None = None        # the run mode's state now (TOP145 / TOP140), read only
        # named ".defrost" for history: it holds the ΔT offset, capacity, bias, frequency model and moves
        self._store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.defrost")
        self._entry_id = entry.entry_id
        self._plan_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.plan")      # the last plan, for a restart
        # the last fit, for a restart (LocalFit)
        self._fit_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.fit")
        self._wlog_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.write_log")  # 7 days of writes (diagnostics)
        self.write_log = WriteLog()
        self.pump._pump_init()
        # HeishaMon's rules: read-only check
        self.rules = RulesCheck(hass, self.settings, self.defrost_guard.guard_rules, self.defrost_guard.heishamon_host)
        # the alternative-sensor boost's defrost guard (heatpump/defrost_guard.py)
        self.defrost_guard._guard_init()
        # Other heat sources: observed, not steered (history/other_heat_live.py)
        self.other_heat = OtherHeat(hass, entry, lambda: self.local_fit.fit)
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
        opts = dict(self.entry.options)
        self._sources, self.source_notes = resolve(self.hass, opts,
                                                   TANK_BY_TEMP in (getattr(self, "source_notes", None) or {}))
        # a PanaProxy instead of HeishaMon (shadow only): the entities the link looks up by name
        self.panaproxy = (panaproxy.extra(entities_from_hass(self.hass),
                                          device_entries(self.hass, opts.get(OPT_DEVICE)))
                          if self.source_notes.get("connection") == panaproxy.LINK else None)
        self.check_availability()

    def connection(self) -> str | None:
        """Where the heat pump's readings come from, for the reports: "HeishaMon", "PanaProxy" or other entities chosen
        by hand; None: no outlet source."""
        link = (self.source_notes or {}).get("connection")
        return "PanaProxy" if link == panaproxy.LINK else link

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
        if self.forecast._weather_fallback:
            reduced.append(self.forecast._weather_fallback)
        if src.get(SRC_DEFROST) and self.live._defrost_state() is None:
            reduced.append("defrost state unknown: water target left unchanged")
        if not src.get(SRC_FREQ) or SRC_FREQ in self._unavailable:
            reduced.append("compressor running judged from heat output")
        if any(k in self._unavailable for k in (SRC_PUMP, SRC_OUTLET, SRC_INLET)) or self.live.heat_power is None:
            reduced.append("house heat power unavailable: HeishaMon heat sensor used")
        if SRC_HEAT in self._unavailable:
            reduced.append("heat output unavailable: bias correction pauses")
        if SRC_ELEC in self._unavailable:
            reduced.append("power consumption unavailable: measured COP pauses")
        fm = getattr(self.local_fit.fit, "message", "") or ""
        if "Recorder database" in fm:                  # issue #8: a damaged part of the Recorder's database
            reduced.append("fit: " + fm[fm.index("Recorder database") if "partly" in fm else 0:])
        age = self.planner.plan_age_min()
        stale = self.planner.plan_stale()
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
            self.defrost_guard.guard_settings_changed()             # the defrost guard's rules carry them: check again
        if key in NO_REPLAN:
            if replan:                                 # a test setting: apply at once, no new plan
                self.live.update_target()
            return
        if replan and self.settings["mode"] != "off":
            if self.planner._replan_timer:
                self.planner._replan_timer()
            self.planner._replan_timer = async_call_later(self.hass, REPLAN_DELAY_S, self.planner._delayed_replan)

    @callback
    def _on_room(self, event) -> None:
        """The room sensor came back (e.g. Node-RED reconnecting after a restart): replan at once."""
        new = event.data.get("new_state")
        if new is None or new.state in ("unknown", "unavailable"):
            return
        # only when a plan failed for want of the room temperature: during the start-up wait the plan follows its own
        # timer. Before 0.26 every room change without a plan queued a replan: a restart (12 min without a plan, the
        # room average changing every few seconds) queued dozens, which then ran back to back for hours (3-4 Dec)
        if "room temperature unavailable" in (self.plan_message or ""):
            self.hass.async_create_task(self.planner.async_replan())

    @callback
    def _on_error(self, event) -> None:
        if self.errors.read():
            self._notify()

    def start(self) -> None:
        self._started = _time.time()
        ids = [self.sources.get(k) for k in (SRC_FREQ, SRC_OUTLET, SRC_HEAT, SRC_DEFROST, SRC_INLET, SRC_PUMP, SRC_ELEC,
                                             SRC_VALVE, SRC_PIPE, SRC_OUT_HP)]
        ids = [i for i in ids if i]
        if ids:
            self._unsubs.append(async_track_state_change_event(self.hass, ids, self.live.update_target))
        if self.sources.get(SRC_ERROR):                  # heat-pump errors: at once (heatpump/errors.py)
            self._unsubs.append(async_track_state_change_event(self.hass, [self.sources[SRC_ERROR]], self._on_error))
            self.errors.read()
        if self.sources.get(SRC_ROOM):                   # replan as soon as the room temperature is back
            self._unsubs.append(async_track_state_change_event(self.hass, [self.sources[SRC_ROOM]], self._on_room))
        self._unsubs.append(async_track_time_change(self.hass, self._tick,
                                                    minute=list(range(TICK_MIN - 1, 60, TICK_MIN)),
                                                    second=TICK_SECOND))
        self._unsubs.append(async_track_time_change(self.hass, self.planner._on_quarter, minute=[0, 15, 30, 45],
                                                    second=0))
        self._unsubs.append(async_track_time_change(self.hass, self._nightly_fit, hour=FIT_NIGHTLY_AT[0],
                                                    minute=FIT_NIGHTLY_AT[1], second=FIT_NIGHTLY_AT[2]))
        self._unsubs.append(async_call_later(self.hass, FIRST_RUN_S, self._first))
        # the alternative sensor's fail-safe: off when Home Assistant stops, and now if HeishaOpt left it on
        from homeassistant.const import EVENT_HOMEASSISTANT_STOP

        async def _on_stop(_event) -> None:
            await self.heishamon.async_alt_failsafe("Home Assistant stops")
        self._unsubs.append(self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _on_stop))
        if self.alt_on_by_us:
            self.hass.async_create_task(self.heishamon.async_alt_failsafe("start-up: left on by HeishaOpt"))
        self.hass.async_create_task(self.model_bytes.async_start(self.sources.get(SRC_MODEL), self._unsubs))
        self.rules.start(self._unsubs)               # HeishaMon's rules: out of date, conflicts (read-only)
        # the defrost guard: after the start (boost on) and daily
        self.defrost_guard.guard_start()
        self.hass.async_create_task(self.unit_live.async_load_unit())   # the heat pump's numbers

    def _write_log_stored(self) -> list:
        self.write_log.prune(_time.time())
        return self.write_log.to_list()

    def write_log_save(self) -> None:
        """The write log into its store, at most every WRITE_LOG_SAVE_S (and when HeishaOpt stops)."""
        self._wlog_store.async_delay_save(self._write_log_stored, WRITE_LOG_SAVE_S)

    @callback
    def stop(self) -> None:
        for u in self._unsubs:
            u()
        self._unsubs.clear()
        if self.planner._replan_timer:
            self.planner._replan_timer()
        self.planner.process.stop()
        if self.live._pulse_timer:
            self.live._pulse_timer()
            self.live._pulse_timer = None
        if self.live._aim_timer:
            self.live._aim_timer()
            self.live._aim_timer = None
        hd = getattr(self.hass, "data", None)
        if isinstance(hd, dict):
            hd.setdefault(_HANDOFF, {})[self._entry_id] = self.steer.to_dict()
        self.write_log.add(_time.time(), "stop", "HeishaOpt stopped (a reload, Reconfigure or Home Assistant stopping)")
        self.hass.async_create_task(self._wlog_store.async_save(self._write_log_stored()))

    async def _first(self, _now=None) -> None:
        if await self.local_fit.async_reuse_fit():     # a recent fit on the same inputs: no new one (#80)
            await self.planner.async_replan()
            await room_sensor.async_check(self)
            return
        if self.planner.plan is None or self.planner.plan_restored:
            self.plan_message = (self._restored_note() + "start-up: fitting the models (1-3 min), then the first "
                                 "new plan" if self.planner.plan_restored
                                 else "start-up: fitting the models (1-3 min), then the first plan")
            self._notify()
        await self.local_fit.async_fit(apply=False)
        await self.planner.async_replan()
        await room_sensor.async_check(self)

    async def _nightly_fit(self, _now=None) -> None:
        """The daily fit (applied when *Apply fit automatically* is on and it learned a house, then a new plan)."""
        await self.local_fit.async_fit(apply=None)
        await room_sensor.async_check(self)

    def water_off(self, now: float | None = None) -> float:
        """K to subtract from an inlet/outlet reading for the models (the sensors' absolute offset,
        measured_history.WaterCal); 0 with *Correct the water temperatures* off or no estimate. The steering keeps the
        heat pump's own readings. With a heat meter: HeishaMon's outlet − the meter's, learned from the two in parallel
        (heat_meter.MeterOffset; the meter is the truth, the heat pump controls on its raw sensors), until learned the
        correction above. THE conversion between the models' water (true) and the heat pump's raw scale, both ways."""
        if self.meter_on and self.meter_offset.offset is not None:
            return self.meter_offset.offset
        if not self.settings.get("correct_water_temps"):
            return 0.0
        return self.watercal.offset(_time.time() if now is None else now)

    def correct_history(self, rows: list[dict], house_since: float | None = None) -> dict:
        """The one correction of history rows (measured_history.correct_history_rows): the flow sensor's zero on the
        flow and the flow-based heat, the water sensors' offset of each row's day on outlet, inlet and lowest outlet
        (with *Correct the water temperatures* on)."""
        self.liquid.rescale_rows(rows)             # the own house heat recorded with another liquid factor
        # the meter's rows first
        n_meter = heat_meter.correct_meter_rows(rows, self.meter_house_since(house_since)) if self.meter_on else 0
        return {**correct_history_rows(rows, self.flow_zero, self.water_correction(), house_since=house_since),
                "meter": n_meter}

    def meter_house_since(self, house_since: float | None) -> float | None:
        """From when the own house heat is the meter's: before the meter was added it came from HeishaMon's sensors
        (Dylantje, 24 Dec 2026: 26 % below the meter), so there the meter's own history goes first."""
        if house_since is None or self.meter_since is None:
            return house_since
        return max(house_since, self.meter_since)

    def water_correction(self):
        """The WaterCal to correct history rows with, or None (*Correct the water temperatures* off, or not
        estimated)."""
        return self.watercal if self.settings.get("correct_water_temps") and self.watercal.days else None

    def flow_lpm(self, now: float | None = None) -> float | None:
        """The pump flow now, corrected for the flow sensor's zero offset (measured_history.FlowZero): the flow every
        model and the pump steering use; with a heat meter its flow (l/min), HeishaMon's while the meter has none."""
        if self.meter_on:
            m = self.meter_lpm()
            if m is not None:
                return m
        return self.flow_zero.corrected(now if now is not None else _time.time(),
                                        _float(self.hass, self.sources.get(SRC_PUMP)))

    def meter_lpm(self) -> float | None:
        """The heat meter's flow now in l/min (its unit converted), None without one or a unit that is not a flow."""
        st = self.hass.states.get(self.sources.get(heat_meter.SRC_M_FLOW) or "")
        if st is None:
            return None
        return heat_meter.to_lpm(_float(self.hass, st.entity_id), st.attributes.get("unit_of_measurement"))

    def _restored_note(self) -> str:
        return (f"restored plan from {dt_util.as_local(self.planner.plan_at):%H:%M} in use; "
                if self.planner.plan_restored and self.planner.plan_at else "")

    def _stored(self) -> dict:
        return {"dt_offset": self.dt_offset.offset, "dt_offset_hours": self.dt_offset.hours, "dt_offset_turning": True,
                "bias": {"kw": self.observer.bias_kw, "history": self.observer.history, "ts": _time.time()},
                **self.steer.to_dict(),
                "t_mass": list(self.t_mass) if self.t_mass else None, "pump": self.pump._pump_stored(),
                "drop": [self.live.drop, self.live._drop_ts], "water": [self.live.water_x, self.live._water_ts],
                "pmin_kw": self.plimit.pmin_kw,
                "heater_outdoor_user": self.live.heater_outdoor_user,
                "flow_zero": [list(e) for e in self.flow_zero.events[-CFG["flow_zero"]["max_events"]:]],
                "flow_corr_since": self.flow_corr_since, "liquid": self.liquid.to_dict(),
                "watercal": [list(d) for d in self.watercal.days[-60:]], "heat_counters": self.heat_counters.to_list(),
                "water_loop": self.local_fit.water_loop, "unit": self.unit_live.unit_stored(),
                "tank": self.local_fit.tank.to_dict() if self.local_fit.tank else None,
                "hplink": self.heishamon.to_dict(), "dhw_only": self.live.park.to_dict(),
                "other_heat": self.other_heat.to_dict(),
                "learned": {k: self.settings[k] for k in LEARNED_KEYS if k in self.settings},
                "errors": self.errors.to_dict(), "alt_offset": self.alt_offset.to_dict(),
                "untested_ack": sorted(self.frequency_report.untested_ack or ()), "no_net_ack": self.rules.no_net_ack,
                "first_start": self.first_start, "fit_applied_at": self.local_fit.fit_applied_at,
                "meter_offset": self.meter_offset.to_list(),
                "meter_since": [self.meter_since, heat_meter.sensors(self.entry.options)] if self.meter_on else None}

    def learned_load(self, stored: dict | None) -> None:
        """The learned model values (p_*) from the store; before step 8 they were number entities: their old values
        (settings_migrate.migrate) are used once."""
        src = stored if isinstance(stored, dict) and stored else self.learned_migrated
        src = {LEARNED_RENAMED.get(k, k): v for k, v in (src or {}).items()}      # names from before 11 Dec 2026
        slow = src.pop("p_sun_heat_gain_slow", None)      # the delayed half had its own value until 26 Dec 2026
        if isinstance(slow, (int, float)) and isinstance(src.get("p_sun_heat_gain"), (int, float)):
            src["p_sun_heat_gain"] = max(0.0, 0.5 * (src["p_sun_heat_gain"] + slow))
        for k, v in src.items():
            v = coerce(k, v) if k in LEARNED_KEYS else None
            if v is not None:
                self.settings[k] = v

    async def async_set_learned(self, values: dict) -> list[str]:
        """A manual override of learned values (the panel's Settings → Learned values): set, stored at once, and a new
        plan. The keys changed."""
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
                self.hass.async_create_task(self.planner.async_replan())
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
            self.write_log.load(await self._wlog_store.async_load(), _time.time())
        except Exception as err:  # noqa: BLE001 - only the diagnostics' history of writes is lost
            _LOGGER.warning("The write log could not be loaded: %s", err)
        self.write_log.add(_time.time(), "start", "HeishaOpt started (a start, reload or Reconfigure)")
        try:
            self.wx_hist.load(await self._wx_store.async_load())
        except Exception as err:  # noqa: BLE001 - rebuilt from Open-Meteo's past days
            _LOGGER.warning("Weather history could not be loaded: %s", err)
        try:
            self.forecast.om_load(await self._om_store.async_load())
        except Exception as err:  # noqa: BLE001 - fetched again at the next plan
            _LOGGER.warning("Last weather forecast could not be loaded: %s", err)
        data = await self._store.async_load() or {}
        self.learned_load(data.get("learned"))
        self.frequency_report.untested_ack = {c for c in data.get("untested_ack") or [] if isinstance(c, str)}
        self.rules.no_net_ack = data.get("no_net_ack") is True
        # the first days (ha/panel.py first_days_notice): a store without the mark is an install from before it, which
        # is past its first days; a new install starts the clock now
        v, fa = data.get("first_start"), data.get("fit_applied_at")
        self.first_start = float(v) if isinstance(v, (int, float)) else (0.0 if data else _time.time())
        self.local_fit.fit_applied_at = (float(fa) if isinstance(fa, (int, float))
                                         else (0.0 if data and v is None else None))
        self.errors.load(data.get("errors"))
        self.alt_offset.load(data.get("alt_offset"))
        if data.get("dt_offset_turning"):          # else perhaps from a pump standing still (#124): learn again
            self.dt_offset.offset = float(data.get("dt_offset", 0.0))
            self.dt_offset.hours = float(data.get("dt_offset_hours", 0.0))
        self.pump._pump_load(data.get("pump"))
        self.heishamon.load(data.get("hplink"))
        self.live.park.load(data.get("dhw_only"))
        self.other_heat.load(data.get("other_heat"))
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
        # (the old "refrigerant" and "series" fits are dropped)
        self.unit_live.unit_load(data.get("unit") or data.get("unit_factors"))
        wl = data.get("water_loop", data.get("hydraulic"))   # stored as "hydraulic" before 0.28
        if isinstance(wl, dict):
            self.local_fit.water_loop = wl
        self.local_fit.tank = TankModel.from_dict(data.get("tank"))
        self.meter_offset.load(data.get("meter_offset"))
        self.meter_since = heat_meter.since(data.get("meter_since"), self.entry.options,
                                            _time.time()) if self.meter_on else None
        self.liquid.load(data.get("liquid"))
        v = data.get("flow_corr_since")
        self.flow_corr_since = float(v) if isinstance(v, (int, float)) else _time.time()
        v = data.get("heater_outdoor_user")
        self.live.heater_outdoor_user = float(v) if isinstance(v, (int, float)) else None
        try:
            dv, dts = data.get("drop") or (0.0, None)
            if dts is not None and _time.time() - float(dts) < DROP_KEEP_H * HOUR_S:
                self.live.drop = min(0.0, float(dv))
        except (TypeError, ValueError):
            pass
        # the heat in the water and the floor: one reading does not show a floor's
        try:
            wx, wts = data.get("water") or (None, None)
            if wx is not None and wts is not None and 0 <= _time.time() - float(wts) < MASS_INIT_H * 3600:
                self.live.water_x, self.live._water_ts = max(0.0, float(wx)), float(wts)
        except (TypeError, ValueError):
            pass
        hd = getattr(self.hass, "data", None)
        hand = hd.get(_HANDOFF, {}).pop(self._entry_id, None) if isinstance(hd, dict) else None
        if self.steer.load({**data, **hand} if isinstance(hand, dict) else data, _time.time()):
            _LOGGER.info("Check clock restored (confirmed %.0f min ago)",
                         (_time.time() - self.steer.clock.confirmed) / 60)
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
        return {"plan": vars(self.planner.plan) if self.planner.plan else None,      # no copy: nothing changes it later
                "plan_at": self.planner.plan_at.isoformat() if self.planner.plan_at else None}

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
            dt = plan.steps[1]["ts"] - plan.steps[0]["ts"] if len(plan.steps) > 1 else PLAN_STEP_S
            # it covers now, or starts within a step (a plan made just before its quarter hour)
            if not (plan.steps[0]["ts"] <= now + dt and now < plan.steps[-1]["ts"] + dt):
                return
            self.planner.plan, self.planner.plan_at, self.planner.plan_restored = plan, at, True
            self.plan_message = f"restored plan from {dt_util.as_local(at):%H:%M}, in use until the first new plan"
            _LOGGER.info("Plan from %s restored (%.0f min old): it steers until the first new plan", at, age_min)
        except Exception as err:  # noqa: BLE001 - a broken store only means waiting for the first plan as before
            _LOGGER.warning("The stored plan could not be restored: %s", err)

    def save_soon(self) -> None:
        """A part's state changed that must survive a restart: written to the store within a second."""
        self._store.async_delay_save(self._stored, 1.0)

    async def _tick(self, _now=None) -> None:
        self._record_history()
        self.planner.update_mass(_float(self.hass, self.sources.get(SRC_ROOM)))
        self.refresh_sources()
        self.heishamon.tick(_time.time())
        self.errors.touch(_time.time())
        self._store.async_delay_save(self._stored, STORE_SAVE_S)
        local = dt_util.now()
        last = max(self.local_fit.fit_at.timestamp() if self.local_fit.fit_at else 0.0, self.local_fit._fit_tried)
        if self.local_fit._fit_tried and _time.time() - last > FIT_FALLBACK_H * 3600:
            _LOGGER.info("No fit for %d h: fitting now", FIT_FALLBACK_H)
            await self.local_fit.async_fit(apply=None)
        if self.settings["mode"] != "off" and self.planner._replan_due(local):
            await self.planner.async_replan()
        else:
            self.live.update_target()
