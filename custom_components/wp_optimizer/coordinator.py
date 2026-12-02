"""Holds settings, runs the weekly fit and the periodic replan, notifies entities."""
from __future__ import annotations

import asyncio
from datetime import datetime, time as dtime, timedelta
import logging
import math
import time as _time
from typing import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import (async_call_later, async_track_state_change_event,
                                         async_track_time_change)
from homeassistant.util import dt as dt_util

from .capacity import FREQ_STEPS, AltState, ReadingOffset, capacity_kw, fit_capacity, freq_limit, learn_steps
from .const import (FITTED_KEYS, NUM_BY_KEY, NUMBERS, PERIODS, SELECTS, SRC_ALT, SRC_HEAT, SRC_PRICE, SRC_TARGET_SET,
                    SRC_DEFROST, SRC_ELEC, SRC_FORCE, SRC_FREQ, SRC_INLET, SRC_MODEL, SRC_OUT_HP, SRC_OUTLET, SRC_PIPE, SRC_PUMP,
                    SRC_HUMIDITY, SRC_IRR, SRC_OUTDOOR, SRC_ROOM, SRC_VALVE, SRC_WIND,
                    SRC_WEATHER, SWITCHES, TIMES, NO_REPLAN)
from .control import ControlSettings, Controller, Now, Want
from .defrost_plan import plan_defrost
from .defrost import (DefrostLedger, DefrostTracker, DeltaTOffset, combine, rate_per_h as defrost_rate, defrost_hours, fit_defrost, fit_defrost_hourly,
                      net_heat_kw, replay)
from .discovery import resolve
from .frost import BELOW_MIN, DEFROST_NEAR_K, MIN_HEAT_MIN, IntervalRecorder, fit_frost, line, minutes_to_next, replay_intervals
from .history import fetch_rows, fetch_rows_5min, fetch_state_timeline, power_factor, source_kind
from .power import EnergyRate
from .hp_tables import lookup
from .hp_tables_data import TABLES
from .inputs import WIND_TO_KMH, build_steps, fill_irr_slow, parse_forecast, parse_prices
from .model import FitResult, Params, fit_all, heat_at, smooth_irr
from .model import qmin_at
from .observer import BiasObserver, RoomFilter
from . import openmeteo, pricefc
from .modelhist import ModelHistory
from .optimizer import Plan, Settings, optimise, saving_per_k_day
from .checkctl import AFTER_S, LATEST_S, LEAD_S, CheckClock
from .freqctl import FreqEstimator, Model as FreqModel
from .target import (DEEP_KINDS, Decision, EARLY_MAX_S, HOLD_KINDS, MOVE_KINDS, STEADY_KINDS, HzAvg, HzCorrection, Live, MoveLog, Pulse,
                     TargetSettings, decide, early_lead_s, hz_for, planned_target)

_LOGGER = logging.getLogger(__name__)
FIT_FETCH_DAYS = 400          # hourly statistics fetched for the fit (it uses the last fit_days heating days of them)
DEFROST_REPLAY_DAYS = 30      # state history (kept ~10 days by the recorder) replayed for defrosts, at most
OUTLET_WINDOW_S = 60          # the outlet readings of this long count for choosing an aimed target
OUTLET_KNOWN_S = 30           # ... once they cover at least this long
CLOCK_SETTLE_MIN = 5         # learn the check clock from steps this long after a start (a defrost's restart included)
ROOM_SETTLE_S = 180          # first plan after start-up waits this long (room averages settle)


MIN_FETCH_S = 60              # external forecasts are fetched at every plan, at most once a minute
REFINE_S = 15                 # a refinement of the target while holding is sent at most this often
TICK_MIN = 5                  # tick every 5 min, 30 s before the mark (xx:04:30, xx:09:30, ...)
FIT_FALLBACK_H = 36                                  # learn anyway when no new prices arrived for this long


def _float(hass: HomeAssistant, eid: str | None) -> float | None:
    st = hass.states.get(eid) if eid else None
    try:
        v = float(st.state)
    except (AttributeError, TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


class WpoCoordinator:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass, self.entry = hass, entry
        self.settings: dict = {n.key: n.default for n in NUMBERS}
        self.settings.update({k: dtime.fromisoformat(v[1]) for k, v in TIMES.items()})
        self.settings.update({k: v[2] for k, v in SELECTS.items()})
        self.settings.update({k: v[1] for k, v in SWITCHES.items()})
        self.plan: Plan | None = None
        self._prev_steps: list = []                    # previous plan: covers the last seconds before a new plan starts
        self.plan_at: datetime | None = None
        self.plan_message = "not run yet"
        self.saving_k_day: float | None = None
        self.fit: FitResult | None = None
        self.fit_at: datetime | None = None
        self._fit_tried = 0.0                        # last fit attempt (also a failed one), for the fallback
        self.fit_missing: list[str] = []
        self._listeners: list[Callable[[], None]] = []
        self._entities: dict = {}
        self._lock = asyncio.Lock()
        self._unsubs: list[Callable[[], None]] = []
        self._replan_timer: Callable[[], None] | None = None
        self._last_plan = 0.0
        self._price_end: float | None = None           # end of the price list seen (fit when it grows)
        self._fit_due = False
        self.table_key: str | None = None
        self.table_reason = "not resolved yet"
        self._start_ts: float | None = None
        self._started = _time.time()                  # integration start: the room sensor may still be settling
        self._was_running = False
        self._pulse = Pulse()                        # step-down pulses: at most 2 min, then 1 min at the hold
        self._pulse_timer = None
        self._pulse_at: float | None = None
        self._hz_avg = HzAvg(30.0)                   # 30-s mean frequency (the reading alternates between two values)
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
        self.hz_corr = HzCorrection()                # measured / modelled heat (drift on top of the fit), for frequency control
        self._hz_key: list | None = None             # the heat-per-Hz model the correction was learned against
        self._target_changed_at = 0.0
        self._defrost_end: float | None = None
        self._was_defrost = False
        self.target_now: int | None = None
        self.target_reason = "not computed yet"
        self.target_info: dict = {}
        self.observer = BiasObserver()
        self.room_filter = RoomFilter()               # the room temperature the plan starts from
        self.defrost_ledger = DefrostLedger()          # expected against actual defrosts per hour
        self._rh_hourly: dict[int, float] = {}         # hourly humidity from the fit's statistics (for older intervals)
        self._ledger_ts: float | None = None
        self._outlets: list[tuple[float, float]] = []  # outlet readings of the last minute (frequency control)
        self.capacity: dict | None = None           # learned frequency-limit capacity, set by Apply fit
        self.reading_offset = ReadingOffset()       # heat pump reading − real outdoor, per alternative-sensor state
        self.alt = AltState()                       # actual alternative-sensor state (judged from the reading)
        self.alt_reported: str | None = None        # what the switch (HeishaMon) reports
        self._cap_in_use = False
        self._irr_slow: tuple | None = None          # (ts, 3 h smoothed irradiance at ts)
        self._sources: dict | None = None
        self.defrost = DefrostTracker()
        self.defrost_model: dict | None = None
        self.defrost_hist = DefrostTracker()
        self.defrost_hourly: dict | None = None
        self.frost = IntervalRecorder()
        self.frost_hist = IntervalRecorder()
        self.frost_model: dict | None = None
        self.next_defrost_min: float | None = None
        self.defrost_advice: dict = {}
        self.defrost_rule: dict = {}                 # the manual's deice rule at the real outdoor temperature, live
        self.controller = Controller()
        self.control_last: list = []                 # commands of the last decision (sent in mode on, else would-send)
        self._was_live = False
        self._below_since: float | None = None
        self.net_heat: float | None = None
        self.cop_now: float | None = None              # measured: net heat / electricity over 15 min (space heating only)
        self._cop_win: list[tuple[float, float, float]] = []
        self.dt_offset = DeltaTOffset()
        self._force_call_ts: float | None = None
        self._meters: dict[str, EnergyRate] = {}
        self._unavailable: dict[str, float] = {}
        self._weather_fallback: str | None = None
        self._pfc: tuple | None = None                # (checked ts, hourly price forecast, ETag)
        self._price_note = ""
        self._om: tuple | None = None                 # (fetched ts, forecast, current) from Open-Meteo
        self.dhw_now = False
        from homeassistant.helpers.storage import Store
        self._store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.defrost")
        self._hist_store = Store(hass, 1, f"wp_optimizer.{entry.entry_id}.history")   # 5-min model history
        self.mhist = ModelHistory()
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
            st = self.hass.states.get(eid) if eid else None
            bad = st is None or str(st.state).lower() in ("unknown", "unavailable", "none", "")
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
        if any(k in self._unavailable for k in (SRC_PUMP, SRC_OUTLET, SRC_INLET)) or self.net_heat is None:
            reduced.append("net heat unavailable: HeishaMon heat sensor used")
        if SRC_HEAT in self._unavailable:
            reduced.append("heat output unavailable: bias correction and defrost costs pause")
        if SRC_ELEC in self._unavailable:
            reduced.append("power consumption unavailable: defrost electricity not recorded")
        age = self.plan_age_min()
        stale = self.plan_stale()
        if stale:
            reduced.append("plan stale or missing: " + self.plan_message)
        state = "no plan" if stale else ("degraded" if unav or reduced else "ok")
        return state, {"unavailable_since": unav, "reduced": reduced,
                       "plan_age_min": None if age is None else round(age, 1), "plan_stale": stale}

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
    def set_setting(self, key: str, value, replan: bool = True) -> None:
        self.settings[key] = value
        if key in NO_REPLAN:
            if replan:                                 # a test setting: apply at once, no new plan
                self.update_target()
            return
        if replan and self.settings["mode"] != "off":
            if self._replan_timer:
                self._replan_timer()
            self._replan_timer = async_call_later(self.hass, 5, self._delayed_replan)

    async def _delayed_replan(self, _now=None) -> None:
        self._replan_timer = None
        await self.async_replan()

    def params(self) -> Params:
        return Params(**{f.removeprefix("p_"): self.settings[f] for f in self.settings if f.startswith("p_")})

    def resolve_table(self) -> None:
        """Pick the capacity table: selected model, or 'auto' from the HeishaMon model sensor."""
        choice = self.settings["hp_model"]
        if choice == "none":
            self.table_key, self.table_reason = None, "off: min/max heat output settings are used"
        elif choice != "auto":
            self.table_key, self.table_reason = choice, "selected by hand"
        else:
            eid = self.sources.get(SRC_MODEL)
            st = self.hass.states.get(eid) if eid else None
            raw = st.state if st else None
            key = lookup(raw)
            self.table_key = key
            if key:
                self.table_reason = f"auto: {eid} reports {raw}"
            elif not eid:
                self.table_reason = "auto: no model sensor configured; min/max heat output settings are used"
            else:
                self.table_reason = f"auto: model '{raw}' has no table; min/max heat output settings are used"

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
        while out and abs(out[-1][0] - 1) < 0.03 and abs(out[-1][1] - 1) < 0.05:
            out.pop()                                  # trailing steps already at steady state
        return [(round(h, 3), round(e, 3)) for h, e in out]

    @callback
    def _on_room(self, event) -> None:
        """The room sensor came back (e.g. Node-RED reconnecting after a restart): replan at once."""
        new = event.data.get("new_state")
        if new is None or new.state in ("unknown", "unavailable"):
            return
        if self.plan is None or "room temperature unavailable" in (self.plan_message or ""):
            self.hass.async_create_task(self.async_replan())

    def defrost_now(self) -> bool:
        """The defrost advice says: now (the deice rule at the real temperature, or the planned moment)."""
        if (self.defrost_rule or {}).get("defrosting"):
            return False
        if (self.defrost_rule or {}).get("due"):
            return True
        fa = (self.defrost_advice or {}).get("force_at")
        return fa is not None and fa <= _time.time() < fa + 900 and self.ice_seen()

    def ice_seen(self) -> bool:
        """A planned (early) defrost only when the coil shows ice: the outdoor pipe within
        DEFROST_NEAR_K of the deice line at the real temperature. A steady pipe far above the line
        means little ice, and a forced defrost there only costs heat."""
        r = self.defrost_rule or {}
        pipe, lim = r.get("pipe"), r.get("line_real")
        return pipe is not None and lim is not None and pipe - lim <= DEFROST_NEAR_K

    @callback
    def _control(self, now: float, step: dict | None) -> None:
        """Steer the heat pump (mode on) or record what would be sent (mode shadow)."""
        mode = self.settings["mode"]
        if mode == "off":
            self.control_last = []
            return
        live = mode == "on"
        if live != self._was_live:
            self.controller = Controller()           # a clean start when going live (or back)
            self._was_live = live
        src, hass, s = self.sources, self.hass, self.settings
        items = tuple(k for k, key, sw in (("target", SRC_TARGET_SET, "control_target"), ("alt", SRC_ALT, "control_alt"),
                                           ("defrost", SRC_DEFROST, "control_defrost")) if src.get(key) and s[sw])
        cur = Now(target=_float(hass, src.get(SRC_TARGET_SET)),
                  alt=None if self.alt.state is None else self.alt.state == "on",
                  defrosting=bool(self._defrost()))
        want = Want(target=self.target_now if step is not None and self.target_now is not None else None,
                    alt=(step or {}).get("alt_sensor"), defrost_now=self.defrost_now())
        cs = ControlSettings(t_low=s["target_low"], flow_max=s["flow_max"], fallback_target=s["fallback_target"], items=items)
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
            else:
                call = ("switch", "turn_on", {"entity_id": src[SRC_DEFROST]})
            _LOGGER.info("Steering the heat pump: %s %s.%s %s", item, call[0], call[1], call[2])
            hass.async_create_task(hass.services.async_call(call[0], call[1], call[2], blocking=False))

    def _check_deice_rule(self, now: float, running: bool, dfr, pipe: float | None, t_real: float | None) -> None:
        """The service manual's deice rule, evaluated with the REAL outdoor temperature: after more than
        35 min of heating, a defrost once the outdoor pipe has been below the line for 3 min. With a
        lowered (alternative) outdoor reading the heat pump's own rule comes too late; this says when."""
        lim = line(t_real) if t_real is not None else None
        if running and not dfr and pipe is not None and lim is not None and pipe < lim:
            if self._below_since is None:
                self._below_since = now
        else:
            self._below_since = None
        starts = [x for x in (self._start_ts, self._defrost_end) if x is not None]
        heating_min = (now - max(starts)) / 60 if running and starts else 0.0
        below_min = (now - self._below_since) / 60 if self._below_since else 0.0
        self.defrost_rule = {"pipe": pipe, "line_real": None if lim is None else round(lim, 1), "real_outdoor": t_real,
                             "below_line_min": round(below_min, 1), "heating_min": round(heating_min, 1),
                             "due": bool(running and not dfr and heating_min > MIN_HEAT_MIN and below_min >= BELOW_MIN),
                             "defrosting": bool(dfr)}

    def _last_defrost_end(self) -> float | None:
        """End of the most recent defrost (live, or from the recorded events), if within 12 h."""
        if self._defrost_end:
            return self._defrost_end
        ends = [e["ts"] + e.get("dur_min", 8.0) * 60 for e in self.defrost_hist.events + self.defrost.events if "ts" in e]
        last = max(ends, default=None)
        return last if last and _time.time() - last < 12 * 3600 else None

    def freq_steps(self) -> list | None:
        """The compressor's frequency steps: known for the model, else learned by the applied fit."""
        known = FREQ_STEPS.get(self.table_key or "")
        return known or [tuple(x) for x in (self.capacity or {}).get("steps") or []] or None

    def _set_capacity(self, steps: list) -> None:
        """Learned maximum output per step, from the frequency limit at the expected heat-pump reading
        (real forecast + learned offset), without and (if the switch is a source) with the alternative sensor."""
        cap = self.capacity
        fs = self.freq_steps()
        self._cap_in_use = bool(cap and cap.get("levels") and fs and self.sources.get(SRC_OUT_HP))
        if not self._cap_in_use:
            return
        has_alt = bool(self.sources.get(SRC_ALT))
        off, on = self.reading_offset.value["off"], self.reading_offset.value["on"]
        for st in steps:
            q_off = capacity_kw(cap, freq_limit(fs, st.t_out + off), st.t_out)
            if q_off is None:
                continue
            q_on = capacity_kw(cap, freq_limit(fs, st.t_out + on), st.t_out) if has_alt else None
            st.qmax_off = q_off if has_alt else None
            st.qmax = max(q_off, q_on or 0.0)

    def opt_settings(self) -> Settings:
        s, step = self.settings, int(self.settings["step_min"])
        return Settings(below_min_penalty=s["below_min_penalty"],
                        terminal_below=s["terminal_below"], flow_min=s["flow_min"], flow_max=s["flow_max"],
                        min_on_steps=max(1, math.ceil(s["min_on"] / step)),
                        min_off_steps=max(1, math.ceil(s["min_off"] / step)),
                        start_penalty=s["start_penalty"], levels=int(s["levels"]),
                        table=TABLES.get(self.table_key) if self.table_key else None,
                        capacity_learned=self._cap_in_use,
                        alt_above_kw=s["alt_above_kw"] if self._cap_in_use and self.sources.get(SRC_ALT) else None,
                        cop_from_table=s["cop_source"] == "table",
                        ramp=self.build_ramp(step), lowload=bool(s["lowload"]), minload_margin=s["minload_margin"],
                        defrost=self.defrost_model)

    def target_settings(self) -> TargetSettings:
        s = self.settings
        return TargetSettings(start_boost=s["start_boost"], soft_below=s["soft_below"], step_down=s["step_down"],
                              minload_margin=s["minload_margin"], t_low=s["target_low"],
                              t_high=s["flow_max"], control=s["control_by"])

    def _min_freq(self) -> float | None:
        if self.settings["soft_freq"] > 0:
            return float(self.settings["soft_freq"])
        mf = self.fit.min_freq if self.fit else None
        return mf if mf is not None and math.isfinite(mf) else None

    @callback
    def _on_call_service(self, event) -> None:
        data = event.data
        if data.get("service") not in ("turn_on", "toggle", "press"):
            return
        ids = (data.get("service_data") or {}).get("entity_id") or []
        ids = [ids] if isinstance(ids, str) else list(ids)
        targets = {self.sources.get(SRC_DEFROST), self.sources.get(SRC_FORCE)} - {None}
        if targets & set(ids):
            self._force_call_ts = _time.time()

    def _forced(self) -> bool:
        if self._force_call_ts is not None and _time.time() - self._force_call_ts <= 300:
            return True
        if self.sources.get(SRC_FORCE) == self.sources.get(SRC_DEFROST):
            return False                              # the same switch: its state is the defrost itself
        st = self.hass.states.get(self.sources.get(SRC_FORCE) or "")
        if st is None:
            return False
        if st.domain == "button":                      # state is the last press time
            try:
                return _time.time() - dt_util.parse_datetime(st.state).timestamp() <= 300
            except (AttributeError, TypeError, ValueError):
                return False
        return st.state == "on"

    def _defrost_state(self) -> bool | None:
        """True / False, or None when a defrost source is set but its state is unknown."""
        eid = self.sources.get(SRC_DEFROST)
        if not eid:
            return False
        st = self.hass.states.get(eid)
        if st is None or str(st.state).lower() in ("unknown", "unavailable", "none", ""):
            return None
        return str(st.state).lower() not in ("off", "inactive", "false", "0")

    def _defrost(self) -> bool:
        return bool(self._defrost_state())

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

    def _cop(self, now: float, total: float | None, elec: float | None) -> float | None:
        """Heat / electricity over the last 15 minutes of space heating, to 0.1."""
        win = [w for w in self._cop_win if now - w[0] <= 900]
        if total is not None and elec is not None and total >= 0 and not self.dhw_now:
            win.append((now, total, elec))
        self._cop_win = win
        e = sum(w[2] for w in win)
        if len(win) < 5 or win[-1][0] - win[0][0] < 300 or e / len(win) <= 0.15:
            return None
        return round(min(10.0, sum(w[1] for w in win) / e), 1)

    @callback
    def update_target(self, _event=None) -> None:
        """Recompute the water target from the current plan step and the live heat pump state."""
        src, hass = self.sources, self.hass
        freq = _float(hass, src.get(SRC_FREQ))
        heat = self._kw(SRC_HEAT)
        if freq is not None:
            running = freq > 1
        else:                       # without a frequency: HeishaMon's heat (positive also in the reversed defrost run,
            running = heat is not None and heat > 0.2      # when the compressor does run; the calculated heat is negative)
        now = _time.time()
        wst = hass.states.get(src.get(SRC_WEATHER) or "")
        t_out_now = None
        try:
            t_out_now = float(wst.attributes.get("temperature")) if wst else None
        except (TypeError, ValueError):
            pass
        pump, t_o, t_i = _float(hass, src.get(SRC_PUMP)), _float(hass, src.get(SRC_OUTLET)), _float(hass, src.get(SRC_INLET))
        dfr = self._defrost()
        self.dt_offset.sample(now, pump, t_o, t_i, running, dfr)
        total = net_heat_kw(pump, t_o, t_i, self.dt_offset.offset if self.dt_offset.hours >= 0.5 else 0.0)
        vst = hass.states.get(src.get(SRC_VALVE) or "")
        self.dhw_now = vst is not None and str(vst.state).lower() == "tank"
        ast = hass.states.get(src.get(SRC_ALT) or "")
        self.alt_reported = ("on" if str(ast.state).lower() == "on" else "off") if ast is not None and ast.state not in (
            "unknown", "unavailable") else None
        reading, real = _float(hass, src.get(SRC_OUT_HP)), _float(hass, src.get(SRC_OUTDOOR))
        alt_state = self.alt.update(reading, real, self.reading_offset.value, self.alt_reported) if src.get(SRC_ALT) else "off"
        self.reading_offset.sample(now, reading, real, alt_state)
        self.net_heat = None if total is None else (0.0 if self.dhw_now else total)   # heat into the house
        # heat into the house for the live models: calculated (flow × ΔT: negative while defrosting, 0 while
        # heating the tank); HeishaMon's heat sensor only without pump flow, outlet or inlet (it reports the
        # defrost's reversed run as positive heat)
        house_heat = self.net_heat if self.net_heat is not None else heat
        self.observer.sample(now, house_heat, t_out_now)
        self.room_filter.sample(now, house_heat, t_out_now)
        elec = self._kw(SRC_ELEC)
        self.mhist.sample(now, self.net_heat, elec, self.dhw_now)
        self.cop_now = self._cop(now, total, elec)
        q_live = total if total is not None else heat
        pipe = _float(hass, src.get(SRC_PIPE))
        t_frost = t_out_now if t_out_now is not None else _float(hass, src.get(SRC_OUTDOOR))   # the defrost rule follows the real temperature
        rh_live = self._humidity_now()
        self.frost.sample(now, running, dfr, self.dhw_now, pipe, t_frost, q_live, rh_live, freq if running else None)
        self.mhist.sample_hp(now, (freq or 0.0) if running else 0.0, pipe, bool(dfr))
        since_def = (now - self._defrost_end) / 60 if self._defrost_end else None
        self.next_defrost_min = minutes_to_next(self.frost_model, pipe, t_frost, q_live if running else None,
                                                since_def, rh_live)
        self._check_deice_rule(now, running, dfr, pipe, t_frost)
        if self.defrost.sample(now, dfr, q_live,
                               elec,
                               running, t_out_now, self._forced(), self.dhw_now):
            self._store.async_delay_save(self._stored, 30)
        dfr_now = self._defrost()
        # expected against actual defrosts (accuracy of the defrost model)
        if dfr_now and not self._was_defrost:
            self.defrost_ledger.actual(now)
        rh_now = rh_live
        if running and not dfr_now and not self.dhw_now and q_live is not None and q_live > 0.3 \
                and t_frost is not None and self.defrost_model and self._ledger_ts is not None:
            self.defrost_ledger.expected(now, defrost_rate(self.defrost_model, t_frost, q_live, rh_now), now - self._ledger_ts)
        self._ledger_ts = now
        if self._was_defrost and not dfr_now:
            self._defrost_end = now
        self._was_defrost = dfr_now
        if running and not self._was_running:
            self._start_ts = now
        if not running:
            self._start_ts = None
        self._was_running = running
        self.check_availability()
        since = (now - self._start_ts) / 60 if self._start_ts else None
        ts = self.target_settings()
        self._hz_avg.add(now, freq if running else 0.0)
        hz30 = self._hz_avg.mean(now) if running else freq       # diagnostics only
        # the real frequency: model prediction from the heat pump's current target and the outlet,
        # corrected by each reading (the reading alternates between two values around it)
        mf_now = self._min_freq()
        cap_now = freq_limit(self.freq_steps(), reading) if reading is not None else None
        by_freq = ts.control == "frequency"
        if running and freq is not None and freq > 1:
            fst = hass.states.get(src.get(SRC_FREQ) or "")
            rep_t, out_t = _float(hass, src.get(SRC_TARGET_SET)), _float(hass, src.get(SRC_OUTLET))
            # steady running: CLOCK_SETTLE_MIN after a start (the heat pump's own ramp is over within ~2-4 min),
            # or already running when the integration started. A defrost stops the compressor twice, so its
            # restart counts as a start too (~110 s before the defrost flag goes off).
            steady_run = since is not None and (since >= CLOCK_SETTLE_MIN or (self._start_ts or 0) - self._started < 120)
            trusted = steady_run and not dfr_now and not self.dhw_now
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
                    self.fest.p += 9.0
                self.fest.measure(now, freq)
        else:
            self.fest.reset(None)
            self.clock.forget()
            self.clock.aim = None
        hz1 = self.fest.x if running and self.fest.x is not None else freq
        hz_rate = self.fest.rate if running else None
        step = self.current_step()
        p = self.params()
        key = [round(p.hz_c, 4), round(p.hz_kw0, 5), round(p.hz_kw1, 6)]
        if key != self._hz_key:                       # a new fit: the old correction belongs to the old model
            if self._hz_key is not None:
                self.hz_corr = HzCorrection()
            self._hz_key = key
        t_step = (step or {}).get("t_out")
        q_step = (step or {}).get("q_set") or 0.0
        hz_want = hz_for(q_step, t_step, p, self.hz_corr.value) if q_step > 0 and t_step is not None else None
        early = None
        if ts.control == "frequency" and running and q_step > 0 and hz1 is not None:
            nxt = self.step_at(now + EARLY_MAX_S)
            if nxt is not None and step is not None and nxt.get("ts") != step.get("ts") and (nxt.get("q_set") or 0) > 0:
                mf = self._min_freq()
                low_next = nxt.get("mode") == "low" or (nxt.get("mode") is None and nxt["q_set"] <= self._qmin_now(nxt) + ts.minload_margin)
                hz_next = mf if (low_next and mf is not None) else hz_for(nxt["q_set"], nxt.get("t_out", t_step), p, self.hz_corr.value)
                left = self._step_end(step) - now
                lead = early_lead_s(hz1, hz_next, ts.hz_band)
                if 0 < left <= lead:            # the ramp centred on the step boundary
                    early, step, q_step, t_step = nxt, nxt, nxt["q_set"], nxt.get("t_out", t_step)
                    hz_want = hz_for(q_step, t_step, p, self.hz_corr.value)
        test = self._test_check(now, running, step)
        test_hz = float(self.settings.get("test_freq") or 0.0) if test and ts.control == "frequency" else 0.0
        if test:                                      # test mode: the plan is ignored
            early = None
        if test_hz > 0 and step is not None and (step.get("q_set") or 0) > 0:
            # test mode with a test frequency: frequency control steers to it (the plan's heat is ignored)
            step = {**step, "mode": "normal"}
            hz_want = test_hz
        hz_cap = cap_now
        o_now = _float(hass, src.get(SRC_OUTLET))
        if o_now is not None:
            self._outlets = [(t, v) for t, v in self._outlets if now - t <= OUTLET_WINDOW_S] + [(now, o_now)]
        ovals = [v for _, v in self._outlets] or [o_now]
        # the range is only known once the readings cover OUTLET_KNOWN_S (after a restart: a margin is assumed)
        o_known = o_now is not None and len(self._outlets) >= 6 and now - self._outlets[0][0] >= OUTLET_KNOWN_S
        live = Live(outlet=o_now, running=running, freq=hz1, min_freq=self._min_freq(),
                    defrost=self._defrost_state() is not False,        # unknown → leave the target alone
                    current=_float(hass, src.get(SRC_TARGET_SET)), deep_ok=self._pulse.ok(now, ts),
                    hz_want=hz_want, hz_cap=hz_cap, freq_rate=hz_rate, prev_kind=self._kind, move_level=self._level,
                    model=self.fmodel, est=self.fest, sent=self.target_now, kind_age=now - self._kind_t,
                    clock=self.clock, now=now,
                    outlet_lo=min(ovals) if o_known else None, outlet_hi=max(ovals) if o_known else None)
        qmn = self._qmin_now(step)
        d = decide(step, qmn, live, ts)
        if test_hz > 0:
            d = Decision(d.value, f"test {test_hz:.0f} Hz: {d.reason}", d.kind, d.level)
        elif test:
            d = self._test_decision(d, live, ts)
        value, reason = d.value, d.reason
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
                              (live.min_freq + 0.5) if minimum and live.min_freq is not None else live.hz_want)
            f, self.moves.finished = self.moves.finished, None
            if f and (f.get("secs") or 0) >= 15 and f.get("hz_end") is not None:
                f["observed_rate"] = round((f["hz_end"] - f["hz_start"]) / f["secs"] * 60.0, 1)
            self._schedule_aim(now, d.kind)
        # learn the heat per Hz in steady running (holding a frequency or the minimum load)
        steady = (running and not dfr_now and not self.dhw_now and since is not None and since >= 10 and hz1 is not None
                  and freq is not None and abs(freq - hz1) <= 1.5 and d.kind in STEADY_KINDS)
        t_real = t_out_now if t_out_now is not None else t_step
        if steady and t_real is not None:
            self.hz_corr.sample(now, house_heat, heat_at(p, hz1, t_real))
        else:
            self.hz_corr.pause()
        if value is not None:
            self.target_now = value
        self.target_reason = reason
        self._control(now, step)
        self.target_info = {"outlet": live.outlet, "compressor_freq": freq, "running": running,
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
                                     "last_stop": self._test_msg},
                            "recent_moves": [self._move_row(m) for m in self.moves.done[-10:]],
                            "freq_wanted": None if hz_want is None else round(hz_want, 1), "freq_cap": hz_cap,
                            "heat_per_hz_correction": round(self.hz_corr.value, 3),
                            "planned_heat_kw": (step or {}).get("q_set"), "planned_flow": (step or {}).get("flow"),
                            "min_heat_kw_now": round(qmn, 2), "defrost": live.defrost}
        self._notify()

    def _test_check(self, now: float, running: bool, step: dict | None) -> bool:
        """Test mode on and safe to go on; else switch it off with the reason."""
        s = self.settings
        if not s.get("test_mode"):
            self._test_since = None
            return False
        if s["mode"] != "on":
            return False
        if self._test_since is None:
            self._test_since, self._test_msg = now, None
        room = _float(self.hass, self.sources.get(SRC_ROOM))
        why = None
        if now - self._test_since > float(s["test_max_min"]) * 60:
            why = "time limit reached"
        elif room is not None and step and (room > (step.get("hmax") or (step.get("tmax") or 99) + 0.3)
                                           or room < (step.get("hmin") or (step.get("tmin") or -99) - 0.3)):
            why = f"room {room:.2f} °C left its range"
        elif not running and now - self._test_since > 120:
            why = "compressor not running"
        if why:
            self._test_msg = f"{dt_util.now().strftime('%H:%M')}: {why}"
            _LOGGER.warning("Test mode switched off: %s", why)
            self.settings["test_mode"] = False
            ent = self._entities.get("test_mode")
            if ent is not None:
                ent.async_write_ha_state()
            self._test_since = None
            return False
        return True

    def _test_decision(self, d, live: Live, ts: TargetSettings):
        """Test mode: send the test water target as set (whole degrees), so a controller can be tried
        from outside. Safety stays here: more than 2 K below the outlet at most 2 minutes, then
        1 minute at the outlet (the stop rule); never above the maximum water temperature; during
        defrost, planned off or a start the normal decision stands."""
        if d.kind in ("none", "off", "start") or live.outlet is None:
            return Decision(d.value, f"test: {d.reason}", d.kind, d.level)
        t = int(min(ts.t_high, max(ts.t_low, math.floor(float(self.settings["test_target"]) + 0.5))))
        # latched with a margin: the outlet reads in 0.25 K steps, so a single threshold flipped the target
        self._test_deep = live.outlet - t > (1.5 if self._test_deep else 2.0)
        if self._test_deep:
            if not live.deep_ok:
                return Decision(int(min(ts.t_high, math.floor(live.outlet + 0.5))),
                                f"test: pause at the outlet ({t} °C is more than 2 K below it)", "testpause")
            return Decision(t, f"test: water target {t} °C (more than 2 K below the outlet: at most 2 min)", "testdeep")
        return Decision(t, f"test: water target {t} °C", "testgap")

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

    def plan_age_min(self) -> float | None:
        return None if not self.plan_at else (dt_util.utcnow() - self.plan_at).total_seconds() / 60

    def plan_stale(self) -> bool:
        age = self.plan_age_min()
        return age is None or age > self.settings["plan_stale_min"]

    def current_step(self) -> dict | None:
        if not self.plan or not self.plan.steps or self.plan_stale():
            return None
        return self.step_at(_time.time())

    def step_at(self, now: float) -> dict | None:
        """The plan step at this time. A plan made just before a quarter hour starts at it; until
        then the step of the previous plan stays in force (else the first step)."""
        if not self.plan or not self.plan.steps:
            return None
        steps = self.plan.steps
        dt = (steps[1]["ts"] - steps[0]["ts"]) if len(steps) > 1 else 900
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
        dt = (self._step_ts(steps[1]) - self._step_ts(steps[0])) if len(steps) > 1 else 900
        return self._step_ts(st) + dt

    def _qmin_now(self, step: dict | None) -> float:
        p = self.params()
        return qmin_at(p, (step or {}).get("t_out", 5.0))

    def start(self) -> None:
        self._started = _time.time()
        ids = [self.sources.get(k) for k in (SRC_FREQ, SRC_OUTLET, SRC_HEAT, SRC_DEFROST, SRC_INLET, SRC_PUMP, SRC_ELEC,
                                             SRC_FORCE, SRC_VALVE, SRC_PIPE, SRC_OUT_HP)]
        ids = [i for i in ids if i]
        if ids:
            self._unsubs.append(async_track_state_change_event(self.hass, ids, self.update_target))
        if self.sources.get(SRC_ROOM):                   # replan as soon as the room temperature is back
            self._unsubs.append(async_track_state_change_event(self.hass, [self.sources[SRC_ROOM]], self._on_room))
        self._unsubs.append(async_track_time_change(self.hass, self._tick, minute=list(range(TICK_MIN - 1, 60, TICK_MIN)),
                                                    second=30))
        self._unsubs.append(async_track_time_change(self.hass, self._on_quarter, minute=[0, 15, 30, 45], second=0))
        self._unsubs.append(self.hass.bus.async_listen("call_service", self._on_call_service))
        self._unsubs.append(async_call_later(self.hass, 60, self._first))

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
        await self.async_fit(apply=False)
        await self.async_replan()

    def _stored(self) -> dict:
        return {**self.defrost.to_dict(), "dt_offset": self.dt_offset.offset, "dt_offset_hours": self.dt_offset.hours,
                "history": self.defrost_hist.to_dict(), "hourly": self.defrost_hourly,
                "frost": self.frost.to_dict(), "frost_history": self.frost_hist.to_dict(),
                "defrost_ledger": self.defrost_ledger.to_dict(),
                "capacity": self.capacity, "reading_offset": self.reading_offset.to_dict(),
                "bias": {"kw": self.observer.bias_kw, "history": self.observer.history, "ts": _time.time()},
                "price_end": self._price_end, "hz_corr": round(self.hz_corr.value, 4), "hz_model": self._hz_key, "moves": self.moves.done,
                "fmodel": self.fmodel.to_dict()}

    def update_defrost_model(self) -> None:
        """Replayed history + live events (exact) combined with the long hourly history."""
        events = self.defrost_hist.events + self.defrost.events
        exposure = dict(self.defrost_hist.exposure)
        for k, v in self.defrost.exposure.items():
            exposure[k] = exposure.get(k, 0.0) + v
        self.defrost_model = combine(fit_defrost(events, exposure), self.defrost_hourly)
        rh_h = self._rh_hourly
        self.frost_model = fit_frost(self.frost_hist.intervals + self.frost.intervals,
                                     rh_at=(lambda ts: rh_h.get(int(ts) // 3600)) if rh_h else None)
        if self.defrost_model and self.frost_model and self.frost_model["frosting"] >= 5:
            self.defrost_model = {**self.defrost_model, "pipe": self.frost_model,
                                  "source": self.defrost_model.get("source", "") + " + pipe frost model (rate)"}

    async def async_learn_defrost_history(self) -> None:
        """Replay the recorder's state history (up to the fit window, before live recording started)."""
        end_ts = self.defrost.started or _time.time()
        end = dt_util.utc_from_timestamp(end_ts)
        start = end - timedelta(days=DEFROST_REPLAY_DAYS)
        try:
            tl = await fetch_state_timeline(self.hass, self.sources, start, end, self.sources.get(SRC_WEATHER))
            self.defrost_hist = await self.hass.async_add_executor_job(replay, tl, end_ts)
            self.frost_hist = await self.hass.async_add_executor_job(replay_intervals, tl, end_ts)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Replaying defrost history failed: %s", err)

    def _record_history(self) -> None:
        """5-minute row for model research (own storage, written at most hourly; flushed on shutdown)."""
        src, hass = self.sources, self.hass
        if self.mhist.close(_time.time(), _float(hass, src.get(SRC_ROOM)), _float(hass, src.get(SRC_OUTDOOR)),
                            _float(hass, src.get(SRC_WIND)), _float(hass, src.get(SRC_IRR)),
                            self._humidity_now()) is not None:
            self._hist_store.async_delay_save(self.mhist.to_dict, 3600)

    async def async_load(self) -> None:
        try:
            self.mhist = ModelHistory.from_dict(await self._hist_store.async_load())
        except Exception as err:  # noqa: BLE001 - research data only: start a fresh history
            _LOGGER.warning("Model history could not be loaded: %s", err)
        data = await self._store.async_load() or {}
        self.defrost = DefrostTracker.from_dict(data)
        self.defrost_hist = DefrostTracker.from_dict(data.get("history"))
        self.defrost_hourly = data.get("hourly")
        self.frost = IntervalRecorder.from_dict(data.get("frost"))
        self.frost_hist = IntervalRecorder.from_dict(data.get("frost_history"))
        self.defrost_ledger = DefrostLedger(data.get("defrost_ledger"))
        self.dt_offset.offset = float(data.get("dt_offset", 0.0))
        self.dt_offset.hours = float(data.get("dt_offset_hours", 0.0))
        self.capacity = data.get("capacity")
        self.reading_offset = ReadingOffset(data.get("reading_offset"))
        self._price_end = data.get("price_end")
        try:
            v = data.get("hz_corr", 1.0)
            # the bands of v0.21-0.22 were learned against a line through zero: start again from 1
            if not isinstance(v, list) and isinstance(data.get("hz_model"), list):
                self.hz_corr = HzCorrection(min(1.25, max(0.8, float(v))))
                self._hz_key = data["hz_model"]
        except (TypeError, ValueError):
            pass
        if isinstance(data.get("moves"), list):
            self.moves = MoveLog(done=data["moves"])
        self.fmodel.load(data.get("fmodel"))
        bias = data.get("bias") or {}
        if bias and _time.time() - float(bias.get("ts", 0)) < 12 * 3600:   # a restart keeps the correction
            self.observer.bias_kw = float(bias.get("kw", 0.0))
            self.observer.history = [tuple(h) for h in bias.get("history", [])][-48:]
        self.update_defrost_model()

    async def _tick(self, _now=None) -> None:
        self._record_history()
        self.refresh_sources()
        self.update_defrost_model()
        self._store.async_delay_save(self._stored, 60)
        local = dt_util.now()
        last = max(self.fit_at.timestamp() if self.fit_at else 0.0, self._fit_tried)
        if self._fit_tried and _time.time() - last > FIT_FALLBACK_H * 3600:
            _LOGGER.info("No new prices for %d h: fitting anyway", FIT_FALLBACK_H)
            await self.async_fit(apply=None)
        if self.settings["mode"] != "off" and self._replan_due(local):
            await self.async_replan()
        else:
            self.update_target()

    def _replan_due(self, local: datetime) -> bool:
        """Replan on the clock: 30 s before every multiple of the replan interval past midnight (with
        15 min: xx:14:30 for the step from xx:15, so its decision applies on the quarter hour), or to catch up when the
        last plan is older than the interval (e.g. a tick was skipped)."""
        every = max(TICK_MIN, int(self.settings["replan_min"]))
        on_slot = (local.hour * 60 + local.minute + 1) % every < TICK_MIN   # e.g. xx:14:30 for the plan from xx:15
        return on_slot or _time.time() - self._last_plan >= every * 60 + 60

    # ------------------------------------------------------------ replan
    async def async_replan(self) -> None:
        if self.settings["mode"] == "off":
            self.plan_message = "mode is off"
            self._notify()
            return
        async with self._lock:
            self._last_plan = _time.time()
            try:
                await self._replan()
            except Exception as err:  # noqa: BLE001 - report every failure on the sensor
                _LOGGER.exception("Replan failed")
                self.plan_message = f"error: {err}"
            self.update_target()
        if self._fit_due:                              # new prices: fit (and apply, if switched on), then replan
            self._fit_due = False
            await self.async_fit(apply=None)

    def _new_prices(self, prices: list) -> None:
        """Learning: a fit is due when the price list reaches 3 h or more further than before
        (the next day's prices published). The first list seen after a restart only sets the mark."""
        end = max((e if e is not None else s) for s, e, _ in prices)
        if self._price_end is not None and end > self._price_end + 3 * 3600:
            self._fit_due = True
            _LOGGER.info("New prices up to %s: fit due", dt_util.utc_from_timestamp(end))
        self._price_end = end if self._price_end is None else max(self._price_end, end)

    @callback
    def _on_quarter(self, _now=None) -> None:
        """On the quarter hour the step of the plan made 30 s earlier takes over: apply it now."""
        self.update_target()

    async def _price_forecast(self) -> list | None:
        """Price forecast, checked at every plan with a conditional request (only downloaded when it
        changed); the last one is kept up to a day if the site cannot be reached."""
        now = _time.time()
        if self._pfc and now - self._pfc[0] < MIN_FETCH_S:   # several replans in a row (settings changes)
            return self._pfc[1]
        import aiohttp
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        headers = {"If-None-Match": self._pfc[2]} if self._pfc and self._pfc[2] else {}
        try:
            async with async_get_clientsession(self.hass).get(
                    pricefc.URL, headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as r:
                if r.status == 304 and self._pfc:
                    self._pfc = (now, self._pfc[1], self._pfc[2])
                    return self._pfc[1]
                r.raise_for_status()
                fc = pricefc.parse(await r.json(content_type=None))
                etag = r.headers.get("ETag")
        except Exception as err:  # noqa: BLE001 - plan up to the last known price
            _LOGGER.warning("Price forecast failed: %s", err)
            return self._pfc[1] if self._pfc and now - self._pfc[0] < 86400 else None
        if not fc:
            return None
        self._pfc = (now, fc, etag)
        return fc

    async def _open_meteo(self) -> tuple | None:
        """(forecast, current) from Open-Meteo, fetched at every plan; on failure the last one is
        used for up to 6 h, then None."""
        now = _time.time()
        if self._om and now - self._om[0] < MIN_FETCH_S:     # several replans in a row (settings changes)
            return self._om[1], self._om[2]
        import aiohttp
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        try:
            async with async_get_clientsession(self.hass).get(
                    openmeteo.URL, params=openmeteo.query(self.hass.config.latitude, self.hass.config.longitude),
                    timeout=aiohttp.ClientTimeout(total=20)) as r:
                r.raise_for_status()
                fc, cur = openmeteo.parse(await r.json())
        except Exception as err:  # noqa: BLE001 - fall back to the weather entity
            _LOGGER.warning("Open-Meteo forecast failed: %s", err)
            if self._om and now - self._om[0] < 6 * 3600:
                return self._om[1], self._om[2]
            return None
        if not any(x[1] is not None for x in fc):
            return None
        self._om = (now, fc, cur)
        return fc, cur

    def _humidity_now(self) -> float | None:
        """Outdoor relative humidity now: the humidity source, else the weather entity's attribute."""
        v = _float(self.hass, self.sources.get(SRC_HUMIDITY))
        if v is None:
            wst = self.hass.states.get(self.sources.get(SRC_WEATHER) or "")
            try:
                v = float(wst.attributes.get("humidity")) if wst and wst.attributes.get("humidity") is not None else None
            except (TypeError, ValueError):
                v = None
        return v

    async def _weather(self):
        """(hourly forecast, current (temperature, wind km/h, None)), or None without any outdoor
        temperature (then plan_message says why)."""
        src, hass = self.sources, self.hass
        if self.settings.get("forecast_source") == "open_meteo":
            om = await self._open_meteo()
            if om is not None:
                self._weather_fallback = None
                fc, cur = om
                if cur[0] is None:
                    first = next(x for x in fc if x[1] is not None)
                    cur = (first[1], first[2], None, first[4] if len(first) > 4 else None)
                rh_src = _float(self.hass, self.sources.get(SRC_HUMIDITY))
                if rh_src is not None:                   # the measured humidity now (the forecast takes over after)
                    cur = (*cur[:3], rh_src)
                return fc, cur
        wid = src[SRC_WEATHER]
        try:
            resp = await hass.services.async_call("weather", "get_forecasts", {"entity_id": wid, "type": "hourly"},
                                                  blocking=True, return_response=True)
            items = ((resp or {}).get(wid) or {}).get("forecast") or []
        except Exception as err:  # noqa: BLE001 - plan with current weather instead
            _LOGGER.warning("Hourly forecast from %s failed: %s", wid, err)
            items = []
        wst = hass.states.get(wid)
        wattr = dict(wst.attributes) if wst else {}
        unit = wattr.get("wind_speed_unit")
        fc = parse_forecast(items, unit)
        cw = wattr.get("wind_speed")
        t_cur = wattr.get("temperature")
        self._weather_fallback = None
        if not fc and t_cur is None:                   # weather fully unavailable: use an outdoor sensor
            for key in (SRC_OUTDOOR, SRC_OUT_HP):
                t_cur = _float(hass, src.get(key))
                if t_cur is not None:
                    self._weather_fallback = f"no weather: outdoor from {src.get(key)}, held flat"
                    break
            if t_cur is None:
                self.plan_message = "no outdoor temperature: weather and outdoor sensors unavailable"
                return None
        elif not fc:
            self._weather_fallback = "no hourly forecast: current weather held flat"
        if self.settings.get("forecast_source") == "open_meteo" and self._weather_fallback is None:
            self._weather_fallback = f"Open-Meteo unavailable: forecast from {wid}"
        rh_now = _float(hass, src.get(SRC_HUMIDITY))
        if rh_now is None:
            try:
                rh_now = float(wattr["humidity"]) if wattr.get("humidity") is not None else None
            except (TypeError, ValueError):
                rh_now = None
        current = (t_cur,
                   None if cw is None else float(cw) * WIND_TO_KMH.get(unit or "km/h", 1.0), None, rh_now)
        return fc, current

    async def _replan(self) -> None:
        src, hass = self.sources, self.hass
        wait = ROOM_SETTLE_S - (_time.time() - self._started)
        if self.plan is None and wait > 0:             # after a restart the room average can read low for a while
            self.plan_message = f"start-up: waiting {wait / 60:.0f} min for the room temperature to settle"
            if not self._replan_timer:
                self._replan_timer = async_call_later(hass, wait + 2, self._delayed_replan)
            return
        room = _float(hass, src.get(SRC_ROOM))
        if room is None:
            self.plan_message = f"room temperature unavailable ({src.get(SRC_ROOM)})"
            return
        freq = _float(hass, src.get(SRC_FREQ))
        if freq is not None:
            on0 = freq > 1
        else:
            heat = self._kw(SRC_HEAT)
            on0 = heat is not None and heat > 0.2

        weather = await self._weather()
        if weather is None:
            return
        fc, current = weather

        pst = hass.states.get(src[SRC_PRICE])
        tz = dt_util.get_default_time_zone()
        now = dt_util.now()
        prices = parse_prices(dict(pst.attributes) if pst else {}, tz, now)
        if not prices:
            self.plan_message = f"no price list found in the attributes of {src[SRC_PRICE]}"
            return
        self._new_prices(prices)
        known_end, self._price_note = None, ""
        if self.settings.get("price_forecast"):
            pfc = await self._price_forecast()
            if pfc:
                prices, known_end, _shift = pricefc.extend(prices, pfc)
            else:
                self._price_note = ", price forecast unavailable"
        steps = build_steps(now, self.settings, prices, fc, current, tz, PERIODS, known_end)
        if len(steps) < 4:
            self.plan_message = f"only {len(steps)} steps with a known price"
            return
        self.resolve_table()
        self._set_capacity(steps)
        p, s = self.params(), self.opt_settings()
        st0 = steps[0]
        # smoothed irradiance: carried from replan to replan (after a restart it starts at the
        # current value, and is fully settled after a few hours)
        start = None
        if self._irr_slow is not None:
            ts_prev, f_prev = self._irr_slow
            start = smooth_irr(f_prev, st0.irr, max(0.0, st0.ts - ts_prev) / 3600)
        fill_irr_slow(steps, start)
        self._irr_slow = (st0.ts, st0.irr if start is None else start)
        if self.settings["bias_gain"] > 0:
            self.observer.update(p, _time.time(), room, st0.wind, st0.irr, self.settings["bias_gain"],
                                 self.settings["bias_max"], self.settings["bias_window_min"] / 60,
                                 irr_slow=st0.irr_slow)
        else:
            self.observer.reset()
        p.internal_gain += self.observer.bias_kw
        start = self.room_filter.update(p, _time.time(), room, st0.wind, st0.irr, float(self.settings["room_filter"]),
                                        irr_slow=st0.irr_slow)
        plan = await hass.async_add_executor_job(optimise, p, s, steps, start, on0)
        ts = self.target_settings()
        mf = self._min_freq()
        for st in plan.steps:
            st["water_target"] = planned_target(st, qmin_at(p, st["t_out"]), ts)
            if st.get("mode") == "low" and mf is not None:
                st["hz"] = round(mf)                    # minimum load is the minimum frequency by definition
        loss = self.settings["frost_cop_loss"]
        self.defrost_advice = plan_defrost(plan.steps, _time.time(), self._last_defrost_end(), self.next_defrost_min,
                                           s.defrost, loss) if s.defrost and loss > 0 else {}
        self._prev_steps = self.plan.steps if self.plan else []
        self.plan, self.plan_at = plan, dt_util.utcnow()
        hours = len(steps) * steps[0].dt_h
        self.plan_message = plan.message if not plan.ok else (
            f"ok, {hours:g} h" + ("" if fc else ", no weather forecast (current values held)") + self._price_note
            + (f", {sum(st.price_est for st in steps) * steps[0].dt_h:g} h on forecast prices"
               if any(st.price_est for st in steps) else ""))
        avg_price = sum(st.price for st in steps) / len(steps)
        self.saving_k_day = saving_per_k_day(p, s, steps[0].t_out, steps[0].target, avg_price)

    # ------------------------------------------------------------ fit
    async def async_fit(self, apply: bool | None) -> None:
        """apply: True/False, or None = follow the 'Apply fit automatically' switch."""
        self._fit_tried = _time.time()
        try:
            src = dict(self.sources)
            choice, used = self.settings["heat_source"], "heishamon"
            if choice in ("auto", "net"):
                net_src = {**src, SRC_HEAT: "sensor.wpo_net_heat_power"}
                net_rows, _ = await fetch_rows(self.hass, net_src, FIT_FETCH_DAYS)
                enough = sum(1 for r in net_rows if r.get("q") is not None) >= 120
                if choice == "net" or enough:
                    src, used = net_src, "net"
            # far enough back to find the window's heating days (at the start of a season: last spring)
            rows, self.fit_missing = await fetch_rows(self.hass, src, FIT_FETCH_DAYS)
            self._rh_hourly = {int(r["ts"]) // 3600: r["rh"] for r in rows if r.get("rh") is not None}
            rows5 = await fetch_rows_5min(self.hass, src)
            # defrosts: replay recent state history, detect defrost hours in the long-term statistics
            await self.async_learn_defrost_history()
            self.defrost_hourly = await self.hass.async_add_executor_job(fit_defrost_hourly, rows)
            self.update_defrost_model()
            self._store.async_delay_save(self._stored, 10)
            dh = {int(e["ts"]) // 3600 for e in self.defrost_hist.events + self.defrost.events} | defrost_hours(rows)
            dts = [e["ts"] for e in self.defrost_hist.events + self.defrost.events]
            self.resolve_table()                       # right after a restart no plan has looked it up yet
            table = TABLES.get(self.table_key) if self.table_key else None
            fit = await self.hass.async_add_executor_job(fit_all, rows, self.params(), rows5, dh, dts, table,
                                                         int(self.settings["fit_days"]))
            fit.message += f"; heat measured with {used}"
            if src.get(SRC_OUT_HP) and src.get(SRC_FREQ):
                cap_rows, _ = await fetch_rows(self.hass, src, 1100)
                known = FREQ_STEPS.get(self.table_key or "")
                fs = known or await self.hass.async_add_executor_job(learn_steps, cap_rows)
                fit.capacity = await self.hass.async_add_executor_job(fit_capacity, cap_rows, fs) or {}
                if fs:
                    fit.capacity.update(steps=fs, steps_source="known for the model" if known else "learned from the history")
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

    @callback
    def apply_fit(self) -> bool:
        if not self.fit or not self.fit.ok:
            return False
        # the bias is kept: a fit averages a year of heating days, so it does not take over what the bias
        # learned in the last days (replayed: keeping it cut the 6 h room forecast error 0.138 → 0.123 K)
        for k in FITTED_KEYS:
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
            self._store.async_delay_save(self._stored, 5)
        self._notify()
        return True
