"""Live control: each heat-pump reading is measured (heat power, measured COP, the alternative-sensor state, the
histories, starts and defrosts), the water target is decided from the plan step, and the heat pump is steered (mode on)
or what would be sent is recorded (shadow). A part of WpoCoordinator (coordinator.py, part.py)."""
from __future__ import annotations

from dataclasses import dataclass
import logging
import math
import time as _time

from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from ..models.capacity import ALT_HOLD_S, alt_need, alt_reading, freq_limit
from .check_control import AFTER_S, LATEST_S, LEAD_S
from ..config import CFG
from ..history import heat_meter
from ..const import (SRC_ALT, SRC_DEFROST, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_INLET, SRC_OUT_HP, SRC_OUTDOOR, SRC_OUTLET,
                    SRC_BOILER_ACTIVE, SRC_HEATER_CAP, SRC_HEATER_ON, SRC_HEATER_POWER, SRC_HEATER_OUTDOOR,
                     SRC_HEATER_SET, SRC_HP_SWITCH, SRC_PUMP_SPEED, SRC_PUMP, SRC_PUMP_DUTY,
                    SRC_ROOM, SRC_TANK_DELTA, SRC_TANK_RUN_MODE, SRC_TANK_TARGET, SRC_TANK_TEMP, SRC_TARGET_SET,
                     SRC_VALVE,
                    SRC_FORCE_DHW, SRC_LIQUID, SRC_OPERATING_MODE, SRC_STERILIZE)
from .controller import ControlSettings, Controller, Now, Want, zone1_mode, zone1_sensor
from .tank_control import (CALM_WAIT_S as TANK_CALM_WAIT_S, START_WAIT_S as TANK_START_WAIT_S, TankNow, TankSteer,
                           mode_has_dhw)
from ..models.defrost import OFFSET_MIN_H, heat_power_kw
from .heating_run import HeatingRun
from .frequency_control import EARLY_MAX_S, MOVE_KINDS, early_lead_s
from .heater_control import (BOOST_K as HEATER_BOOST_K, DEFAULT_KW as HEATER_DEFAULT_KW, OUTDOOR_FREE_C,
                             OUTDOOR_FREE_TOL_K)
from ..history.recorder import source_kind
from ..models.house_model import (NoUnit, drop_step, emit, heat_at, hz_at, local_air, unit_air, water_reading,
                                  water_step, water_track)
from ..models.power_units import EnergyRate
from .water_target import DIRECT_MIN_C, Decision, Live, TargetSettings, as_sent, decide
from ..ha.states import RUNNING_HZ, _float, _is_unknown, _running
from ..models.fit import BOILER_ACTIVE_MIN
from .dhw_only import DHW_ONLY, MIN_LEFT_S, ModePark, ParkNow, mode_number, mode_option
from .pump_live import HP_NO_PLAN_GRACE_S, HP_ON_LEAD_S, WATER_PUMP_MIN
from ..models.rounding import rnd
from ..models.units import HOUR_S
from ..part import Part

# the parts of the coordinator log under its name, as before the split into modules
_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
_LIVE = CFG["live"]
# a heater meter (or the total, compressor still) below this: the heater is not running
HEATER_ON_KW = _LIVE["heater_on_kw"]
# hold the water target this long at most while zone 1's sensor setting is not read yet after a start
Z1_WAIT_S = _LIVE["z1_wait_s"]
# learn the check clock from steps this long after a start (a defrost's restart included)
CLOCK_SETTLE_MIN = _LIVE["clock_settle_min"]
STARTED_RUNNING_S = _LIVE["started_running_s"]  # already running within this of the integration start: steady too
# after the integration start: a missing frequency leaves the target alone
START_WAIT_S = _LIVE["start_wait_s"]
COP_WINDOW_S = _LIVE["cop_window_s"]        # measured COP over this long ...
COP_MIN_SAMPLES = _LIVE["cop_min_samples"]  # ... from this many readings ...
COP_MIN_SPAN_S = _LIVE["cop_min_span_s"]    # ... covering this long ...
COP_MIN_ELEC_KW = _LIVE["cop_min_elec_kw"]  # ... with a mean electricity above this
COP_MAX = _LIVE["cop_max"]
DROP_KEEP_H = CFG["house"]["off_drop_keep_h"]   # after a restart the room's stored drop holds this long ...
WATER_KEEP_H = CFG["house"]["mass_init_h"]      # ... and the heat in the water and the floor this long
DROP_OFF_KW = CFG["fit"]["heating_kw"]
DROP_OFF_MIN = CFG["house"]["off_drop_live_min"]  # ... once it lasted this long (minutes: a defrost does not count)


@dataclass
class Measured:
    """What _measure read, for the decision and target_info."""
    now: float
    freq: float | None
    running: bool
    unsafe: bool                   # defrosting, or the defrost state unknown
    reading: float | None          # the heat pump's outdoor reading
    since: float | None            # minutes since the compressor started


@dataclass
class Decided:
    """What _decide decided and used, for target_info."""
    ts: TargetSettings
    live: Live
    d: Decision
    step: dict | None
    hz1: float | None
    hz30: float | None
    hz_want: float | None
    hz_cap: float | None
    by_freq: bool
    test: bool
    test_hz: float
    qmn: float


class LiveControl(Part):
    def __init__(self, coord) -> None:
        super().__init__(coord)
        self._start_ts: float | None = None
        self._was_running = False
        self.heating = HeatingRun()              # for the min on and min off time
        self._pulse_timer = None
        self._pulse_at: float | None = None
        self._aim_timer = None
        self._aim_at: float | None = None
        self.target_info: dict = {}
        # the drop of the room reading after the heat stops (model.drop_step)
        self.drop = 0.0
        self.water_x: float | None = None           # the heating water's excess over the room (model.water_step)
        self._water_ts: float | None = None
        self._lpm_heating: float | None = None      # pump flow last measured while heating (pumping.loop_dt_table)
        self._drop_ts: float | None = None
        self._off_since: float | None = None
        self.alt_want: bool | None = None
        self.alt_needs: list = []
        self.alt_reported: str | None = None        # what the switch (HeishaMon) reports
        self.controller = Controller()
        # commands of the last decision (sent in mode on, else would-send)
        self.control_last: list = []
        self._was_live = False
        self._buffer_used = 0.0               # the buffer delta the water target was last sent with
        # kW Heat power: all into the water incl. the tank, flow × ΔT corrected; < 0 in a defrost
        self.heat_power: float | None = None
        # kW House heat power: into the house only (0 while heating the tank)
        self.house_heat_power: float | None = None
        self.hot_water_heat_power: float | None = None   # kW Hot water heat power: into the tank only
        # the corrected water now: flow / inlet (°C), lpm (measured_history)
        self.water_corrected: dict = {}
        self.outdoor_air: dict = {}                    # the air at the outdoor unit now (live.outdoor_air_now)
        # measured: heat power / electricity over 15 min (space heating only)
        self.cop_now: float | None = None
        self.elec_now: float | None = None             # kW electricity now (the power source)
        # the backup heater now: (kW, how) (heatpump/live.py _heater_power)
        self.heater_now: tuple = (0.0, None)
        self.hz_power: float | None = None             # ... and above it a frequency limit now (live._decide)
        # Heater on outdoor temp to set (20 while steered, yours after)
        self.heater_outdoor_want: float | None = None
        # your own Heater on outdoor temp, put back when steering stops
        self.heater_outdoor_user: float | None = None
        self._cop_win: list[tuple[float, float, float]] = []
        self.dhw_now = False
        # °C the tank now (HeishaMon TOP10; None without a tank source)
        self.tank_temp: float | None = None
        self.tank_target: float | None = None        # °C the Tank target now (TOP9 / SET11)
        self.tank_delta: float | None = None         # K the reheat delta now (TOP22)
        self.park = ModePark()                      # DHW only between runs (heatpump/dhw_only.py)
        # Plan hot water: the Tank target and Force DHW (ADR-0012 stage 4)
        self.tank_steer = TankSteer()
        self.tank_run_mode: str | None = None        # the run mode's state now (TOP145 / TOP140), read only

    def stored(self) -> dict:
        """What must survive a restart (the coordinator's store, among its other keys)."""
        return {"drop": [self.drop, self._drop_ts], "water": [self.water_x, self._water_ts],
                "heater_outdoor_user": self.heater_outdoor_user, "dhw_only": self.park.to_dict()}

    def load(self, data: dict) -> None:
        """The store read back (stored())."""
        self.park.load(data.get("dhw_only"))
        v = data.get("heater_outdoor_user")
        self.heater_outdoor_user = float(v) if isinstance(v, (int, float)) else None
        try:
            dv, dts = data.get("drop") or (0.0, None)
            if dts is not None and _time.time() - float(dts) < DROP_KEEP_H * HOUR_S:
                self.drop = min(0.0, float(dv))
        except (TypeError, ValueError):
            pass
        # the heat in the water and the floor: one reading does not show a floor's
        try:
            wx, wts = data.get("water") or (None, None)
            if wx is not None and wts is not None and 0 <= _time.time() - float(wts) < WATER_KEEP_H * HOUR_S:
                self.water_x, self._water_ts = max(0.0, float(wx)), float(wts)
        except (TypeError, ValueError):
            pass

    def close(self) -> None:
        """No timer left behind."""
        for timer in (self._pulse_timer, self._aim_timer):
            if timer:
                timer()
        self._pulse_timer = self._aim_timer = None

    @callback
    def update_target(self, _event=None) -> None:
        """Recompute the water target from the current plan step and the live heat pump state."""
        m = self._measure()
        if getattr(self.coord.local_fit.params(), "unit", None) is None:
            # just after a start (or a Model without a fitted model): no decision and no command until it is
            # loaded; the measuring above goes on
            self.target_info = {**self.target_info, "waiting": "the fitted model is not loaded"}
            self.coord._notify()
            return
        self.target_info.pop("waiting", None)
        x = self._decide(m)
        self.target_info = self._target_attrs(m, x)
        self.coord._notify()

    def _measure(self) -> Measured:
        """Read the heat pump: heat power, measured COP, the alternative-sensor state, the histories,
        and the start and defrost tracking."""
        src, hass = self.coord.sources, self.hass
        freq = _float(hass, src.get(SRC_FREQ))
        heat = self._kw(SRC_HEAT)
        running = _running(freq, heat)
        if freq is None and heat is None:          # no reading (HeishaMon reconnecting, HA starting): the compressor's
            running = self._was_running            # state is unknown, not a stop or a start (4 Dec 11:00:49)
        now = _time.time()
        pump_raw, t_o, t_i = (_float(hass, src.get(SRC_PUMP)), _float(hass, src.get(SRC_OUTLET)),
                              _float(hass, src.get(SRC_INLET)))
        # the sensor's zero at pump stops
        rpm = _float(hass, src.get(SRC_PUMP_SPEED))
        self.coord.flow_zero.sample(now, pump_raw, rpm, freq)
        # every model uses the corrected flow (measured_history.FlowZero)
        pump = self.coord.flow_zero.corrected(now, pump_raw)
        dstate = self._defrost_state()          # True / False / None (source set, state unknown)
        dfr = dstate is True
        unsafe = dstate is not False            # defrosting or unknown: no learning, the target is left alone
        lq = hass.states.get(src.get(SRC_LIQUID) or "")   # water or glycol (HeishaMon TOP107): the factor on flow × ΔT
        self.coord.liquid.apply(now, self.coord.settings.get("glycol_pct"), lq.state if lq is not None else None)
        self.coord.dt_offset.sample(now, pump, t_o, t_i, running, unsafe, rpm)
        total = heat_power_kw(pump, t_o, t_i,
                              self.coord.dt_offset.offset if self.coord.dt_offset.hours >= OFFSET_MIN_H else 0.0)
        meter = self._meter(now, t_o, unsafe) if self.coord.meter_on else None
        # a heat meter: its flow, water and heat are the truth (history/heat_meter.py)
        if meter is not None:
            pump = meter["lpm"] if meter["lpm"] is not None else pump
            total = meter["heat"] if meter["heat"] is not None else total
        vst = hass.states.get(src.get(SRC_VALVE) or "")
        self.dhw_now = vst is not None and str(vst.state).lower() in ("tank", "dhw tank")   # HeishaMon / PanaProxy
        # the tank (ADR-0012): shown on the panel; None without the sources
        self.tank_temp, self.tank_target = _float(hass, src.get(SRC_TANK_TEMP)), _float(hass, src.get(SRC_TANK_TARGET))
        self.tank_delta = _float(hass, src.get(SRC_TANK_DELTA))      # the reheat delta (TOP22; HeishaMon: negative)
        mst = hass.states.get(src.get(SRC_TANK_RUN_MODE) or "")   # read only (ADR-0012 decision 10)
        self.tank_run_mode = None if mst is None or _is_unknown(mst) else str(mst.state)
        ast = hass.states.get((self.coord._sources or {}).get(SRC_ALT) or "")
        self.alt_reported = ("on" if str(ast.state).lower() == "on"
                             else "off") if ast is not None and ast.state not in (
            "unknown", "unavailable") else None
        reading = _float(hass, src.get(SRC_OUT_HP))
        om = self.coord.forecast.om_now(now) if hasattr(self.coord.forecast, "om_now") else None
        real, irr_now, wind_now = self.air_base(om)
        # also with the boost off: whether the sensor reads with an offset
        if (self.coord._sources or {}).get(SRC_ALT):
            # the two readings expected (fitted, sun and wind)
            p, boost = self.coord.local_fit.params(), self.alt_boost()
            self.coord.alt.update(reading, real, {"off": local_air(p, irr_now, wind_now),
                                            "on": None if not boost else self.alt_expect(real) - real
                                                  if real is not None else 0.0},
                            self.alt_top108() or self.alt_reported, now=now, trusted=self.alt_top108() is not None)
            # the reading with the sensor on, learned
            self.coord.alt_offset.sample(now, self.coord.alt.state, reading, real)
            if self.alt_boost() and not boost:         # an offset is seen: from now on the boost needs its guard
                self.coord.defrost_guard.guard_settings_changed()
        self.outdoor_air = self.outdoor_air_now(om)
        self.heat_power = total                    # Heat power: all heat into the water, the tank included (signed)
        self.house_heat_power = None if total is None else (0.0 if self.dhw_now else total)      # into the house
        self.hot_water_heat_power = None if total is None else (total if self.dhw_now else 0.0)  # into the tank
        # heat into the house for the live models: calculated (flow × ΔT: negative while defrosting, 0 while
        # heating the tank); HeishaMon's heat sensor only without pump flow, outlet or inlet (it reports the
        # defrost's reversed run as positive heat)
        house_heat = self.house_heat_power if self.house_heat_power is not None else heat
        bn = self.coord.planner.boiler_now()
        all_heat = house_heat                      # into the house from both sources (the boiler's is not
        if bn and bn["on"] and all_heat is not None:   # measured: its planned heat)
            all_heat += bn["heat_kw"]
        bact = _float(hass, src.get(SRC_BOILER_ACTIVE))
        if bact is not None and bact > BOILER_ACTIVE_MIN and not (bn and bn["on"]):
            all_heat = None                        # the boiler heats unplanned (its own thermostat): heat unknown
        self._track_drop(now, all_heat)
        # into the heating water: without the heat of a room source (pellet stove, airco), which goes into the room
        room_src = bn["heat_kw"] if bn and bn["on"] and bn.get("room") else 0.0
        water_heat = None if all_heat is None else all_heat - room_src
        # the models take the water corrected for the sensors' offset
        wo = self.coord.water_off(now)
        self.water_corrected = {"flow": None if t_o is None else t_o - wo, "inlet": None if t_i is None else t_i - wo,
                                "lpm": pump, "water_offset_k": wo,
                                "flow_zero_lpm": rnd(self.coord.flow_zero.offset(now), "flow_lpm"),
                                "flow_factor": self.coord.flow_zero.gain}
        if meter is not None:                   # the meter's water as measured; water_offset_k: HeishaMon − the meter
            self.water_corrected.update({"flow": meter["outlet"], "inlet": meter["inlet"], "source": "heat meter",
                                         "flow_zero_lpm": None, "flow_factor": None})
        wc = self.water_corrected
        # incl. the tank; < 0: cooling or a defrost
        self.coord.heat_counters.sample(now, total, running, dfr, self.dhw_now)
        self._track_water(now, water_heat, pump, wc["flow"], wc["inlet"], unsafe,
                          _float(hass, src.get(SRC_ROOM)))
        # the Other heat sources' heat into the room (history/other_heat_live.py): with the heat pump's into the bias
        # observer and the room filter, so the bias does not learn it (the plan has it in its steps); unknown while on:
        # a gap
        # outdoor: Open-Meteo now (air_base)
        oh = self.coord.other_heat.sample(now, real, _float(self.hass, src.get(SRC_ROOM)))
        p = self.coord.local_fit.params()
        # into the room: what the water and the floor give off, as in the fit and the plan (radiators within the hour, a
        # heavy floor hours later)
        if all_heat is not None and self.water_x is not None:
            all_heat += emit(p, self.water_x) - water_heat
        room_heat = None if all_heat is None or oh is None else all_heat + oh
        self.coord.observer.sample(now, room_heat, real)
        self.coord.room_filter.sample(now, room_heat, real)
        elec = self._kw(SRC_ELEC)
        self.elec_now = elec
        # 0 W while running: the panel's banner; not while heating the tank: the source may be the heating's own
        # consumption (TOP15), which then rightly reads 0 (#91)
        self.coord.elec_check.sample(now, running and not dfr and not self.dhw_now, elec)
        self.heater_now = self._heater_power(running, elec)
        hk, how = self.heater_now
        # the heat pump's own electricity: without the heater's (measured by its meter); estimated only: unknown while
        # it runs
        elec_hp = (None if elec is None else max(0.0, elec - hk)) if how == "meter" else (None if hk else elec)
        # the fitted model against the measurements (heatpump/unit_live.py)
        self.coord.unit_live.unit_track(now, running, elec_hp, self.heat_power)
        self.cop_now = self._cop(now, total, elec, heater=bool(hk) and how != "meter",
                                 heater_kw=hk if how == "meter" else 0.0,
                                 running=running)
        if running and not self._was_running:
            self._start_ts = now
            self.coord.steer.clock.run(now)
        if not running:
            if self._was_running:
                self.coord.steer.clock.run(None)
            self._start_ts = None
        self._was_running = running
        self.heating.sample(now, running, self.dhw_now, self.coord.planner.step_at(now))
        self.coord.check_availability()
        since = (now - self._start_ts) / 60 if self._start_ts else None
        return Measured(now=now, freq=freq, running=running, unsafe=unsafe, reading=reading,
                        since=since)

    def _decide(self, m: Measured) -> Decided:
        """The frequency estimate, the plan step (or, early, the next one), test mode, the decision with its moves,
        pulses, and steering (_control)."""
        src, hass = self.coord.sources, self.hass
        now, freq, running, unsafe, since = m.now, m.freq, m.running, m.unsafe, m.since
        reading = m.reading
        ts = self.coord.planner.target_settings()
        mf_now = self.coord.planner._min_freq()
        cap_now = freq_limit(self.coord.local_fit.freq_steps(), reading) if reading is not None else None
        by_freq = ts.control == "frequency"
        fst = hass.states.get(src.get(SRC_FREQ) or "")
        lc = getattr(fst, "last_changed", None)
        # steady running: CLOCK_SETTLE_MIN after a start (the heat pump's own ramp is over within ~2-4 min), or already
        # running when the integration started. A defrost stops the compressor twice, so its restart counts as a start
        # too (~110 s before the defrost flag goes off).
        steady_run = since is not None and (since >= CLOCK_SETTLE_MIN
                                            or (self._start_ts or 0) - self.coord._started < STARTED_RUNNING_S)
        hz1, hz30 = self.coord.steer.estimate(
            now, freq, running, steady_run and not unsafe and not self.dhw_now,
            lc.timestamp() if lc is not None else now, self._target_followed(),
            _float(hass, src.get(SRC_OUTLET)), mf_now, cap_now)
        step = self.coord.planner.current_step()
        self._learn_power(now, step, freq, hz1, running, unsafe, since)
        early, step, hz_want = self._want_now(now, ts, running, step, hz1)
        test = self.coord.test_mode._test_check(now, running, step)
        test_hz = float(self.settings.get("test_freq") or 0.0) if test and ts.control == "frequency" else 0.0
        if test:                                      # test mode: the plan is ignored
            early = None
        if test_hz > 0 and step is not None and (step.get("q_set") or 0) > 0:
            # test mode with a test frequency: frequency control steers to it (the plan's heat is ignored)
            step = {**step, "mode": "normal"}
            hz_want = test_hz
        hz_cap, hz_want = self._power_cap(step, test, running, hz1, mf_now, cap_now, hz_want, ts)
        o_now = _float(hass, src.get(SRC_OUTLET))
        o_lo, o_hi, o_rate = self.coord.steer.outlet_window(now, o_now)
        live = Live(outlet=o_now, running=running, freq=hz1, min_freq=self.coord.planner._min_freq(),
                    defrost=unsafe,                                    # unknown → leave the target alone
                    current=self._target_followed(), deep_ok=self.coord.steer.pulse.ok(now, ts),
                    hz_want=hz_want, hz_cap=hz_cap, prev_kind=self.coord.steer.kind,
                    sent=self.coord.steer.target_now,
                    clock=self.coord.steer.clock, now=now, outlet_lo=o_lo, outlet_hi=o_hi,
                    since=since, outlet_rate=o_rate, ramp_done=self.coord.steer.ramp_done,
                    fresh=now - getattr(self.coord, "_started", 0.0) < START_WAIT_S)
        self.coord.steer.ramp(live, running)
        qmn = self.coord.planner._qmin_now(step)
        dstep = step
        if self.coord.pump.cal_hold() and not test:
            # a pump calibration (the owner's press): the compressor is held off until it is done (about 15 minutes,
            # #72); the plan step itself stays for the rest (the second heat source, the heater, the pump)
            dstep = {**(step or {}), "q_set": 0.0, "mode": "off", "guard": "pump calibration"}
        d = decide(as_sent(dstep, self.coord.water_off(now)), qmn, live, ts)
        if dstep is not step:
            d = Decision(d.value, f"pump calibration: {d.reason}", d.kind, d.level)
        elif step is not None and step.get("guard") and not test:
            d = Decision(d.value, f"{step['guard']}: {d.reason}", d.kind, d.level)
        if test_hz > 0:
            d = Decision(d.value, f"test {test_hz:.0f} Hz: {d.reason}", d.kind, d.level)
        elif test:
            d = self.coord.test_mode._test_decision(d, live, ts)
        value, reason = d.value, d.reason
        if (self.coord.heater.want and not self._heater_on() and running and not unsafe and not test
            and value is not None
                and o_now is not None and self.settings.get("control_heater")):
            boost = min(float(ts.t_high), float(math.ceil(o_now + HEATER_BOOST_K)))
            if boost > value:                          # past the heat pump's heater start delta (it is at full output)
                value, reason = (boost, f"{reason}; backup heater wanted: target outlet + {HEATER_BOOST_K:g} K to "
                                        f"start it")
        if early is not None:
            begins = dt_util.as_local(dt_util.utc_from_timestamp(self.coord.planner._step_ts(early)))
            reason = f"{reason} (early for {begins:%H:%M})"
        self._schedule_pulse(now, self.coord.steer.settle(now, d, value, reason, ts, live, hz1))
        if ts.control == "frequency":
            self._schedule_aim(now, d.kind)
        self._alt_decide(now, step, hz_want)
        self.coord.pump._pump_update(now, running, unsafe, step, test)
        self.coord.pump._hp_update(now, running, unsafe, step, test)
        self._heater_update(now, running, unsafe, step, test)
        self._control(now, step)
        return Decided(ts=ts, live=live, d=d, step=step, hz1=hz1, hz30=hz30, hz_want=hz_want,
                       hz_cap=hz_cap, by_freq=by_freq, test=test, test_hz=test_hz, qmn=qmn)

    def _learn_power(self, now: float, step: dict | None, freq: float | None, hz1: float | None,
                     running: bool, unsafe: bool, since: float | None) -> None:
        """The power limit's learning (heatpump/power_limit.py)."""
        # load balancing: the model's correction (measured ÷ expected electricity) and the minimum load's electricity
        # are learned while the heat pump runs steadily (after its own start ramp, no defrost or hot water)
        steady_now = running and since is not None and since >= CLOCK_SETTLE_MIN and not unsafe and not self.dhw_now
        # the model's correction: measured ÷ expected at the frequency now
        elec_of_hz = self._elec_of_hz(step)
        exp_now = elec_of_hz(hz1) if running and hz1 is not None and hz1 > RUNNING_HZ else None
        self.coord.plimit.sample(now, self.elec_now, exp_now, steady_now)
        # the minimum load's electricity, learned at the minimum frequency
        mf_pl = self.coord.planner._min_freq()
        self.coord.plimit.learn_pmin(now, self.elec_now, steady_now and freq is not None and mf_pl is not None
                               and freq <= mf_pl + 1.0)

    def _want_now(self, now: float, ts, running: bool, step: dict | None, hz1: float | None
                  ) -> tuple[dict | None, dict | None, float | None]:
        """The frequency the plan step wants, or, in the last minutes before the next step, that step's (early): (early
        step or None, the step in force, wanted Hz or None)."""
        p = self.coord.local_fit.params()
        t_step = unit_air(step or {})                  # the plan's frequency: the model at the air at the unit
        q_step = (step or {}).get("q_set") or 0.0
        hz_want = (hz_at(p, q_step, t_step, (step or {}).get("flow"), (step or {}).get("rh"))
                   if q_step > 0 and t_step is not None else None)
        early = None
        if ts.control == "frequency" and running and q_step > 0 and hz1 is not None:
            # the next step through the same guards as the current one (min on / off time, the power limit): until
            # 0.28 the early ramp read it raw, so in the last minutes before a quarter hour the power limit was
            # bypassed (5 Dec 12:28: 800 W limit, 3.8 kW capped, then 6.4 kW / 46 Hz wanted ahead of 12:30)
            planner = self.coord.planner
            nxt = planner._guard_power(planner._guard_on_off(planner.step_at(now + EARLY_MAX_S), now))
            if nxt is not None and step is not None and nxt.get("ts") != step.get("ts") and (nxt.get("q_set") or 0) > 0:
                mf = self.coord.planner._min_freq()
                a_next = unit_air(nxt) if unit_air(nxt) is not None else t_step
                low_next = nxt.get("mode") == "low" or (nxt.get("mode") is None
                                                        and nxt["q_set"] <= self.coord.planner._qmin_now(nxt)
                                                        + ts.minload_margin)
                hz_next = (mf if (low_next and mf is not None)
                           else hz_at(p, nxt["q_set"], a_next, nxt.get("flow"), nxt.get("rh")))
                left = self.coord.planner._step_end(step) - now
                lead = early_lead_s(hz1, hz_next, ts.hz_band)
                if 0 < left <= lead:            # the ramp centred on the step boundary
                    early, step, q_step, t_step = nxt, nxt, nxt["q_set"], a_next
                    hz_want = hz_at(p, q_step, t_step, step.get("flow"), step.get("rh"))
        return early, step, hz_want

    def _power_cap(self, step: dict | None, test: bool, running: bool, hz1: float | None, mf_now: float | None,
                   cap_now: float | None, hz_want: float | None, ts) -> tuple[float | None, float | None]:
        """The power limit as a frequency limit under the current conditions, next to the heat pump's own (cap_now):
        (cap, wanted Hz below it); self.hz_power is the limit itself."""
        hz_cap = cap_now
        # Power limit now as a frequency limit under the current conditions (heatpump/power_limit.py), next to the heat
        # pump's own
        self.hz_power = None
        # the lower of *Power limit now* and *Power limit for the plan*
        limit_w = self.coord.planner.power_limit_w()
        if limit_w > 0 and step is not None and not test:
            lo = mf_now if mf_now is not None else 0.0
            self.hz_power = self.coord.plimit.hz_limit(limit_w, lo, cap_now if cap_now is not None
                                                       else (self.coord.unit_live.hz_range()
                                                             or (0.0, CFG["power_limit"]["hz_cap_fallback"]))[1],
                                                 self._elec_of_hz(step))
            if self.hz_power is not None:
                # aimed half the controller's dead band below it (live 5 Dec: aimed at the limit itself it settled 1-2
                # Hz above it, 3-14 % over; a whole band below, 6-18 % under it; the model was within ~5 % throughout)
                aim = max(lo, self.hz_power - ts.hz_band / 2)
                hz_cap = aim if hz_cap is None else min(hz_cap, aim)
                if hz_want is not None:
                    hz_want = min(hz_want, aim)
        return hz_cap, hz_want

    def _target_attrs(self, meas: Measured, x: Decided) -> dict:
        """target_info: the diagnostics of this decision."""
        now, freq, running, since = meas.now, meas.freq, meas.running, meas.since
        ts, live, d, step, hz1, hz30 = x.ts, x.live, x.d, x.step, x.hz1, x.hz30
        hz_want, hz_cap, by_freq, test, test_hz, qmn = x.hz_want, x.hz_cap, x.by_freq, x.test, x.test_hz, x.qmn
        return {"outlet": live.outlet, "compressor_freq": freq, "running": running,
               "guard": (step or {}).get("guard"),
               "minutes_since_start": rnd(since, "duration"),
               "min_freq": live.min_freq, "control_by": ts.control,
               "freq_estimate": rnd(hz1, "frequency_hz"),
               "freq_estimate_sd": rnd(self.coord.steer.fest.p ** 0.5, "frequency_hz") if running
                and self.coord.steer.fest.x is not None else None,
               "freq_30s": rnd(hz30, "frequency_hz"),
               "check_clock": self.coord.steer.clock.info(now, self._hhmmss) if by_freq else None,
               "decision": d.kind,
               "test": {"on": test, "target": self.settings.get("test_target"), "freq": test_hz or None,
                        "minutes": rnd((now - self.coord.test_mode._test_since) / 60, "duration")
                        if self.coord.test_mode._test_since else None,
                        "max_minutes": self.settings.get("test_max_min") if test else None,
                        "last_stop": self.coord.test_mode._test_msg},
               "recent_moves": [self._move_row(m) for m in self.coord.steer.moves.done[-10:]],
               "freq_wanted": rnd(hz_want, "frequency_hz"), "freq_cap": hz_cap,
               "planned_heat_kw": (step or {}).get("q_set"), "planned_flow": (step or {}).get("flow"),
               "min_heat_kw_now": rnd(qmn, "power_kw"), "defrost": live.defrost,
               "power_limit": self._power_limit_info(), "backup_heater": self._heater_info(),
               "heater_now": {"kw": rnd(self.heater_now[0], "power_kw"), "how": self.heater_now[1]}}

    def _elec_of_hz(self, step: dict | None):
        """Expected electricity (kW) at a compressor frequency now: the heat there (the heat per Hz)
        through the plan's model (replan.pel_model, ~8 %). The local power model fit (electricity per Hz and high
        pressure) was removed in step 7 with the other local heat-pump fits."""
        if step is None or step.get("t_out") is None:
            return lambda hz: None
        p, pel, t_out = self.coord.local_fit.params(), self.coord.planner.pel_model(step), unit_air(step)

        def elec(hz):
            try:
                return pel(heat_at(p, hz, t_out, step.get("flow"), step.get("rh")))
            except NoUnit:                    # just after start: the fitted model is not loaded yet
                return None
        return elec

    def heater_kw(self) -> float:
        """The backup heater's power: the capacity set in the installer menu (TOP147), else the Model's
        (models/catalogue.json backup_heater_kw, from its Model file), else heater_control.DEFAULT_KW."""
        cap = _float(self.hass, self.coord.sources.get(SRC_HEATER_CAP))
        if cap is not None and cap > 0:
            return cap
        entry = self.coord.unit_live.catalogue_entry() if hasattr(self.coord.unit_live, "catalogue_entry") else None
        return float((entry or {}).get("backup_heater_kw") or 0.0) or HEATER_DEFAULT_KW

    def _heater_free_now(self) -> bool | None:
        st = self.hass.states.get(self.coord.sources.get(SRC_HEATER_SET) or "")
        v = str(st.state).lower() if st else None
        return True if v == "free" else False if v == "blocked" else None

    def _heater_power(self, running: bool, elec: float | None) -> tuple[float, str | None]:
        """(kW, how) of the backup heater now. how: "meter" (the Backup heater power source: a meter on the heater
        alone), "total" (the heat pump's electricity meter you set, while the compressor stands still: then the heater
        is nearly all it measures; its pump and electronics are some tens of W), "setting" (on, but not measured:
        heater_kw(), TOP147 / the Model's), or (0.0, None): off."""
        if self.coord.sources.get(SRC_HEATER_POWER):
            v = self._kw(SRC_HEATER_POWER)
            if v is not None:
                return (v, "meter") if v >= HEATER_ON_KW else (0.0, None)
        if not self._heater_on():
            return 0.0, None
        if not running and elec is not None and (self.coord.entry.options or {}).get(SRC_ELEC):
            # the meter says what it draws; under HEATER_ON_KW the heater is not really running (19 Dec 2026: "on"
            # with 0.1 kW measured)
            return (elec, "total") if elec >= HEATER_ON_KW else (0.0, None)
        return self.heater_kw(), "setting"

    def _heater_on(self) -> bool:
        st = self.hass.states.get(self.coord.sources.get(SRC_HEATER_ON) or "")
        return bool(st) and str(st.state).lower() in ("on", "true", "1")

    def _heater_update(self, now: float, running: bool, unsafe: bool, step: dict | None, test: bool) -> None:
        """The backup heater's wish (heater_control.HeaterDecider), with *Steer the backup heater* on and a source."""
        self._heater_outdoor_update()
        if not self.settings.get("control_heater") or not self.coord.sources.get(SRC_HEATER_SET) or test:
            self.coord.heater.want, self.coord.heater.reason = None, "not steered"
            self.coord.heater.check(now, False)
            return
        room = (self.coord.room_filter.value if self.coord.room_filter.value is not None
                else _float(self.hass, self.coord.sources.get(SRC_ROOM)))
        hk, how = self.heater_now
        self.coord.heater.update(now, step, room, hk if how in ("meter", "total") and hk > 0 else self.heater_kw(),
                                 self.coord.planner.power_limit_w(),
                           self.elec_now, self._heater_on(), running, self.dhw_now, unsafe)
        was = self.coord.heater.not_started
        self.coord.heater.check(now, self._heater_on())
        if self.coord.heater.not_started and not was:
            _LOGGER.warning("Backup heater free and wanted for %.0f minutes, but the heat pump has not started it: "
                            "check its heater delay time and start delta (HeishaMon SET21 / SET22)",
                            (now - self.coord.heater._wanted_off) / 60)

    def _heater_outdoor_update(self) -> None:
        """Heater on outdoor temp: its highest while the heater is steered (so the heat pump's outdoor rule never
        blocks it), your own value back when steering stops (remembered across a restart)."""
        eid = self.coord.sources.get(SRC_HEATER_OUTDOOR)
        cur = _float(self.hass, eid)
        if not eid or cur is None:
            self.heater_outdoor_want = None
            return
        if self.settings.get("control_heater") and self.coord.sources.get(SRC_HEATER_SET):
            free = float(OUTDOOR_FREE_C)
            st = self.hass.states.get(eid)
            mx = (st.attributes or {}).get("max") if st is not None else None
            if isinstance(mx, (int, float)) and not isinstance(mx, bool):
                free = min(free, float(mx))                  # never above what the entity takes
            if cur >= free - OUTDOOR_FREE_TOL_K:
                # high enough: the outdoor rule never blocks (#48: no write)
                self.heater_outdoor_want = None
                return
            if self.heater_outdoor_user is None:
                self.heater_outdoor_user = cur
                self.coord.save_soon()
            self.heater_outdoor_want = free
        elif self.heater_outdoor_user is not None:
            if abs(cur - self.heater_outdoor_user) <= 0.01:
                self.heater_outdoor_user, self.heater_outdoor_want = None, None   # put back
                self.coord.save_soon()
            else:
                self.heater_outdoor_want = self.heater_outdoor_user
        else:
            self.heater_outdoor_want = None

    def _heater_info(self) -> dict | None:
        if not self.coord.sources.get(SRC_HEATER_SET):
            return None
        return {"steered": bool(self.settings.get("control_heater")),
                "want": None if self.coord.heater.want is None else ("free" if self.coord.heater.want else "blocked"),
                "now": {True: "free", False: "blocked"}.get(self._heater_free_now()),
                "on": self._heater_on(), "kw": self.heater_kw(), "reason": self.coord.heater.reason,
                "not_started": self.coord.heater.not_started,
                "outdoor_temp_setting": _float(self.hass, self.coord.sources.get(SRC_HEATER_OUTDOOR)),
                "outdoor_temp_yours": self.heater_outdoor_user}

    def _meter(self, now: float, raw_out: float | None, unsafe: bool) -> dict | None:
        """The heat meter's readings now (history/heat_meter.py): flow (l/min), outlet, inlet, heat (kW: its own, else
        flow × ΔT); the raw-scale offset learns from HeishaMon's outlet against its outlet. None while it has no
        outlet or inlet (HeishaMon's corrected readings then)."""
        src, hass = self.coord.sources, self.hass
        out, inl = _float(hass, src.get(heat_meter.SRC_M_OUT)), _float(hass, src.get(heat_meter.SRC_M_IN))
        lpm = self.coord.meter_lpm()
        self.coord.meter_offset.sample(now, raw_out, out, lpm, unsafe)
        if out is None or inl is None:
            return None
        own = self._kw(heat_meter.SRC_M_HEAT) if src.get(heat_meter.SRC_M_HEAT) else None
        return {"lpm": lpm, "outlet": out, "inlet": inl,
                "heat": own if own is not None else heat_meter.heat_kw(lpm, out, inl)}

    def power_limit_heat(self) -> float | None:
        """The heat (kW) at the live frequency limit from the power limit (None: not capped)."""
        hz = getattr(self, "hz_power", None)
        om_now = getattr(self.coord.forecast, "om_now", None)       # Open-Meteo now, else the heat pump's reading
        t_out = self.air_base(om_now(_time.time()) if om_now else None)[0]
        p = self.coord.local_fit.params()
        if hz is None or t_out is None or p.unit is None:
            return None
        rh = getattr(self.coord.forecast, "rh_now", lambda t: None)(_time.time())
        return rnd(heat_at(p, hz, t_out, None, rh), "power_kw")

    def _power_limit_info(self) -> dict | None:
        """Load balancing now (heatpump/power_limit.py): the limit, the electricity measured, the heat cap, the model's
        correction."""
        lim = self.coord.planner.power_limit_w()
        if lim <= 0:
            return None
        hz = getattr(self, "hz_power", None)
        return {"limit_w": lim, "elec_w": None if self.elec_now is None else round(self.elec_now * 1000),
                "capped": hz is not None or bool(self.coord.plimit.off),
                "hz_limit": rnd(hz, "frequency_hz"),
                "off": self.coord.plimit.off, "model_correction": rnd(self.coord.plimit.k, "ratio"),
                "min_load_w": None if self.coord.plimit.pmin_kw is None else round(self.coord.plimit.pmin_kw * 1000),
                "power_per_hz": "plan model", "schedules_on": [e for e, _ in self.coord.planner.schedules_on_now()]}

    def _zone1_mode(self) -> str | None:
        """HeishaMon's heating mode next to the water target (sensor or select ...heating_mode); None: not found."""
        hm = getattr(self.coord, "heishamon", None)
        for dom in ("sensor", "select"):
            eid = hm.entity("heating_mode", dom) if hm is not None else None
            st = self.hass.states.get(eid) if eid else None
            if st is not None:
                return zone1_mode(st.state)
        return None

    def _zone1_room(self, now: float) -> str | None:
        """"room": zone 1 takes a room temperature (its sensor setting: internal thermostat or thermistor), so no water
        target may be sent; "wait": the setting is not read yet after a start (at most Z1_WAIT_S); None: a water
        target, or not known. The last known setting counts while HeishaMon is away."""
        hm = getattr(self.coord, "heishamon", None)
        eid = hm.entity("z1_sensor_settings", "sensor") if hm is not None else None
        st = self.hass.states.get(eid) if eid else None
        seen = zone1_sensor(st.state) if st is not None else None
        self._z1_sensor = seen or getattr(self, "_z1_sensor", None)
        if self._z1_sensor is not None:
            return "room" if self._z1_sensor == "room" else None
        if st is None:
            return None
        self._z1_since = getattr(self, "_z1_since", None) or now
        return "wait" if now - self._z1_since < Z1_WAIT_S else None

    def _zone1_issue(self, key: str, want: bool) -> None:
        """A repair issue on zone 1 while mode on would steer: "not_direct_mode" (the heat pump follows its curve) or
        "zone1_room_thermostat" (zone 1 takes a room temperature)."""
        opened = self.__dict__.setdefault("_zone1_open", set())
        if want == (key in opened):
            return
        (opened.add if want else opened.discard)(key)
        try:
            from homeassistant.helpers import issue_registry as ir
            from ..const import DOMAIN
            if want:
                ir.async_create_issue(self.hass, DOMAIN, key, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=key)
            else:
                ir.async_delete_issue(self.hass, DOMAIN, key)
        except Exception as err:  # noqa: BLE001 - a notice only: never break the control tick
            _LOGGER.debug("zone 1 issue %s: %s", key, err)

    def _target_followed(self) -> float | None:
        """The water target the heat pump follows: the one it was given + its buffer tank delta."""
        v = _float(self.hass, self.coord.sources.get(SRC_TARGET_SET))
        return None if v is None else v + self.coord.heishamon.buffer_offset()

    @callback
    def _control(self, now: float, step: dict | None) -> None:
        """Steer the heat pump (mode on) or record what would be sent (mode shadow)."""
        mode = self.settings["mode"]
        live = self.coord.frequency_report.steering_live()   # mode on and the Model Steerable (else shadow); raises or
        self.coord.rules.mode_tick(live)
        self._park_update(now, step, live)
        tw = self._tank_update(now, live)                    # clears the "limits not verified" repair issue
        if mode == "off":
            self.control_last = []
            return
        if live != self._was_live:
            self.controller = Controller()           # a clean start when going live (or back)
            self._was_live = live
            support = self.coord.frequency_report.steering_support().get("state")
            self.coord.write_log.add(now, "steering", "on: steering the heat pump" if live else
                                     f"shadow: {support or 'not steering'}")
        src, hass, s = self.coord.sources, self.hass, self.settings
        buf = self.coord.heishamon.buffer_offset()    # the heat pump adds it to the target it is given
        if buf != self._buffer_used:                 # its values all move by the change: not someone else's change
            self._buffer_used = buf
            self.controller.forget("target")
        items = tuple(k for k, key, sw in (("target", SRC_TARGET_SET, "control_target"),
                                           ("alt", SRC_ALT, "control_alt"))
                      if src.get(key) and s[sw])
        # zone 1 must be in direct mode: in curve mode the water target is a shift, so it is not sent (and said so)
        # and take a water temperature: on a room thermostat the target would be the wanted room temperature
        self.zone1 = self._zone1_room(now) or self._zone1_mode()
        waiting = self.coord.heishamon.buffer_seen == "wait" and now - self.coord._started < Z1_WAIT_S
        if waiting:
            items = tuple(i for i in items if i != "target")      # the buffer delta is not read yet after a start
        if self.zone1 in ("curve", "room", "wait"):
            items = tuple(i for i in items if i != "target")
        self._zone1_issue("not_direct_mode", live and self.zone1 == "curve")
        self._zone1_issue("zone1_room_thermostat", live and self.zone1 == "room")
        # also in shadow: the plan's water target and the suggested heating curve are off by the delta too
        self._zone1_issue("buffer_delta_unknown", self.coord.heishamon.buffer_seen != "ok" and not waiting)
        if src.get(SRC_PUMP_DUTY) and self.coord.pump.pump_want is not None:
            items += ("pump",)                       # steering, or back to the user's duty after it
        if src.get(SRC_HP_SWITCH) and self.coord.pump.hp_want is not None:
            items += ("hp",)                         # the stop in off steps, or on again after it
        if src.get(SRC_HEATER_SET) and s.get("control_heater") and self.coord.heater.want is not None:
            items += ("heater",)
        if src.get(SRC_HEATER_OUTDOOR) and self.heater_outdoor_want is not None:
            items += ("heater_outdoor",)
        if tw is not None:                           # Plan hot water: the Tank target and Force DHW
            items += ("tank", "force")
        hst = hass.states.get(src.get(SRC_HP_SWITCH) or "")
        pw = self.coord.pump.pump_want or (None, False, None)
        cur = Now(target=self._target_followed(),
                  alt=None if self.coord.alt.state is None else self.coord.alt.state == "on",
                  pump=self.coord.pump.duty_seen(now),          # a stale HeishaMon duty is not someone else's change
                  hp_on=None if hst is None or str(hst.state) not in ("on", "off") else hst.state == "on",
                  heater_free=self._heater_free_now(), heater_outdoor=_float(hass, src.get(SRC_HEATER_OUTDOOR)),
                  outlet=_float(hass, src.get(SRC_OUTLET)), running=self._was_running,
                  tank_target=self.tank_target, force_dhw=self._force_state())
        want = Want(target=self.coord.steer.target_now if step is not None and self.coord.steer.target_now is not None
                    else None,
                    alt=self.alt_want, pump=pw[0], pump_urgent=pw[1],
                    hp_on=self.coord.pump.hp_want,
                    heater_free=self.coord.heater.want if s.get("control_heater") else None,
                    heater_outdoor=self.heater_outdoor_want, tank_target=tw.target if tw else None,
                    force_dhw=tw.force if tw else None)
        cs = ControlSettings(t_low=self.coord.planner.target_settings().t_low, flow_max=s["flow_max"],
                             fallback_target=s["fallback_target"], items=items,
                             override_pause_s=60.0 * float(s.get("override_pause_min") or 60),
                             user_pump=getattr(self.coord.pump, "pump_base", None))
        cmds = self.controller.decide(now, want, cur, cs, dry=not live)
        self._journal()
        if cmds:
            self.control_last = [{"ts": now, "item": i, "value": v, "sent": live} for i, v in cmds]
        if not live:
            return
        for item, value in cmds:
            if item == "target":
                call = ("number", "set_value",
                        {"entity_id": src[SRC_TARGET_SET], "value": max(DIRECT_MIN_C, value - buf)})
            elif item == "alt":
                call = ("switch", "turn_on" if value else "turn_off", {"entity_id": src[SRC_ALT]})
            elif item == "pump":
                call = ("number", "set_value", {"entity_id": src[SRC_PUMP_DUTY], "value": value})
            elif item == "heater_outdoor":
                call = ("number", "set_value", {"entity_id": src[SRC_HEATER_OUTDOOR], "value": value})
            elif item == "tank":
                call = ("number", "set_value", {"entity_id": src[SRC_TANK_TARGET], "value": value})
            elif item == "force":
                call = self._force_call(value)
                if call is None:
                    continue
            elif item == "heater":
                call = ("select", "select_option",
                        {"entity_id": src[SRC_HEATER_SET], "option": "free" if value else "blocked"})
            elif item == "hp":
                call = ("switch", "turn_on" if value else "turn_off", {"entity_id": src[SRC_HP_SWITCH]})
                if value is False:
                    self.coord.hp_off_by_us = True
                self.coord.save_soon()
            else:
                continue
            _LOGGER.info("Steering the heat pump: %s %s.%s %s", item, call[0], call[1], call[2])
            self.coord.heishamon.count_command(now, item, value)
            hass.async_create_task(hass.services.async_call(call[0], call[1], call[2], blocking=False))

    # ------------------------------------------------------------------ Plan hot water (ADR-0012 stage 4)
    def tank_steer_available(self) -> tuple[bool, str]:
        """(Plan hot water can steer, why not): a tank (DHW installed on), the Tank target as a writable number (SET11),
        Force DHW (SET10) and an operating mode (TOP4) that includes hot water; HeishaOpt never changes that mode."""
        lf, src = self.coord.local_fit, self.coord.sources
        if not self.coord.pump.tank_installed():
            return (False, "no hot-water tank: HeishaMon's DHW installed (TOP100) does not say Installed (enable it in "
                           "HA)")
        if not lf.tank_present():
            return False, "no tank temperature source (TOP10)"
        miss = [n for k, n in ((SRC_TANK_TARGET, "the Tank target (SET11)"), (SRC_FORCE_DHW, "Force DHW (SET10)"),
                               (SRC_OPERATING_MODE, "the operating mode (TOP4)")) if not src.get(k)]
        if miss:
            return False, "missing source: " + ", ".join(miss)
        if not str(src[SRC_TANK_TARGET]).startswith(("number.", "input_number.")):
            return False, "the Tank target source is not writable (HeishaMon's number SET11)"
        st = self.hass.states.get(src[SRC_OPERATING_MODE])
        has = mode_has_dhw(None if st is None else st.state)
        if has is None:
            return False, "the operating mode is not known yet"
        if not has:
            return False, f"the operating mode ({st.state}) has no hot water; HeishaOpt never changes it"
        if lf.tank is None or not lf.tank.ready:
            return False, "the Tank model is not learned yet"
        return True, ""

    def _tank_why_log(self) -> None:
        """The log says when Plan hot water becomes (un)available and why (#108): a warning while it is switched on."""
        if not self.coord.local_fit.tank_present():
            return
        ok, why = self.tank_steer_available()
        if why == getattr(self, "_tank_why", None) or "not known yet" in why:      # after a start: wait for HeishaMon
            return
        first, self._tank_why = getattr(self, "_tank_why", None) is None, why
        if ok:
            if not first:
                _LOGGER.info("Plan hot water is available again")
        else:
            _LOGGER.log(logging.WARNING if self.settings.get("plan_hot_water") else logging.INFO,
                        "Plan hot water is not available: %s", why)

    def tank_steering_on(self, live: bool | None = None) -> bool:
        """Plan hot water steers now: switched on, available, mode on and the Model steered (not shadow)."""
        if not self.settings.get("plan_hot_water") or self.settings.get("mode") != "on":
            return False
        live = self.coord.frequency_report.steering_live() if live is None else live
        return bool(live) and self.tank_steer_available()[0]

    # ------------------------------------------------------------------ DHW only between runs (heatpump/dhw_only.py)
    def park_unavailable(self, live: bool | None = None) -> str:
        """Why *Stop the water pump between runs (DHW only)* may not change the operating mode now; "": it may."""
        s, src = self.settings, self.coord.sources
        if not s.get("control_dhw_only"):
            return "switched off"
        if not (self.coord.frequency_report.steering_live() if live is None else live):
            return "HeishaOpt does not steer (mode on, with a Model it can steer)"
        if not self.coord.pump.tank_installed():
            return "no hot-water tank: HeishaMon's DHW installed (TOP100) does not say Installed"
        if (not s.get("control_target") or not src.get(SRC_TARGET_SET)
            or getattr(self, "zone1", None) in ("curve", "room", "wait")):
            return "HeishaOpt does not steer the water target, so the rules cannot tell whether it is alive"
        st = self.hass.states.get(src.get(SRC_OPERATING_MODE) or "")
        opts = (st.attributes.get("options") if st is not None else None) or []
        if not str(src.get(SRC_OPERATING_MODE) or "").startswith("select.") or mode_option(opts, DHW_ONLY) is None \
                or mode_option(opts, self.park.saved or self.park.normal) is None:
            return "the operating mode source is not HeishaMon's select (SET9)"
        return self.coord.rules.mode_why or ""

    def _park_update(self, now: float, step: dict | None, live: bool) -> None:
        """Send the operating mode ModePark asks for. The mode to put back is on disk before the command goes out."""
        if not self.park.ours and not self.settings.get("control_dhw_only"):
            self.park.reason = "switched off"
            return
        pump, src = self.coord.pump, self.coord.sources
        st = self.hass.states.get(src.get(SRC_OPERATING_MODE) or "")
        ster = self.hass.states.get(src.get(SRC_STERILIZE) or "")
        special = self._force_state() is True or (ster is not None and str(ster.state).lower() in ("on", "1", "true"))
        room, hard = _float(self.hass, src.get(SRC_ROOM)), (step or {}).get("hmin")
        urgent = ("test mode" if self.settings.get("test_mode") else
                  "pump calibration" if pump.pump_cal is not None or pump.pump_cal_asked else
                  f"the room {room:.1f} °C is below its hard minimum" if room is not None and hard is not None
                  and room < hard else None)
        why = self.park_unavailable(live)
        if self.park.ours and why and self.settings.get("control_dhw_only") and self.settings["mode"] == "on" \
                and now - self.coord._started < HP_NO_PLAN_GRACE_S:
            why = ""                                 # just restarted: the Model, zone 1 and the rules are not read yet
        n = ParkNow(now=now, mode=mode_number(None if st is None else st.state), unavailable=why,
                    plan=step is not None, stop=step is not None and pump._plan_off_for(now, MIN_LEFT_S),
                    heat_soon=step is not None and not pump._plan_off_for(now, HP_ON_LEAD_S),
                    busy="the compressor still runs" if self._was_running else
                         "a defrost, or its state unknown" if self._defrost_state() is not False else None,
                    tank_run=bool(self.dhw_now) or special, urgent=urgent)
        before = self.park.to_dict()
        mode = self.park.decide(n, lead_s=HP_ON_LEAD_S, grace_s=HP_NO_PLAN_GRACE_S,
                                pause_s=60.0 * float(self.settings.get("override_pause_min") or 60))
        call = self._mode_call(mode)
        if call is not None:
            _LOGGER.info("Operating mode %s (%s)", call[2]["option"], self.park.reason)
            self.coord.write_log.add(now, "mode", f"operating mode {call[2]['option']}: {self.park.reason}",
                                     call[2]["option"])
            self.coord.heishamon.count_command(now, "mode", mode)
            self.hass.async_create_task(self._save_then_call(call))
        elif self.park.to_dict() != before:
            self.coord.save_soon()

    def _mode_call(self, mode: int | None) -> tuple | None:
        """The service call that sets the operating mode, None without one."""
        eid = self.coord.sources.get(SRC_OPERATING_MODE) or ""
        st = self.hass.states.get(eid)
        opt = None if mode is None or st is None else mode_option(st.attributes.get("options"), mode)
        return None if opt is None else ("select", "select_option", {"entity_id": eid, "option": opt})

    async def _save_then_call(self, call: tuple) -> None:
        await self.coord._store.async_save(self.coord._stored())
        await self.hass.services.async_call(call[0], call[1], call[2], blocking=False)

    async def async_mode_handback(self, why: str) -> bool:
        """The user's operating mode back when HeishaOpt unloads in DHW only. True: a command was sent."""
        if not self.park.ours or (call := self._mode_call(self.park.saved)) is None:
            return False
        _LOGGER.info("Operating mode %s set back (%s)", call[2]["option"], why)
        self.coord.heishamon.count_command(_time.time(), "mode", self.park.saved)
        await self.hass.services.async_call(call[0], call[1], call[2], blocking=True)
        self.park._done(why)
        await self.coord._store.async_save(self.coord._stored())
        return True

    def _force_state(self) -> bool | None:
        st = self.hass.states.get(self.coord.sources.get(SRC_FORCE_DHW) or "")
        if st is None or _is_unknown(st):
            return None
        return str(st.state).lower() in ("on", "1", "true", "yes")

    def _force_call(self, value: bool) -> tuple | None:
        """The service call that sets Force DHW: a switch (HeishaMon), else a select's on/off option."""
        eid = self.coord.sources.get(SRC_FORCE_DHW)
        if not eid:
            return None
        if eid.split(".", 1)[0] in ("switch", "input_boolean"):
            return (eid.split(".", 1)[0], "turn_on" if value else "turn_off", {"entity_id": eid})
        st = self.hass.states.get(eid)
        opts = [str(o) for o in ((st.attributes.get("options") if st is not None else None) or [])]
        want = ("on", "1", "true") if value else ("off", "0", "false")
        opt = next((o for o in opts if o.lower() in want), None)
        return None if opt is None else ("select", "select_option", {"entity_id": eid, "option": opt})

    def _tank_update(self, now: float, live: bool):
        """TankSteer's wish now (heatpump/tank_control.py): a TankWant while Plan hot water steers, else None. Switched
        off (or no longer available, or not mode on) after steering, the Normal tank target is handed back here at once,
        in any mode (like the alternative sensor's fail-safe: the tank must not stay at the floor)."""
        ts = getattr(self, "tank_steer", None)
        if ts is None or not self.coord.sources.get(SRC_TANK_TARGET):
            return None
        enabled = self.tank_steering_on(live)
        self._tank_why_log()
        if not enabled and not ts.steered:
            ts.decide(TankNow(now=now, planned=None, valve_tank=self.dhw_now), enabled=False, floor=0, normal=0,
                      min_run_s=0)
            return None
        s, hass, src = self.settings, self.hass, self.coord.sources
        step = self.coord.planner.current_step()
        planned = None if step is None or "tank" not in step else bool(step["tank"])
        lt = dt_util.now()
        run_kw = (step or {}).get("tank_pel") or None
        if run_kw is None and self.coord.local_fit.tank is not None:
            from ..models.tank_model import run_mode_key
            run_kw = self.coord.local_fit.tank.run_elec((step or {}).get("t_out"), run_mode_key(self.tank_run_mode))
        hard = (step or {}).get("hmin") if (step or {}).get("hmin") is not None else (step or {}).get("tmin")
        n = TankNow(now=now, planned=planned, valve_tank=self.dhw_now, target=self.tank_target,
                    force_on=self._force_state(), room=_float(hass, src.get(SRC_ROOM)), hard_min=hard,
                    limit_w=self.coord.planner.power_limit_w(), run_kw=run_kw, day=lt.date().isoformat(), hour=lt.hour,
                    defrost=self._defrost_state() is not False, run_end=(step or {}).get("tank_end"),
                    tank=self.tank_temp, delta=self.tank_delta)
        hz = _float(hass, src.get(SRC_FREQ))
        n.compressor = None if hz is None else hz >= RUNNING_HZ
        fails, calm = ts.fails_today, ts.calm_fails
        w = ts.decide(n, enabled=enabled, floor=float(s["tank_floor"]), normal=float(s["tank_target_normal"]),
                      min_run_s=float(s["tank_min_run"]) * 60.0, top=s.get("tank_target_max"))
        if ts.calm_fails > calm:
            _LOGGER.info("Plan hot water: the heat pump did not start the planned Tank run by itself within %.0f min "
                         "of the "
                         "raised Tank target: Force DHW", TANK_CALM_WAIT_S / 60)
        if ts.fails_today > fails:
            # the next plan leaves the runs out while blocked (planner.tank_input)
            _LOGGER.warning("Plan hot water: a planned Tank run did not start (Force DHW sent, the three-way valve not "
                            "on the "
                            "tank within %.0f min; %d today%s)", TANK_START_WAIT_S / 60, ts.fails_today,
                            ", no more runs planned today: the Normal tank target is handed back" if ts.blocked else "")
        if enabled:
            return w
        self._tank_handback(now, w)
        return None

    def _tank_handback(self, now: float, w) -> None:
        """The Normal tank target back (and our Force DHW off) after Plan hot water stopped steering."""
        hass, src = self.hass, self.coord.sources
        calls = []
        if w.target is not None and (self.tank_target is None or round(self.tank_target) != round(w.target)):
            calls.append(("tank", float(round(w.target)), ("number", "set_value", {"entity_id": src[SRC_TANK_TARGET],
                                                                                  "value": float(round(w.target))})))
        if w.force is False:
            c = self._force_call(False)
            if c is not None:
                calls.append(("force", False, c))
        for item, value, call in calls:
            _LOGGER.info("Plan hot water off: %s %s.%s %s", item, call[0], call[1], call[2])
            self.coord.heishamon.count_command(now, item, value)
            hass.async_create_task(hass.services.async_call(call[0], call[1], call[2], blocking=False))

    def _track_drop(self, now: float, heat: float | None) -> None:
        """The drop of the room reading after the heat stops (model.drop_step), from the measured heat: off once
        the heat has been below DROP_OFF_KW for DROP_OFF_MIN (a defrost's few minutes do not count)."""
        if heat is None:
            return
        if heat < DROP_OFF_KW:
            self._off_since = self._off_since or now
        else:
            self._off_since = None
        off = self._off_since is not None and now - self._off_since >= DROP_OFF_MIN * 60
        if self._drop_ts is not None:
            self.drop = drop_step(self.drop, off, self.coord.local_fit.params(), (now - self._drop_ts) / 3600)
        self._drop_ts = now

    def _track_water(self, now: float, heat: float | None, pump: float | None, outlet: float | None,
                     inlet: float | None, unsafe: bool, room: float | None) -> None:
        """The heating water's excess over the room (model.water_step) for the plan's start: the heat delivered, moved
        to the measured water (its mean, model.water_reading, − room; model.water_track) while the pump moves water
        through the house (not defrosting, not heating the tank), else carried on by the model from the last measurement
        with the heat in (0 while the pump stands still or the tank heats). Also the pump flow while heating
        (pumping.loop_dt_table)."""
        p = self.coord.local_fit.params()
        measured = (pump is not None and pump >= WATER_PUMP_MIN and outlet is not None and room is not None
                    and not unsafe and not self.dhw_now)
        if measured and heat is not None and heat >= DROP_OFF_KW:
            self._lpm_heating = pump
        if measured:
            dt = 0.0 if self._water_ts is None else max(0.0, now - self._water_ts) / 3600
            self.water_x = water_track(p, None if self._water_ts is None else self.water_x,
                                       max(0.0, water_reading(p, outlet, inlet, heat) - room), heat, dt)
        elif self.water_x is not None and self._water_ts is not None and now > self._water_ts:   # (no time: no step)
            q_in = 0.0 if (self.dhw_now or heat is None or heat < 0) else heat
            self.water_x = water_step(p, self.water_x, q_in, max(0.0, now - self._water_ts) / 3600)[0]
        self._water_ts = now

    def _hz_of_step(self, st: dict, p) -> float:
        """The frequency a plan step wants: 0 off, the minimum frequency at minimum load, else from its heat."""
        q, t_out = st.get("q_set") or 0.0, unit_air(st)
        if q <= 0 or t_out is None:
            return 0.0
        mf = self.coord.planner._min_freq()
        if st.get("mode") == "low" and mf is not None:
            return mf
        return hz_at(p, q, t_out, st.get("flow"), st.get("rh"))

    def _alt_decide(self, now: float, step: dict | None, hz_now: float | None) -> None:
        """alt_want: the alternative sensor on when the wanted frequency, now or in the plan's next hour, is above
        the limit the heat pump applies at its reading without the sensor (capacity.alt_need, AltDecider)."""
        src, hass = self.coord.sources, self.hass
        fs = self.coord.local_fit.freq_steps()
        if not src.get(SRC_ALT) or step is None or not fs:
            self.alt_want = None
            self.coord.alt_decider.reason = ("no advice: needs the switch and the heat pump's reading as sources, the "
                                             "frequency steps and a plan")
            return
        if not self.alt_boost():                       # a normal outdoor sensor: nothing to switch
            self.alt_want, self.alt_needs = None, []
            self.coord.alt_decider.reason = ("no offset seen: it counts as a normal outdoor sensor, so there is "
                                             "nothing to switch")
            return
        p = self.coord.local_fit.params()
        cur = None if self.coord.alt.state not in ("on", "off") else self.coord.alt.state == "on"
        reading = _float(hass, src.get(SRC_OUT_HP))
        real, irr, wind = self.air_base(self.coord.forecast.om_now(now) if hasattr(self.coord.forecast, "om_now")
                                        else None)

        def expect(t_out, ir, wi, on):
            if t_out is None:
                return None
            return self.alt_expect(t_out) if on else t_out + local_air(p, ir, wi)
        r_off = reading if cur is False and reading is not None else expect(real, irr, wind, False)
        r_on = reading if cur is True and reading is not None else expect(real, irr, wind, True)
        hz = hz_now if hz_now is not None and (step.get("q_set") or 0) > 0 else self._hz_of_step(step, p)
        needs = [(now, alt_need(fs, hz, r_off, r_on))]
        t = self.coord.planner._step_end(step)
        while t < now + ALT_HOLD_S:
            st = self.coord.planner.step_at(t + 1.0)
            if st is None:
                break
            to = st.get("t_out")
            needs.append((t, alt_need(fs, self._hz_of_step(st, p), expect(to, st.get("irr"), st.get("wind"), False),
                                      expect(to, st.get("irr"), st.get("wind"), True))))
            t = self.coord.planner._step_end(st)
        self.alt_want = self.coord.alt_decider.decide(now, cur, needs)
        self.alt_needs = needs

    def alt_params(self) -> tuple[float, float, str]:
        """(offset at 0 °C, slope, 'learned' / 'settings' / 'normal'): the alternative sensor's reading T + offset +
        slope × T, learned once enough hours with it on are seen (models/alt_offset.py), else the settings'."""
        return self.coord.alt_offset.params(float(self.settings["alt_offset_k"]), float(self.settings["alt_slope"]))

    def alt_boost(self) -> bool:
        """The alternative sensor reads with an offset (measured, or filled in): a boost, which needs the defrost guard.
        False: it counts as a normal outdoor sensor (models/alt_offset.py)."""
        return self.alt_params()[2] != "normal"

    def alt_expect(self, t_real: float | None) -> float | None:
        """The heat pump's outdoor reading with the alternative sensor on at a real outdoor temperature
        (capacity.alt_reading with alt_params)."""
        a, b, _ = self.alt_params()
        return alt_reading(t_real, a, b)

    def alt_top108(self) -> str | None:
        """The sensor's state as the heat pump reports it ('on' / 'off'), when HeishaMon publishes TOP108 (its
        "Installer settings" topics are on): the read-only twin of the switch (binary_sensor with the switch's object
        id, "(readonly)") has a state then. Without it the switch shows only the last command. None: not published."""
        eid = self._alt_readonly_id()
        st = self.hass.states.get(eid) if eid else None
        return str(st.state) if st is not None and str(st.state) in ("on", "off") else None

    def _alt_readonly_id(self) -> str | None:
        self.coord.sources                                  # noqa: B018  (refreshes the discovery once)
        sw = (self.coord._sources or {}).get(SRC_ALT) or ""
        if not sw.startswith("switch."):
            return None
        return "binary_sensor." + sw.split(".", 1)[1]

    def _defrost_state(self) -> bool | None:
        """True / False, or None when a defrost source is set but its state is unknown."""
        eid = self.coord.sources.get(SRC_DEFROST)
        if not eid:
            return False
        st = self.hass.states.get(eid)
        if _is_unknown(st):
            return None
        return str(st.state).lower() not in ("off", "inactive", "false", "0")

    def _kw(self, key: str) -> float | None:
        """Live kW of a power source: a W/kW sensor, or the rate of a Wh/kWh meter (S0)."""
        eid = self.coord.sources.get(key)
        v = _float(self.hass, eid)
        if v is None:
            return None
        kind, f = source_kind(self.hass, eid)
        if kind == "power":
            return v * f
        rate = self.coord._meters.setdefault(eid, EnergyRate())
        return rate.update(_time.time(), v * f)

    def air_base(self, om: tuple | None) -> tuple:
        """(temperature, radiation, wind) the local shift (model.local_air) is added to: Open-Meteo's now (om:
        Forecast.om_now; the fits learn the shift on Open-Meteo's history and the plan uses its forecast), else the
        heat pump's own outdoor reading (internal source `outdoor`) without sun or wind."""
        if om is not None and om[0] is not None:
            return om[0], om[2], om[1]
        return _float(self.hass, self.coord.sources.get(SRC_OUTDOOR)), None, None

    def outdoor_air_now(self, om: tuple | None = None) -> dict:
        """The air at the outdoor unit now (sensor *Outdoor air at the unit*, the panel's outdoor temperature): the
        base + the learned local shift (model.local_air: offset, sun, wind). The base is Open-Meteo's temperature now
        (om: Forecast.om_now, with its wind and radiation; the last forecast while Open-Meteo cannot be reached), the
        source the shift is fitted on and the plan uses. Never the heat pump's own outdoor reading, which reads ~5 K
        low with the alternative sensor on; without Open-Meteo, None."""
        if om is None or om[0] is None:
            return {"value": None, "base": None, "base_c": None, "offset_k": None}
        base, wind, irr = om[0], om[1], om[2]
        off = local_air(self.coord.local_fit.params(), irr, wind)
        return {"value": rnd(base + off, "temperature"), "base": "Open-Meteo", "base_c": rnd(base, "temperature"),
                "offset_k": rnd(off, "temperature")}

    def _cop(self, now: float, total: float | None, elec: float | None, heater: bool = False,
             heater_kw: float = 0.0, running: bool = True) -> float | None:
        """Heat / electricity over the last 15 minutes of space heating, to 0.1: the heat pump's own. With a meter on
        the backup heater its kW comes off both (its heat is its electricity, 1:1); on without one: not counted.
        None while the compressor is off (#70: the pump's heat from the cooling water over its electricity is no COP),
        and a new run starts a new window."""
        if not running:
            self._cop_win = []
            return None
        win = [w for w in self._cop_win if now - w[0] <= COP_WINDOW_S]
        if heater_kw > 0 and total is not None and elec is not None:
            total, elec = total - heater_kw, max(0.0, elec - heater_kw)
        if total is not None and elec is not None and total >= 0 and not self.dhw_now and not heater:
            win.append((now, total, elec))
        self._cop_win = win
        e = sum(w[2] for w in win)
        if len(win) < COP_MIN_SAMPLES or win[-1][0] - win[0][0] < COP_MIN_SPAN_S or e / len(win) <= COP_MIN_ELEC_KW:
            return None
        return rnd(min(COP_MAX, sum(w[1] for w in win) / e), "cop")

    @staticmethod
    def _move_row(m: dict) -> dict:
        def hhmm(t):
            return dt_util.as_local(dt_util.utc_from_timestamp(t)).strftime("%H:%M:%S") if t else None
        return {"start": hhmm(m.get("start_ts")), "dir": m.get("dir"), "from_hz": m.get("hz_start"),
                "to_hz": m.get("hz_end"), "wanted_hz": m.get("want"), "seconds": m.get("secs"),
                "push_k": m.get("levels"), "overshoot_hz": m.get("overshoot")}

    def _journal(self) -> None:
        """The controller's new entries into the 7-day write log, a water target with the steering's reason."""
        j = self.controller.journal
        if not j:
            return
        for e in j:
            reason = self.coord.steer.target_reason if e["item"] == "target" else None
            self.coord.write_log.add(e["ts"], e["item"], e["action"], e["value"], e["dry_run"], reason)
        j.clear()
        self.coord.write_log_save()

    def _schedule_pulse(self, now: float, at: float | None) -> None:
        """Recompute the target when a step-down pulse or its pause ends (not only on a new reading)."""
        if at == self._pulse_at:
            return
        if self._pulse_timer:
            self._pulse_timer()
            self._pulse_timer = None
        self._pulse_at = at
        if at is not None:
            self._pulse_timer = async_call_later(self.hass, max(1.0, at - now + 0.5), self._on_pulse)

    @staticmethod
    def _hhmmss(t: float) -> str:
        return dt_util.as_local(dt_util.utc_from_timestamp(t)).strftime("%H:%M:%S")

    def _schedule_aim(self, now: float, kind: str) -> None:
        """Frequency control: recompute exactly when an aimed target is due before a check, and when it ends
        (readings come only every ~5 s)."""
        at = None
        if kind in MOVE_KINDS and self.coord.steer.clock.known(now):
            a = self.coord.steer.clock.aim
            if a is not None and a.chk is not None and now < a.chk + AFTER_S:
                at = a.chk - LEAD_S if now < a.chk - LEAD_S else a.chk + AFTER_S + 0.5
            else:
                nxt = self.coord.steer.clock.next_check(now + LATEST_S)
                at = nxt - LEAD_S if nxt is not None else None
        if at is not None and self._aim_at is not None and abs(at - self._aim_at) < 0.5:
            return
        if self._aim_timer:
            self._aim_timer()
            self._aim_timer = None
        self._aim_at = at
        if at is not None:
            self._aim_timer = async_call_later(self.hass, max(0.5, at - now), self._on_aim)

    @callback
    def _on_aim(self, _now=None) -> None:
        self._aim_timer, self._aim_at = None, None
        self.update_target()

    @callback
    def _on_pulse(self, _now=None) -> None:
        self._pulse_timer, self._pulse_at = None, None
        self.update_target()

