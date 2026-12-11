"""Live control: each heat-pump reading is measured (net heat, measured COP, the alternative-sensor state, the
histories, starts and defrosts), the water target is decided from the plan step, and the heat
pump is steered (mode on) or what would be sent is recorded (shadow). A mixin of WpoCoordinator (coordinator.py)."""
from __future__ import annotations

from dataclasses import dataclass
import logging
import math
import time as _time

from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .capacity import ALT_HOLD_S, alt_need, alt_reading, freq_limit
from .checkctl import AFTER_S, LATEST_S, LEAD_S
from .config import CFG
from .const import (SRC_ALT, SRC_DEFROST, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_HUMIDITY, SRC_INLET, SRC_IRR, SRC_OUT_HP, SRC_OUTDOOR, SRC_OUTLET,
                    SRC_BOILER_ACTIVE, SRC_HEATER_CAP, SRC_HEATER_ON, SRC_HEATER_OUTDOOR, SRC_HEATER_SET, SRC_HP_PRESSURE, SRC_HP_SWITCH, SRC_PUMP_SPEED, SRC_MODEL, SRC_PIPE, SRC_PUMP, SRC_PUMP_DUTY,
                    SRC_ROOM, SRC_TARGET_SET, SRC_VALVE, SRC_WEATHER, SRC_WIND)
from .control import ControlSettings, Controller, Now, Want
from .defrost import OFFSET_MIN_H, net_heat_kw
from .freqctl import EARLY_MAX_S, MOVE_KINDS, ONSET_VAR, HzCorrection, early_lead_s, hz_for
from .heaterctl import BOOST_K as HEATER_BOOST_K, DEFAULT_KW as HEATER_DEFAULT_KW, OUTDOOR_FREE_C, model_heater_kw
from .measured_history import source_kind
from .model import drop_step, heat_at, local_air, unit_of, water_reading, water_step
from .power import EnergyRate
from .target import DEEP_KINDS, HOLD_KINDS, MIN_AIM_HZ, STEADY_KINDS, Decision, Live, TargetSettings, decide, ramp_ended
from .util import RUNNING_HZ, _float, _is_unknown, _running

# the parts of the coordinator log under its name, as before the split into modules
_LOGGER = logging.getLogger(__name__.rpartition(".")[0] + ".coordinator")
_LIVE = CFG["live"]
OUTLET_WINDOW_S = _LIVE["outlet_window_s"]  # the outlet readings of this long count for choosing an aimed target
OUTLET_KNOWN_S = _LIVE["outlet_known_s"]    # ... once they cover at least this long
OUTLET_KNOWN_N = _LIVE["outlet_known_n"]    # ... with at least this many readings
CLOCK_SETTLE_MIN = _LIVE["clock_settle_min"]  # learn the check clock from steps this long after a start (a defrost's restart included)
STARTED_RUNNING_S = _LIVE["started_running_s"]  # already running within this of the integration start: steady too
REFINE_S = _LIVE["refine_s"]                # a refinement of the target while holding is sent at most this often
STEADY_MIN = _LIVE["steady_min"]            # heat per Hz learned from this long after a start ...
STEADY_HZ_TOL = _LIVE["steady_hz_tol"]      # ... while the reading is within this of the estimate
MOVE_MIN_S = _LIVE["move_min_s"]            # a move this long or longer gets its observed rate
COP_WINDOW_S = _LIVE["cop_window_s"]        # measured COP over this long ...
COP_MIN_SAMPLES = _LIVE["cop_min_samples"]  # ... from this many readings ...
COP_MIN_SPAN_S = _LIVE["cop_min_span_s"]    # ... covering this long ...
COP_MIN_ELEC_KW = _LIVE["cop_min_elec_kw"]  # ... with a mean electricity above this
COP_MAX = _LIVE["cop_max"]
   # kPa/Hz: the high pressure at another frequency
HZ_LIMIT_MAX = 90.0                                   # Hz: top of the power limit's range without the heat pump's own limit
WATER_PUMP_MIN = CFG["house"]["water_pump_min_lpm"]   # l/min: the outlet shows the house's water from this flow
DROP_OFF_KW = CFG["fit"]["heating_kw"]
BOILER_ACTIVE_MIN = CFG["hybrid"]["active_min"]      # heat below this counts as off for the drop after the heat stops ...
DROP_OFF_MIN = CFG["house"]["off_drop_live_min"]  # ... once it lasted this long (minutes: a defrost does not count)


@dataclass
class Measured:
    """What _measure read, for the decision and target_info."""
    now: float
    freq: float | None
    running: bool
    t_out_now: float | None        # the weather entity's current temperature
    unsafe: bool                   # defrosting, or the defrost state unknown
    house_heat: float | None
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
    hz_rate: float | None
    hz_want: float | None
    hz_cap: float | None
    by_freq: bool
    test: bool
    test_hz: float
    qmn: float


class LiveMixin:
    @callback
    def update_target(self, _event=None) -> None:
        """Recompute the water target from the current plan step and the live heat pump state."""
        m = self._measure()
        x = self._decide(m)
        self.target_info = self._target_attrs(m, x)
        self._notify()

    def _measure(self) -> Measured:
        """Read the heat pump: net heat, measured COP, the alternative-sensor state, the histories,
        and the start and defrost tracking."""
        src, hass = self.sources, self.hass
        freq = _float(hass, src.get(SRC_FREQ))
        heat = self._kw(SRC_HEAT)
        running = _running(freq, heat)
        if freq is None and heat is None:          # no reading (HeishaMon reconnecting, HA starting): the compressor's
            running = self._was_running            # state is unknown, not a stop or a start (4 Dec 11:00:49)
        now = _time.time()
        wst = hass.states.get(src.get(SRC_WEATHER) or "")
        t_out_now = None
        try:
            t_out_now = float(wst.attributes.get("temperature")) if wst else None
        except (TypeError, ValueError):
            pass
        pump_raw, t_o, t_i = _float(hass, src.get(SRC_PUMP)), _float(hass, src.get(SRC_OUTLET)), _float(hass, src.get(SRC_INLET))
        self.flow_zero.sample(now, pump_raw, _float(hass, src.get(SRC_PUMP_SPEED)), freq)   # the sensor's zero at pump stops
        pump = self.flow_zero.corrected(now, pump_raw)  # every model uses the corrected flow (measured_history.FlowZero)
        dstate = self._defrost_state()          # True / False / None (source set, state unknown)
        dfr = dstate is True
        unsafe = dstate is not False            # defrosting or unknown: no learning, the target is left alone
        self.dt_offset.sample(now, pump, t_o, t_i, running, unsafe)
        total = net_heat_kw(pump, t_o, t_i, self.dt_offset.offset if self.dt_offset.hours >= OFFSET_MIN_H else 0.0)
        vst = hass.states.get(src.get(SRC_VALVE) or "")
        self.dhw_now = vst is not None and str(vst.state).lower() == "tank"
        ast = hass.states.get(src.get(SRC_ALT) or "")
        self.alt_reported = ("on" if str(ast.state).lower() == "on" else "off") if ast is not None and ast.state not in (
            "unknown", "unavailable") else None
        reading, real = _float(hass, src.get(SRC_OUT_HP)), _float(hass, src.get(SRC_OUTDOOR))
        if src.get(SRC_ALT):                      # the two readings expected now (fitted on the window, with sun and wind)
            p, irr_now, wind_now = self.params(), _float(hass, src.get(SRC_IRR)), _float(hass, src.get(SRC_WIND))
            self.alt.update(reading, real, {"off": local_air(p, irr_now, wind_now),
                                            "on": self.alt_expect(real) - real if real is not None else 0.0},
                            self.alt_top108() or self.alt_reported, now=now, trusted=self.alt_top108() is not None)
        self.outdoor_air = self.outdoor_air_now(real, t_out_now, _float(hass, src.get(SRC_IRR)), _float(hass, src.get(SRC_WIND)))
        self.heat_power = total                    # Heat power: all heat into the water, the tank included (signed)
        self.house_heat_power = None if total is None else (0.0 if self.dhw_now else total)      # into the house
        self.hot_water_heat_power = None if total is None else (total if self.dhw_now else 0.0)  # into the tank
        # heat into the house for the live models: calculated (flow × ΔT: negative while defrosting, 0 while
        # heating the tank); HeishaMon's heat sensor only without pump flow, outlet or inlet (it reports the
        # defrost's reversed run as positive heat)
        house_heat = self.house_heat_power if self.house_heat_power is not None else heat
        bn = self.boiler_now()
        all_heat = house_heat                      # into the house from both sources (the boiler's is not
        if bn and bn["on"] and all_heat is not None:   # measured: its planned heat); the heat pump's alone stays
            all_heat += bn["heat_kw"]              # house_heat (heat per Hz)
        bact = _float(hass, src.get(SRC_BOILER_ACTIVE))
        self.mhist.sample_boiler(now, None if bn is None and not self.settings.get("hybrid") else
                                 (bn["heat_kw"] if bn and bn["on"] else 0.0), bact)
        if bact is not None and bact > BOILER_ACTIVE_MIN and not (bn and bn["on"]):
            all_heat = None                        # the boiler heats unplanned (its own thermostat): heat unknown
        self._track_drop(now, all_heat)
        # into the heating water: without the heat of a room source (pellet stove, airco), which goes into the room
        room_src = bn["heat_kw"] if bn and bn["on"] and bn.get("room") else 0.0
        water_heat = None if all_heat is None else all_heat - room_src
        wo = self.water_off(now)                        # the models take the water corrected for the sensors' offset
        self.water_corrected = {"flow": None if t_o is None else t_o - wo, "inlet": None if t_i is None else t_i - wo,
                                "lpm": pump, "water_offset_k": wo,
                                "flow_zero_lpm": round(self.flow_zero.offset(now), 3), "flow_factor": self.flow_zero.gain}
        self.heat_counters.sample(now, total, running, dfr, self.dhw_now)   # incl. the tank; < 0: cooling or a defrost
        self.mhist.sample_water(now, self.water_corrected["flow"], self.water_corrected["inlet"], pump)
        self._track_water(now, water_heat, pump, None if t_o is None else t_o - wo, None if t_i is None else t_i - wo,
                          dfr or unsafe, _float(hass, src.get(SRC_ROOM)))
        # the Other heat sources' heat into the room (heatsources.py): with the heat pump's into the bias observer and
        # the room filter, so the bias does not learn it (the plan has it in its steps); unknown while on: a gap
        oh = self.sample_heat_sources(now, t_out_now)
        room_heat = None if all_heat is None or oh is None else all_heat + oh
        self.observer.sample(now, room_heat, t_out_now)
        self.room_filter.sample(now, room_heat, t_out_now)
        elec = self._kw(SRC_ELEC)
        self.elec_now = elec
        self.fitted_track(now, running, self.elec_now, self.heat_power)   # unit factors; fitted model in shadow (unit_factors)
        self.mhist.sample(now, self.house_heat_power, elec, self.dhw_now, self.heat_power)
        self.cop_now = self._cop(now, total, elec)
        pipe = _float(hass, src.get(SRC_PIPE))
        self.mhist.sample_hp(now, (freq or 0.0) if running else 0.0, pipe, dfr, reading,
                             (self.alt.state == "on") if src.get(SRC_ALT) and self.alt.state in ("on", "off") else None)
        if self._was_defrost and not dfr:
            self._defrost_end = now
        self._was_defrost = dfr
        if running and not self._was_running:
            self._start_ts = now
        if not running:
            if self._was_running:
                self._stop_ts = now
            self._start_ts = None
        self._was_running = running
        self.check_availability()
        since = (now - self._start_ts) / 60 if self._start_ts else None
        return Measured(now=now, freq=freq, running=running, t_out_now=t_out_now, unsafe=unsafe,
                        house_heat=house_heat, reading=reading, since=since)

    def _decide(self, m: Measured) -> Decided:
        """The frequency estimate, the plan step (or, early, the next one), test mode, the decision with its moves,
        pulses and heat-per-Hz learning, and steering (_control)."""
        src, hass = self.sources, self.hass
        now, freq, running, unsafe, since = m.now, m.freq, m.running, m.unsafe, m.since
        reading, t_out_now, house_heat = m.reading, m.t_out_now, m.house_heat
        ts = self.target_settings()
        self._hz_avg.add(now, freq if running else 0.0)
        hz30 = self._hz_avg.mean(now) if running else freq       # diagnostics only
        # the real frequency: model prediction from the heat pump's current target and the outlet,
        # corrected by each reading (the reading alternates between two values around it)
        mf_now = self._min_freq()
        cap_now = freq_limit(self.freq_steps(), reading) if reading is not None else None
        by_freq = ts.control == "frequency"
        if running and freq is not None and freq > RUNNING_HZ:
            fst = hass.states.get(src.get(SRC_FREQ) or "")
            rep_t, out_t = _float(hass, src.get(SRC_TARGET_SET)), _float(hass, src.get(SRC_OUTLET))
            # steady running: CLOCK_SETTLE_MIN after a start (the heat pump's own ramp is over within ~2-4 min),
            # or already running when the integration started. A defrost stops the compressor twice, so its
            # restart counts as a start too (~110 s before the defrost flag goes off).
            steady_run = since is not None and (since >= CLOCK_SETTLE_MIN or (self._start_ts or 0) - self._started < STARTED_RUNNING_S)
            trusted = steady_run and not unsafe and not self.dhw_now
            lc = getattr(fst, "last_changed", None)
            onset = self.clock.reading(lc.timestamp() if lc is not None else now, freq,
                                       None if rep_t is None or out_t is None else rep_t - out_t, trusted)
            if self.fest.x is None:
                self.fest.reset(freq, now)
            else:
                # frequency control: the frequency only steps at the heat pump's checks, so no drift is
                # predicted between readings; a step that starts makes the estimate follow the readings at once
                self.fest.predict(now, self.fmodel, None if by_freq else rep_t, out_t, lo=mf_now, hi=cap_now)
                if onset:
                    self.fest.p += ONSET_VAR
                self.fest.measure(now, freq)
        else:
            self.fest.reset(None)
            if freq is not None:          # stopped; no reading yet (just after a restart) keeps a restored clock
                self.clock.forget()
            self.clock.aim = None
        hz1 = self.fest.x if running and self.fest.x is not None else freq
        hz_rate = self.fest.rate if running else None
        step = self.current_step()
        # load balancing: the model's correction (measured ÷ expected electricity) and the minimum load's electricity
        # are learned while the heat pump runs steadily (after its own start ramp, no defrost or hot water)
        steady_now = running and since is not None and since >= CLOCK_SETTLE_MIN and not unsafe and not self.dhw_now
        elec_of_hz = self._elec_of_hz(step, hz1 if running else None)   # the model's correction: measured ÷ expected at the frequency now
        exp_now = elec_of_hz(hz1) if running and hz1 is not None and hz1 > RUNNING_HZ else None
        self.plimit.sample(now, self.elec_now, exp_now, steady_now and (hz_rate is None or abs(hz_rate) < 1.0))
        mf_pl = self._min_freq()                      # the minimum load's electricity, learned at the minimum frequency
        self.plimit.learn_pmin(now, self.elec_now, steady_now and freq is not None and mf_pl is not None
                               and freq <= mf_pl + 1.0)
        p = self.params()
        key = list(unit_of(p).key())
        if key != self._hz_key:                       # new numbers (a new grid): the old correction belongs to the old ones
            if self._hz_key is not None:
                self.hz_corr = HzCorrection()
            self._hz_key = key
        t_step = (step or {}).get("t_out")
        q_step = (step or {}).get("q_set") or 0.0
        hz_want = (hz_for(q_step, t_step, p, self.hz_corr.value, (step or {}).get("flow"), (step or {}).get("rh"))
                   if q_step > 0 and t_step is not None else None)
        early = None
        if ts.control == "frequency" and running and q_step > 0 and hz1 is not None:
            # the next step through the same guards as the current one (min on / off time, the power limit): until
            # 0.28 the early ramp read it raw, so in the last minutes before a quarter hour the power limit was
            # bypassed (5 Dec 12:28: 800 W limit, 3.8 kW capped, then 6.4 kW / 46 Hz wanted ahead of 12:30)
            nxt = self._guard_power(self._guard_on_off(self.step_at(now + EARLY_MAX_S), now))
            if nxt is not None and step is not None and nxt.get("ts") != step.get("ts") and (nxt.get("q_set") or 0) > 0:
                mf = self._min_freq()
                low_next = nxt.get("mode") == "low" or (nxt.get("mode") is None and nxt["q_set"] <= self._qmin_now(nxt) + ts.minload_margin)
                hz_next = mf if (low_next and mf is not None) else hz_for(nxt["q_set"], nxt.get("t_out", t_step), p, self.hz_corr.value, nxt.get("flow"), nxt.get("rh"))
                left = self._step_end(step) - now
                lead = early_lead_s(hz1, hz_next, ts.hz_band)
                if 0 < left <= lead:            # the ramp centred on the step boundary
                    early, step, q_step, t_step = nxt, nxt, nxt["q_set"], nxt.get("t_out", t_step)
                    hz_want = hz_for(q_step, t_step, p, self.hz_corr.value, step.get("flow"), step.get("rh"))
        test = self._test_check(now, running, step)
        test_hz = float(self.settings.get("test_freq") or 0.0) if test and ts.control == "frequency" else 0.0
        if test:                                      # test mode: the plan is ignored
            early = None
        if test_hz > 0 and step is not None and (step.get("q_set") or 0) > 0:
            # test mode with a test frequency: frequency control steers to it (the plan's heat is ignored)
            step = {**step, "mode": "normal"}
            hz_want = test_hz
        hz_cap = cap_now
        # Power limit now as a frequency limit under the current conditions (powerlimit.py), next to the heat pump's own
        self.hz_power = None
        limit_w = self.power_limit_w()               # the lower of *Power limit now* and *Power limit for the plan*
        if limit_w > 0 and step is not None and not test:
            lo = mf_now if mf_now is not None else 0.0
            self.hz_power = self.plimit.hz_limit(limit_w, lo, cap_now if cap_now is not None else HZ_LIMIT_MAX,
                                                 self._elec_of_hz(step, hz1 if running else None))
            if self.hz_power is not None:
                # aimed half the controller's dead band below it (live 5 Dec: aimed at the limit itself it settled 1-2 Hz
                # above it, 3-14 % over; a whole band below, 6-18 % under it; the model was within ~5 % throughout)
                aim = max(lo, self.hz_power - ts.hz_band / 2)
                hz_cap = aim if hz_cap is None else min(hz_cap, aim)
                if hz_want is not None:
                    hz_want = min(hz_want, aim)
        o_now = _float(hass, src.get(SRC_OUTLET))
        if o_now is not None:
            self._outlets = [(t, v) for t, v in self._outlets if now - t <= OUTLET_WINDOW_S] + [(now, o_now)]
        ovals = [v for _, v in self._outlets] or [o_now]
        # the range is only known once the readings cover OUTLET_KNOWN_S (after a restart: a margin is assumed)
        o_known = o_now is not None and len(self._outlets) >= OUTLET_KNOWN_N and now - self._outlets[0][0] >= OUTLET_KNOWN_S
        live = Live(outlet=o_now, running=running, freq=hz1, min_freq=self._min_freq(),
                    defrost=unsafe,                                    # unknown → leave the target alone
                    current=_float(hass, src.get(SRC_TARGET_SET)), deep_ok=self._pulse.ok(now, ts),
                    hz_want=hz_want, hz_cap=hz_cap, freq_rate=hz_rate, prev_kind=self._kind, move_level=self._level,
                    model=self.fmodel, est=self.fest, sent=self.target_now, kind_age=now - self._kind_t,
                    clock=self.clock, now=now,
                    outlet_lo=min(ovals) if o_known else None, outlet_hi=max(ovals) if o_known else None,
                    since=since, outlet_rate=_rate(self._outlets), ramp_done=self._ramp_done)
        if not running:
            self._ramp_done = False
        elif not self._ramp_done and ramp_ended(live):
            self._ramp_done = live.ramp_done = True             # latched until the next start
        qmn = self._qmin_now(step)
        wo = self.water_off(now)                        # the plan's water is true; the heat pump reads it + the offset
        d = decide({**step, "flow": step["flow"] + wo} if step is not None and wo and step.get("flow") is not None else step,
                   qmn, live, ts)
        if step is not None and step.get("guard") and not test:
            d = Decision(d.value, f"{step['guard']}: {d.reason}", d.kind, d.level)
        if test_hz > 0:
            d = Decision(d.value, f"test {test_hz:.0f} Hz: {d.reason}", d.kind, d.level)
        elif test:
            d = self._test_decision(d, live, ts)
        value, reason = d.value, d.reason
        if (self.heater.want and not self._heater_on() and running and not unsafe and not test and value is not None
                and o_now is not None and self.settings.get("control_heater")):
            boost = min(float(ts.t_high), float(math.ceil(o_now + HEATER_BOOST_K)))
            if boost > value:                          # past the heat pump's heater start delta (it is at full output)
                value, reason = boost, f"{reason}; backup heater wanted: target outlet + {HEATER_BOOST_K:g} K to start it"
        if early is not None:
            reason = f"{reason} (early for {dt_util.as_local(dt_util.utc_from_timestamp(self._step_ts(early))).strftime('%H:%M')})"
        # at most one change a minute, but only for refinements while holding steady: starting or stopping
        # a move, a pulse and its end, a new push level and a new plan step always go through
        if (value is not None and self.target_now is not None and value != self.target_now
                and d.kind == self._kind and d.kind in HOLD_KINDS and now - self._target_changed_at < REFINE_S):
            value, reason = self.target_now, f"{reason} (next change within {REFINE_S} s)"
        if value is not None and value != self.target_now:
            self._target_changed_at = now
        if d.kind != self._kind:
            self._kind_t = now
        self._kind, self._level = d.kind, d.level
        self._schedule_pulse(now, self._pulse.update(now, d.kind in DEEP_KINDS, ts))
        if ts.control == "frequency":
            minimum = "minimum" in d.reason
            self.moves.update(now, d.kind, d.level, hz1,
                              (live.min_freq + MIN_AIM_HZ) if minimum and live.min_freq is not None else live.hz_want)
            f, self.moves.finished = self.moves.finished, None
            if f and (f.get("secs") or 0) >= MOVE_MIN_S and f.get("hz_end") is not None:
                f["observed_rate"] = round((f["hz_end"] - f["hz_start"]) / f["secs"] * 60.0, 1)
            self._schedule_aim(now, d.kind)
        # learn the heat per Hz in steady running (holding a frequency or the minimum load)
        steady = (running and not unsafe and not self.dhw_now and since is not None and since >= STEADY_MIN and hz1 is not None
                  and freq is not None and abs(freq - hz1) <= STEADY_HZ_TOL and d.kind in STEADY_KINDS)
        t_real = t_out_now if t_out_now is not None else t_step
        if steady and t_real is not None:
            rh_now = _float(self.hass, self.sources.get(SRC_HUMIDITY))
            self.hz_corr.sample(now, house_heat, heat_at(p, hz1, t_real, 1.0, o_now,
                                                         rh_now if rh_now is not None else (step or {}).get("rh")))
        else:
            self.hz_corr.pause()
        if value is not None:
            self.target_now = value
        self.target_reason = reason
        self._alt_decide(now, step, hz_want)
        self._pump_update(now, running, unsafe, step, test)
        self._hp_update(now, running, unsafe, step, test)
        self._heater_update(now, running, unsafe, step, test)
        self._control(now, step)
        return Decided(ts=ts, live=live, d=d, step=step, hz1=hz1, hz30=hz30, hz_rate=hz_rate, hz_want=hz_want,
                       hz_cap=hz_cap, by_freq=by_freq, test=test, test_hz=test_hz, qmn=qmn)

    def _target_attrs(self, meas: Measured, x: Decided) -> dict:
        """target_info: the diagnostics of this decision."""
        now, freq, running, since = meas.now, meas.freq, meas.running, meas.since
        ts, live, d, step, hz1, hz30, hz_rate = x.ts, x.live, x.d, x.step, x.hz1, x.hz30, x.hz_rate
        hz_want, hz_cap, by_freq, test, test_hz, qmn = x.hz_want, x.hz_cap, x.by_freq, x.test, x.test_hz, x.qmn
        return {"outlet": live.outlet, "compressor_freq": freq, "running": running,
               "guard": (step or {}).get("guard"),
               "minutes_since_start": None if since is None else round(since, 1),
               "min_freq": live.min_freq, "control_by": ts.control,
               "freq_estimate": None if hz1 is None else round(hz1, 1),
               "freq_estimate_sd": round(self.fest.p ** 0.5, 2) if running and self.fest.x is not None else None,
               "freq_30s": None if hz30 is None else round(hz30, 1),
               "freq_rate_per_min": None if hz_rate is None else round(hz_rate, 1),
               "check_clock": self.clock.info(now, self._hhmmss) if by_freq else None,
               "decision": d.kind,
               "test": {"on": test, "target": self.settings.get("test_target"), "freq": test_hz or None,
                        "minutes": round((now - self._test_since) / 60, 1) if self._test_since else None,
                        "max_minutes": self.settings.get("test_max_min") if test else None,
                        "last_stop": self._test_msg},
               "recent_moves": [self._move_row(m) for m in self.moves.done[-10:]],
               "freq_wanted": None if hz_want is None else round(hz_want, 1), "freq_cap": hz_cap,
               "heat_per_hz_correction": round(self.hz_corr.value, 3),
               "planned_heat_kw": (step or {}).get("q_set"), "planned_flow": (step or {}).get("flow"),
               "min_heat_kw_now": round(qmn, 2), "defrost": live.defrost,
               "power_limit": self._power_limit_info(step), "backup_heater": self._heater_info()}

    def _elec_of_hz(self, step: dict | None, hz_now: float | None = None):
        """Expected electricity (kW) at a compressor frequency now: the heat there (the heat per Hz with its correction)
        through the plan's model (planning.pel_model, ~8 %). The local power model fit (electricity per Hz and high
        pressure) was removed in step 7 with the other local heat-pump fits."""
        if step is None or step.get("t_out") is None:
            return lambda hz: None
        p, pel, t_out, corr = self.params(), self.pel_model(step), step["t_out"], self.hz_corr.value
        return lambda hz: pel(heat_at(p, hz, t_out, corr, step.get("flow"), step.get("rh")))

    def heater_kw(self) -> float:
        """The backup heater's power: the setting, else from the model code (heaterctl.model_heater_kw), else 3 kW."""
        kw = float(self.settings.get("heater_kw") or 0.0)
        if kw > 0:
            return kw
        cap = _float(self.hass, self.sources.get(SRC_HEATER_CAP))   # TOP147: the capacity set in the installer menu
        if cap is not None and cap > 0:
            return cap
        st = self.hass.states.get(self.sources.get(SRC_MODEL) or "")
        return model_heater_kw(st.state if st else None) or HEATER_DEFAULT_KW

    def _heater_free_now(self) -> bool | None:
        st = self.hass.states.get(self.sources.get(SRC_HEATER_SET) or "")
        v = str(st.state).lower() if st else None
        return True if v == "free" else False if v == "blocked" else None

    def _heater_on(self) -> bool:
        st = self.hass.states.get(self.sources.get(SRC_HEATER_ON) or "")
        return bool(st) and str(st.state).lower() in ("on", "true", "1")

    def _heater_update(self, now: float, running: bool, unsafe: bool, step: dict | None, test: bool) -> None:
        """The backup heater's wish (heaterctl.HeaterDecider), with Steer the backup heater on and a source for it."""
        self._heater_outdoor_update()
        if not self.settings.get("control_heater") or not self.sources.get(SRC_HEATER_SET) or test:
            self.heater.want, self.heater.reason = None, "not steered"
            self.heater.check(now, False)
            return
        room = self.room_filter.value if self.room_filter.value is not None else _float(self.hass, self.sources.get(SRC_ROOM))
        self.heater.update(now, step, room, self.heater_kw(), self.power_limit_w(),
                           self.elec_now, self._heater_on(), running, self.dhw_now, unsafe)
        was = self.heater.not_started
        self.heater.check(now, self._heater_on())
        if self.heater.not_started and not was:
            _LOGGER.warning("Backup heater free and wanted for %.0f minutes, but the heat pump has not started it: check "
                            "its heater delay time and start delta (HeishaMon SET21 / SET22)", (now - self.heater._wanted_off) / 60)

    def _heater_outdoor_update(self) -> None:
        """Heater on outdoor temp: its highest while the heater is steered (so the heat pump's outdoor rule never
        blocks it), your own value back when steering stops (remembered across a restart)."""
        eid = self.sources.get(SRC_HEATER_OUTDOOR)
        cur = _float(self.hass, eid)
        if not eid or cur is None:
            self.heater_outdoor_want = None
            return
        if self.settings.get("control_heater") and self.sources.get(SRC_HEATER_SET):
            if self.heater_outdoor_user is None and abs(cur - OUTDOOR_FREE_C) > 0.01:
                self.heater_outdoor_user = cur
                self._store.async_delay_save(self._stored, 1.0)
            self.heater_outdoor_want = float(OUTDOOR_FREE_C)
        elif self.heater_outdoor_user is not None:
            if abs(cur - self.heater_outdoor_user) <= 0.01:
                self.heater_outdoor_user, self.heater_outdoor_want = None, None   # put back
                self._store.async_delay_save(self._stored, 1.0)
            else:
                self.heater_outdoor_want = self.heater_outdoor_user
        else:
            self.heater_outdoor_want = None

    def _heater_info(self) -> dict | None:
        if not self.sources.get(SRC_HEATER_SET):
            return None
        return {"steered": bool(self.settings.get("control_heater")), "want": None if self.heater.want is None else
                ("free" if self.heater.want else "blocked"), "now": {True: "free", False: "blocked"}.get(self._heater_free_now()),
                "on": self._heater_on(), "kw": self.heater_kw(), "reason": self.heater.reason,
                "not_started": self.heater.not_started, "outdoor_temp_setting": _float(self.hass, self.sources.get(SRC_HEATER_OUTDOOR)),
                "outdoor_temp_yours": self.heater_outdoor_user}

    def power_limit_heat(self) -> float | None:
        """The heat (kW) at the live frequency limit from the power limit (None: not capped)."""
        hz = getattr(self, "hz_power", None)
        t_out = _float(self.hass, self.sources.get(SRC_OUTDOOR))
        if hz is None or t_out is None:
            return None
        return round(heat_at(self.params(), hz, t_out, 1.0, None, _float(self.hass, self.sources.get(SRC_HUMIDITY))), 2)

    def _power_limit_info(self, step: dict | None) -> dict | None:
        """Load balancing now (powerlimit.py): the limit, the electricity measured, the heat cap, the model's correction."""
        lim = self.power_limit_w()
        if lim <= 0:
            return None
        hz = getattr(self, "hz_power", None)
        return {"limit_w": lim, "elec_w": None if self.elec_now is None else round(self.elec_now * 1000),
                "capped": hz is not None or bool(self.plimit.off), "hz_limit": None if hz is None else round(hz, 1),
                "off": self.plimit.off, "model_correction": round(self.plimit.k, 3),
                "min_load_w": None if self.plimit.pmin_kw is None else round(self.plimit.pmin_kw * 1000),
                "power_per_hz": "plan model", "schedules_on": [e for e, _ in self.schedules_on_now()]}

    @callback
    def _control(self, now: float, step: dict | None) -> None:
        """Steer the heat pump (mode on) or record what would be sent (mode shadow)."""
        mode = self.settings["mode"]
        if mode == "off":
            self.control_last = []
            return
        live = self.steering_live()                  # mode on and the frequency limits known (else shadow)
        if live != self._was_live:
            self.controller = Controller()           # a clean start when going live (or back)
            self._was_live = live
        src, hass, s = self.sources, self.hass, self.settings
        items = tuple(k for k, key, sw in (("target", SRC_TARGET_SET, "control_target"), ("alt", SRC_ALT, "control_alt"))
                      if src.get(key) and s[sw])
        if src.get(SRC_PUMP_DUTY) and self.pump_want is not None:
            items += ("pump",)                       # steering, or back to the user's duty after it
        if src.get(SRC_HP_SWITCH) and self.hp_want is not None:
            items += ("hp",)                         # the stop in off steps, or on again after it
        if src.get(SRC_HEATER_SET) and s.get("control_heater") and self.heater.want is not None:
            items += ("heater",)
        if src.get(SRC_HEATER_OUTDOOR) and self.heater_outdoor_want is not None:
            items += ("heater_outdoor",)
        hst = hass.states.get(src.get(SRC_HP_SWITCH) or "")
        pw = self.pump_want or (None, False, None)
        cur = Now(target=_float(hass, src.get(SRC_TARGET_SET)),
                  alt=None if self.alt.state is None else self.alt.state == "on",
                  defrosting=self._defrost_state() is not False,        # unknown: never force one
                  pump=self.duty_seen(now),          # a stale HeishaMon duty is not someone else's change
                  hp_on=None if hst is None or str(hst.state) not in ("on", "off") else hst.state == "on",
                  heater_free=self._heater_free_now(), heater_outdoor=_float(hass, src.get(SRC_HEATER_OUTDOOR)),
                  outlet=_float(hass, src.get(SRC_OUTLET)), running=self._was_running)
        want = Want(target=self.target_now if step is not None and self.target_now is not None else None,
                    alt=self.alt_want, pump=pw[0], pump_urgent=pw[1],
                    hp_on=self.hp_want, heater_free=self.heater.want if s.get("control_heater") else None,
                    heater_outdoor=self.heater_outdoor_want)
        cs = ControlSettings(t_low=s["target_low"], flow_max=s["flow_max"], fallback_target=s["fallback_target"], items=items,
                             user_pump=getattr(self, "pump_base", None))
        cmds = self.controller.decide(now, want, cur, cs, dry=not live)
        if cmds:
            self.control_last = [{"ts": now, "item": i, "value": v, "sent": live} for i, v in cmds]
        if not live:
            return
        for item, value in cmds:
            if item == "target":
                call = ("number", "set_value", {"entity_id": src[SRC_TARGET_SET], "value": value})
            elif item == "alt":
                call = ("switch", "turn_on" if value else "turn_off", {"entity_id": src[SRC_ALT]})
            elif item == "pump":
                call = ("number", "set_value", {"entity_id": src[SRC_PUMP_DUTY], "value": value})
            elif item == "heater_outdoor":
                call = ("number", "set_value", {"entity_id": src[SRC_HEATER_OUTDOOR], "value": value})
            elif item == "heater":
                call = ("select", "select_option", {"entity_id": src[SRC_HEATER_SET], "option": "free" if value else "blocked"})
            elif item == "hp":
                call = ("switch", "turn_on" if value else "turn_off", {"entity_id": src[SRC_HP_SWITCH]})
                if value is False:
                    self.hp_off_by_us = True
                self._store.async_delay_save(self._stored, 1.0)
            else:
                continue
            _LOGGER.info("Steering the heat pump: %s %s.%s %s", item, call[0], call[1], call[2])
            self.count_command(now, item, value)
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
            self.drop = drop_step(self.drop, off, self.params(), (now - self._drop_ts) / 3600)
        self._drop_ts = now

    def _track_water(self, now: float, heat: float | None, pump: float | None, outlet: float | None,
                     inlet: float | None, unsafe: bool, room: float | None) -> None:
        """The heating water's excess over the room (model.water_step) for the plan's start: measured (the water's
        mean, model.water_reading, − room) while the pump moves water through the house (not defrosting, not
        heating the tank), else carried on by the model from the last measurement with the heat in (0 while the
        pump stands still or the tank heats). Also the pump flow while heating (pumping.loop_dt_table)."""
        p = self.params()
        measured = (pump is not None and pump >= WATER_PUMP_MIN and outlet is not None and room is not None
                    and not unsafe and not self.dhw_now)
        if measured and heat is not None and heat >= DROP_OFF_KW:
            self._lpm_heating = pump
        if measured:
            self.water_x = max(0.0, water_reading(p, outlet, inlet, heat) - room)
        elif self.water_x is not None and self._water_ts is not None:
            q_in = 0.0 if (self.dhw_now or heat is None or heat < 0) else heat
            self.water_x = water_step(p, self.water_x, q_in, max(0.0, now - self._water_ts) / 3600)[0]
        self._water_ts = now

    def _hz_of_step(self, st: dict, p) -> float:
        """The frequency a plan step wants: 0 off, the minimum frequency at minimum load, else from its heat."""
        q, t_out = st.get("q_set") or 0.0, st.get("t_out")
        if q <= 0 or t_out is None:
            return 0.0
        mf = self._min_freq()
        if st.get("mode") == "low" and mf is not None:
            return mf
        return hz_for(q, t_out, p, self.hz_corr.value, st.get("flow"), st.get("rh"))

    def _alt_decide(self, now: float, step: dict | None, hz_now: float | None) -> None:
        """alt_want: the alternative sensor on when the wanted frequency, now or in the plan's next hour, is above
        the limit the heat pump applies at its reading without the sensor (capacity.alt_need, AltDecider)."""
        src, hass = self.sources, self.hass
        fs = self.freq_steps()
        if not src.get(SRC_ALT) or step is None or not fs:
            self.alt_want = None
            self.alt_decider.reason = "no advice: needs the switch and the heat pump's reading as sources, the frequency steps and a plan"
            return
        p = self.params()
        cur = None if self.alt.state not in ("on", "off") else self.alt.state == "on"
        reading, real = _float(hass, src.get(SRC_OUT_HP)), _float(hass, src.get(SRC_OUTDOOR))
        irr, wind = _float(hass, src.get(SRC_IRR)), _float(hass, src.get(SRC_WIND))

        def expect(t_out, ir, wi, on):
            if t_out is None:
                return None
            return self.alt_expect(t_out) if on else t_out + local_air(p, ir, wi)
        r_off = reading if cur is False and reading is not None else expect(real, irr, wind, False)
        r_on = reading if cur is True and reading is not None else expect(real, irr, wind, True)
        hz = hz_now if hz_now is not None and (step.get("q_set") or 0) > 0 else self._hz_of_step(step, p)
        needs = [(now, alt_need(fs, hz, r_off, r_on))]
        t = self._step_end(step)
        while t < now + ALT_HOLD_S:
            st = self.step_at(t + 1.0)
            if st is None:
                break
            to = st.get("t_out")
            needs.append((t, alt_need(fs, self._hz_of_step(st, p), expect(to, st.get("irr"), st.get("wind"), False),
                                      expect(to, st.get("irr"), st.get("wind"), True))))
            t = self._step_end(st)
        self.alt_want = self.alt_decider.decide(now, cur, needs)
        self.alt_needs = needs

    def alt_expect(self, t_real: float | None) -> float | None:
        """The heat pump's outdoor reading with the alternative sensor on at a real outdoor temperature (the settings'
        offset + slope, capacity.alt_reading)."""
        return alt_reading(t_real, float(self.settings.get("alt_offset_k", -6.0)), float(self.settings.get("alt_slope", -0.16)))

    def alt_top108(self) -> str | None:
        """The sensor's state as the heat pump reports it ('on' / 'off'), when HeishaMon publishes TOP108 (its
        "Installer settings" topics are on): the read-only twin of the switch (binary_sensor with the switch's object
        id, "(readonly)") has a state then. Without it the switch shows only the last command. None: not published."""
        eid = self._alt_readonly_id()
        st = self.hass.states.get(eid) if eid else None
        return str(st.state) if st is not None and str(st.state) in ("on", "off") else None

    def _alt_readonly_id(self) -> str | None:
        self.sources                                  # noqa: B018  (refreshes the discovery once)
        sw = (self._sources or {}).get(SRC_ALT) or ""
        if not sw.startswith("switch."):
            return None
        return "binary_sensor." + sw.split(".", 1)[1]

    def _defrost_state(self) -> bool | None:
        """True / False, or None when a defrost source is set but its state is unknown."""
        eid = self.sources.get(SRC_DEFROST)
        if not eid:
            return False
        st = self.hass.states.get(eid)
        if _is_unknown(st):
            return None
        return str(st.state).lower() not in ("off", "inactive", "false", "0")

    def _kw(self, key: str) -> float | None:
        """Live kW of a power source: a W/kW sensor, or the rate of a Wh/kWh meter (S0)."""
        eid = self.sources.get(key)
        v = _float(self.hass, eid)
        if v is None:
            return None
        kind, f = source_kind(self.hass, eid)
        if kind == "power":
            return v * f
        rate = self._meters.setdefault(eid, EnergyRate())
        return rate.update(_time.time(), v * f)

    def outdoor_air_now(self, station: float | None, weather_t: float | None, irr: float | None,
                        wind: float | None) -> dict:
        """The air at the outdoor unit now (sensor *Outdoor air at the unit*, the panel's outdoor temperature): the
        station's temperature + the learned local shift (model.local_air: offset, sun, wind). Never the heat pump's
        own outdoor reading, which reads ~5 K low with the alternative sensor on: when the outdoor source is that
        reading, the weather entity's temperature is the base; without either, None."""
        src = self.sources
        own = bool(src.get(SRC_OUTDOOR)) and src.get(SRC_OUTDOOR) == src.get(SRC_OUT_HP)
        if station is not None and not own:
            base, kind = station, "station"
        elif weather_t is not None:
            base, kind = weather_t, "weather entity"
        else:
            return {"value": None, "base": None, "base_c": None, "offset_k": None}
        off = local_air(self.params(), irr, wind)
        return {"value": round(base + off, 2), "base": kind, "base_c": round(base, 2), "offset_k": round(off, 2)}

    def _cop(self, now: float, total: float | None, elec: float | None) -> float | None:
        """Heat / electricity over the last 15 minutes of space heating, to 0.1."""
        win = [w for w in self._cop_win if now - w[0] <= COP_WINDOW_S]
        if total is not None and elec is not None and total >= 0 and not self.dhw_now:
            win.append((now, total, elec))
        self._cop_win = win
        e = sum(w[2] for w in win)
        if len(win) < COP_MIN_SAMPLES or win[-1][0] - win[0][0] < COP_MIN_SPAN_S or e / len(win) <= COP_MIN_ELEC_KW:
            return None
        return round(min(COP_MAX, sum(w[1] for w in win) / e), 1)

    @staticmethod
    def _move_row(m: dict) -> dict:
        def hhmm(t):
            return dt_util.as_local(dt_util.utc_from_timestamp(t)).strftime("%H:%M:%S") if t else None
        return {"start": hhmm(m.get("start_ts")), "dir": m.get("dir"), "from_hz": m.get("hz_start"),
                "to_hz": m.get("hz_end"), "wanted_hz": m.get("want"), "seconds": m.get("secs"),
                "push_k": m.get("levels"), "overshoot_hz": m.get("overshoot")}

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
        if kind in MOVE_KINDS and self.clock.known(now):
            a = self.clock.aim
            if a is not None and a.chk is not None and now < a.chk + AFTER_S:
                at = a.chk - LEAD_S if now < a.chk - LEAD_S else a.chk + AFTER_S + 0.5
            else:
                nxt = self.clock.next_check(now + LATEST_S)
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


def _rate(pts: list) -> float | None:
    """K/min between the oldest and newest outlet reading of the window (None below 30 s of readings)."""
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < 30:
        return None
    return (pts[-1][1] - pts[0][1]) / ((pts[-1][0] - pts[0][0]) / 60.0)
