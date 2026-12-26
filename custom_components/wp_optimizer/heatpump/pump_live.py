"""The circulation pump, live: the calibration (button "Calibrate the pump") and the duty wanted per plan step (switch
"Steer the pump duty"). The curve and the choice are pure logic in models/pump_model.py. A part of WpoCoordinator
(part.py).

Calibration: once asked, it starts in mode on at the first moment the compressor is off and the plan keeps it off
for the whole calibration (about 37 minutes); it steps the max pump duty through a grid around the user's own
and returns to it. It stops (and returns to the user's duty) when the compressor starts, hot water or a defrost
begins, or the mode leaves on. The user's duty is stored first, so a restart in between puts it back.
 Steering: the user's own duty is kept as the base. Planned off (compressor off): the floor duty. Running or about to
run: the duty for the plan's pump flow (the plan chooses it per step: step_physics.pump_choice). Hot water, defrost,
test mode, or no curve: the base. Switched off: back to the base once.

Stop in off steps (switch "Stop the heat pump and its pump in planned off steps", the user's Node-RED rule): the
Panasonic keeps its pump running while it is switched on, also with the compressor stopped, and that water
loses some heat in the outdoor unit and the outside pipes (0-40 W measured at 25 °C water, 8 °C outside) besides
the pump's own 10-22 W. In a planned off step, once the compressor has stopped, the heat pump is switched off
(HeishaMon SET1); HP_ON_LEAD_S before the next heating step, or when anything else needs it (no plan, a defrost,
test mode, a pump calibration, the switch turned off), it is switched on again. Only what it switched off itself
is switched on again, and never with a hot-water tank (HeishaMon TOP100): switched off, it would not heat the tank.
"""
from __future__ import annotations

import re
import logging
import math
import time as _time

from homeassistant.util import dt as dt_util

from ..models.house_model import unit_air
from ..models.physics import cw
from ..config import CFG
from ..const import (SRC_PUMP_MODE, SRC_HEX_OUT, SRC_OUTDOOR, SRC_DHW_INSTALLED, SRC_HP_SWITCH, SRC_INLET, SRC_OUTLET,
                     SRC_PUMP, SRC_PUMP_DUTY,
                    SRC_PUMP_SPEED)
from ..history.measured_history import CIRCUIT_SHIFT
from ..plan.plan_types import OFF_KW_STOPPED
from ..plan.step_physics import pump_choice
from ..models.aux_loads import PassivePump, fit_passive_pump
from ..models.pump_model import (CAL_GAP_S, CAL_STOP_WAIT_S, DUTY_BAND, STUCK_WHY, Calibration, LiveTrim, PumpCurve,
                                 delta_t)
from ..ha.states import _float
from ..models.rounding import rnd
from ..part import Part

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
PLAN_LOOK_S = CFG["pump"]["plan_look_s"]   # the plan is looked at every 5 minutes ahead to see that it stays off
HP_ON_LEAD_S = CFG["control"]["hp_on_lead_s"]   # a stopped heat pump is switched on this long before heating
# ... and for a missing plan only after this long without one
HP_NO_PLAN_GRACE_S = CFG["control"]["hp_no_plan_grace_s"]
# kW: the heat of the ΔT table (model.Params.loop_dt), 0.5 … 12
LOOP_DT_Q = [CFG["pump"]["loop_dt_table_step_kw"] * k for k in range(1, CFG["pump"]["loop_dt_table_points"] + 1)]
WATER_PUMP_MIN = CFG["house"]["water_pump_min_lpm"]   # l/min: a pump flow this high or more counts as running


PUMP_PLAN_FLOWS = CFG["pump"]["plan_flows"]   # pump flows the plan chooses from (plan_types.Settings.pump_flows)
DUTY_RANGE = CFG["pump"]["duty_range_default"]   # HeishaMon's max pump duty range when not reported
# s a differing duty reading must stand before the pump's flow judges it (stale or real)
DUTY_JUDGE_S = CFG["pump"]["duty_judge_s"]

def curve_line(c: PumpCurve | None) -> list | None:
    """The calibrated curve as [[l/min, W], ...] from the lowest calibrated duty to the highest (the whole unit with
    the compressor off, as the calibration measured it); None without a curve or without a usable power curve."""
    if c is None or c.p0 is None or not c.points:
        return None
    lo = int(min(p[0] for p in c.points))
    return [[rnd(c.flow(d), "flow_lpm"), rnd(c.watts(d), "power_w")] for d in range(lo, c.duty_max + 1, 2)]


def cal_drop(ct: dict | None) -> dict | None:
    """The water's drop over the unit (inlet − outlet) per calibration point and its fit against (water − air) / flow:
    a heat loss in the outdoor unit grows with that, a sensor difference does not."""
    if not ct or not ct.get("points"):
        return None
    pts = [(d, f, i, o, x, a) for d, f, i, o, x, a in ct["points"] if f and f > 3]
    rows = [{"duty": d, "flow": f, "drop_k": rnd(i - o, "temperature"),
             "inlet_minus_exchanger_k": rnd(i - x, "temperature"),
             "exchanger_minus_outlet_k": rnd(x - o, "temperature"),
             "water_minus_air_k": rnd(0.5 * (i + o) - a, "temperature")}
            for d, f, i, o, x, a in pts]
    # the exchanger as the reference between the two: where the drop happens (before it, or after it: the heater
    # vessel and pipes to the outlet) and whether it grows at low flow
    if len(pts) >= 2:
        lo, hi = min(pts, key=lambda p: p[1]), max(pts, key=lambda p: p[1])
        out_ = {"inlet_minus_exchanger_change_k": rnd((lo[2] - lo[4]) - (hi[2] - hi[4]), "temperature"),
                "exchanger_minus_outlet_change_k": rnd((lo[4] - lo[3]) - (hi[4] - hi[3]), "temperature"),
                "from_flow": hi[1], "to_flow": lo[1]}
    else:
        out_ = {}
    out = {"points": rows, **out_}
    if len(pts) >= 3:
        xs = [(0.5 * (i + o) - a) / f for d, f, i, o, x, a in pts]
        ys = [i - o for d, f, i, o, x, a in pts]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx > 1e-9:
            k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
            out["loss_w_per_k"] = round(k * cw() * 1000)      # W/K: heat lost from the water to the air
            # K: a difference independent of flow (sensors)
            out["constant_drop_k"] = rnd(my - k * mx, "temperature")
    return out


DELTA_T_HINT = ("; HeishaMon's pump flow rate mode (TOP106) is ΔT: the unit runs the pump itself. Switch it to maximum "
                "duty "
                "(Settings → Advanced → Pump) and calibrate again")
# stuck, no TOP106 (#103)
CAP_HINT = "; the heat pump sets the pump speed itself: the max pump duty is only an upper limit here"


class Pump(Part):
    def _pump_init(self) -> None:
        self.pump_curve: PumpCurve | None = None
        self.pump_passive: PassivePump | None = None   # the pump's electricity from the history (ADR-0010)
        self.pump_live = LiveTrim()                    # the curve corrected while running (pumpctl.LiveTrim)
        self.pump_cal: Calibration | None = None
        self.pump_cal_asked = False
        self._cal_asked_at: float | None = None
        self.pump_cal_msg: str | None = None
        self.pump_base: int | None = None           # the user's own max pump duty
        self._duty_diff: tuple[float, int] | None = None   # (since, value) of a duty reading that differs from ours
        self._pump_restore: int | None = None        # after a restart during a calibration: put this back
        self._pump_cal_sent: int | None = None
        self.pump_want: tuple | None = None          # (duty, urgent, reason) for the controller
        self._pump_state = "base"
        self.coord.hp_off_by_us = False                    # the heat pump was switched off by the stop in off steps
        self._no_plan_since: float | None = None
        self.hp_want: bool | None = None
        self.hp_reason: str | None = None

    # ---- storage
    def _pump_stored(self) -> dict:
        return {"curve": self.pump_curve.to_dict() if self.pump_curve else None, "base": self.pump_base,
                "state": self._pump_state, "hp_off_by_us": self.coord.hp_off_by_us,
                "restore": self.pump_cal.base if self.pump_cal is not None and not self.pump_cal.done else None,
                "cal_temps": getattr(self, "pump_cal_temps", None), "live": self.pump_live.to_dict(),
                "passive": self.pump_passive.to_dict() if self.pump_passive else None}

    def _pump_load(self, d: dict | None) -> None:
        d = d or {}
        self.pump_cal_temps = d.get("cal_temps")
        self.pump_curve = PumpCurve.from_dict(d.get("curve"))
        self.pump_passive = PassivePump.from_dict(d.get("passive"))
        self.pump_live = LiveTrim.from_dict(d.get("live"))
        self.pump_base = d.get("base")
        self._pump_restore = d.get("restore")
        self._pump_state = d.get("state") if d.get("state") in ("base", "off", "run") else "base"
        self.coord.hp_off_by_us = bool(d.get("hp_off_by_us"))

    # ---- the service wp_optimizer.set_pump_curve: a calibration measured by hand
    def set_pump_curve(self, points: list) -> str:
        """Fit and store the pump curve from measured points [[duty, rpm, l/min, watts or null], ...] (compressor
        off, each duty held long enough for the meter to settle). Returns the result for the log."""
        pts = []
        for p in points:
            duty, rpm, flow = float(p[0]), float(p[1]), float(p[2])
            watts = None if len(p) < 4 or p[3] is None else float(p[3])
            pts.append((int(round(duty)), rpm, flow, watts))
        curve = PumpCurve.fit(pts, dt_util.utcnow().timestamp())
        if curve is None:
            return "the points show no pump curve (need 4 or more, 3 above the floor speed): unchanged"
        curve.aux_w = self._cal_aux_w(None)
        self.pump_curve = curve
        self.pump_live.flow_k = 1.0                    # a new calibration measured the flow per speed
        self.pump_cal_msg = f"{dt_util.now().strftime('%d-%m %H:%M')}: set from {len(pts)} measured points"
        self.coord._store.async_delay_save(self.coord._stored, 1.0)
        self.coord._notify()
        return f"pump curve set: {curve.summary()}"

    # ---- the button
    def request_pump_calibration(self) -> None:
        if (not (self.coord.sources.get(SRC_PUMP_DUTY) and self.coord.sources.get(SRC_PUMP)
                 and self.coord.sources.get(SRC_PUMP_SPEED))):
            self.pump_cal_msg = "needs the sources max pump duty, pump flow and pump speed (HeishaMon)"
            return
        if not self.coord.frequency_report.steering_live():
            mode = self.settings.get("mode")
            self.pump_cal_msg = (f"not possible in mode {mode}: the calibration changes the pump speed, and HeishaOpt "
                                 f"sends "
                                 "nothing in this mode. You only need it to steer the pump, in mode on" if mode != "on"
                                 else
                                 "not possible: HeishaOpt does not steer this heat pump yet, so it sends nothing to it")
            return
        self.pump_cal_asked, self._cal_asked_at = True, _time.time()
        self.pump_cal_msg = "turning the compressor off for the calibration (about 15 minutes in all)"
        _LOGGER.info("Pump calibration requested: holding the compressor off")
        self.coord._notify()

    def cal_hold(self) -> bool:
        """A pump calibration is asked or running: the steering holds the compressor off (heatpump/live.py)."""
        return self.pump_cal_asked or (self.pump_cal is not None and not self.pump_cal.done)

    def cal_progress(self, now: float) -> dict | None:
        """For the panel's chip: the phase, the point and the minutes left (about)."""
        if self.pump_cal is not None and not self.pump_cal.done:
            return self.pump_cal.progress(now)
        if self.pump_cal_asked:
            n = 10
            return {"phase": "stopping", "point": 0, "of": n,
                    "minutes_left": rnd((Calibration.duration_s(n)
                                         + max(0.0, CAL_STOP_WAIT_S - (now - (self._cal_asked_at or now)))) / 60,
                                        "duration")}
        return None

    def pump_mode(self) -> str | None:
        """HeishaMon's pump flow rate mode (TOP106, set by SET42): "DeltaT" or "Maximum flow"; None unknown."""
        st = self.hass.states.get(self.coord.sources.get(SRC_PUMP_MODE) or "")
        return None if st is None or str(st.state) in ("unknown", "unavailable", "") else str(st.state)

    def duty_is_cap(self) -> bool:
        """An H series heat pump without a calibrated curve or a TOP106: it sets the pump speed itself and the max pump
        duty is likely only an upper limit (#103, MDC05H3E5), so the calibration may stop without a result."""
        code = str(getattr(self.coord.local_fit, "model_code", None) or "")
        return self.pump_curve is None and self.pump_mode() is None and re.search(r"\d\dH\d?E", code) is not None

    def pump_mode_delta_t(self) -> bool:
        """The unit runs its pump for a ΔT itself (TOP106 DeltaT): the max pump duty only caps it."""
        m = (self.pump_mode() or "").lower().replace(" ", "")
        return m in ("deltat", "0")

    async def async_pump_max_duty_mode(self) -> str:
        """Switch HeishaMon's pump flow rate mode to maximum duty (SET42 = 1) once, at the owner's press; written to
        the write log. Returns the option set; raises ValueError with the reason when it cannot."""
        eid = self.coord.sources.get(SRC_PUMP_MODE)
        st = self.hass.states.get(eid or "")
        if not eid or st is None:
            raise ValueError("no pump flow rate mode entity (HeishaMon TOP106 / SET42) found")
        if not eid.startswith("select."):
            raise ValueError(f"{eid} is read-only: enable HeishaMon's pump flow rate mode select (SET42) in Home "
                             f"Assistant")
        if not self.pump_mode_delta_t():
            raise ValueError(f"the pump flow rate mode is already {st.state}")
        opts = [str(o) for o in (st.attributes or {}).get("options") or []]
        opt = next((o for o in opts if "max" in o.lower()), None)
        if opt is None:
            raise ValueError(f"no maximum duty option in {opts}")
        await self.hass.services.async_call("select", "select_option", {"entity_id": eid, "option": opt}, blocking=True)
        self.coord.write_log.add(_time.time(), "pump_mode",
                                 f"pump flow rate mode: {st.state} → {opt} (pressed by the owner)", opt)
        _LOGGER.info("Pump flow rate mode set to %s", opt)
        return opt

    def _duty_now(self) -> float | None:
        return _float(self.hass, self.coord.sources.get(SRC_PUMP_DUTY))

    def _cal_gap(self, now: float) -> bool:
        """A pump reading has been missing longer than CAL_GAP_S (a short gap, e.g. a slow update, is skipped)."""
        since = getattr(self, "_cal_missing_since", None)
        if since is None:
            self._cal_missing_since = now
            return False
        return now - since > CAL_GAP_S

    def water_loop_info(self) -> dict:
        """The Water loop model: its fit (water capacity, emitter U and n, in use or why not), the circuit now against
        the fit (flow per pump rpm; a shift of more than CIRCUIT_SHIFT: the circuit changed, e.g. a fancoil or bypass
        opened, valves closed) and whether the water side now is inside the range it was fitted on."""
        h = dict(getattr(self.coord.local_fit, "water_loop", None) or {})
        if not h:
            return {"status": "not fitted yet (with the daily fit, from the 5-minute data)"}
        now = _time.time()
        lpm, rpm = self.coord.flow_lpm(now), _float(self.hass, self.coord.sources.get(SRC_PUMP_SPEED))
        c = h.get("circuit") or {}
        if lpm and rpm and rpm > CFG["pump"]["running_rpm_min"] and c.get("lpm_per_krpm"):
            r = lpm / rpm * 1000
            h["circuit_now"] = {"lpm_per_krpm": rnd(r, "ratio"), "shift": rnd(r / c["lpm_per_krpm"] - 1, "ratio"),
                                "changed": abs(r / c["lpm_per_krpm"] - 1) > CIRCUIT_SHIFT}
        env = h.get("envelope") or {}
        out, inl = (_float(self.hass, self.coord.sources.get(SRC_OUTLET)),
                    _float(self.hass, self.coord.sources.get(SRC_INLET)))
        wo = self.coord.water_off(now)
        out, inl = (None if out is None else out - wo), (None if inl is None else inl - wo)
        applied = bool(self.settings.get("correct_water_temps"))
        h["water_calibration"] = self.coord.watercal.info(now) | {"applied": applied}
        checks = [(lpm, env.get("lpm")), (out, env.get("outlet")), (inl, env.get("inlet"))]
        h["inside_envelope"] = all(v is None or r is None or r[0] <= v <= r[1] for v, r in checks)
        if h.get("fitted_at"):
            h["fitted_at"] = dt_util.utc_from_timestamp(h["fitted_at"]).isoformat()
        u = (f"emitters U {h.get('emitter_u')} at n {h.get('emitter_n')}" if h.get("emitter_u") is not None else
             f"emitter law not used ({h.get('why')})")
        h["status"] = (f"water {h.get('water_mass')} kWh/K, {u}, "
                       f"error {h.get('rmse', h.get('rmse_k'))} K over {h.get('hours')} h of heating")
        return h

    def duty_seen(self, now: float) -> float | None:
        """The max pump duty as it really is: HeishaMon can republish an old duty (its retained MQTT value, after a
        reconnect: 6 Dec, 96 shown while the pump ran at the 83 sent). A reading that differs from what we sent is
        judged by the pump itself after DUTY_JUDGE_S: the measured flow nearer the reading's flow on the pump curve
        than the sent duty's is a real change; otherwise the pump runs at what we sent (returned). None while judging
        or when the pump is off (cannot tell)."""
        cur = self._duty_now()
        sent = self.coord.live.controller.sent.get("pump")
        c = self.pump_curve
        if cur is None or sent is None or c is None or round(cur) == round(sent[1]):
            self._duty_diff = None
            return cur
        if self._duty_diff is None or self._duty_diff[1] != round(cur):
            self._duty_diff = (now, round(cur))
        if now - self._duty_diff[0] < DUTY_JUDGE_S:
            return None
        rpm = _float(self.hass, self.coord.sources.get(SRC_PUMP_SPEED))
        flow = self.coord.flow_lpm(now)
        if rpm is None or rpm < 1 or flow is None:
            return None
        try:
            f_cur, f_sent = c.flow(int(round(cur))), c.flow(int(sent[1]))
        except Exception:                              # outside the curve: trust the reading
            return cur
        if abs(f_cur - flow) < abs(f_sent - flow):
            return cur
        return float(sent[1])

    # ---- the pump's electricity (ADR-0010): the calibrated curve, else the passive fit on the history, else none
    def pump_steered(self) -> bool:
        """Pump steering is on and possible: it needs this installation's calibrated pump curve."""
        return bool(self.settings.get("control_pump")) and self.pump_curve is not None

    def duty_floor(self) -> int | None:
        """The Model's max pump duty floor (manifest pump.duty_floor: a lower duty runs as it; J and L: 80), else
        None."""
        fl = ((self.coord.unit_map.manifest_entry() or {}).get("pump") or {}).get("duty_floor")
        return int(fl) if fl is not None else None

    def standby_kw(self) -> float:
        """The heat pump switched off (the Electronics): the unit map header's, else the manifest's KEYMARK P_SB,
        else the setting."""
        el = self.coord.unit_map.aux_loads().electronics_kw
        if el > 0:
            return el
        sb = (self.coord.unit_map.manifest_entry() or {}).get("standby") or {}
        return float(sb["p_sb_kw"]) if sb.get("p_sb_kw") is not None else float(OFF_KW_STOPPED)

    def _cal_aux_w(self, airs: list | None) -> float:
        """W the unit drew besides the pump during a calibration (compressor off): the Electronics and the Unit
        heaters on at the air then (the expansion vessel heater below 3 °C with anti-freeze on), taken off the
        measured watts (ADR-0010). airs: the outdoor air per calibration point, else the outdoor reading now."""
        aux = self.coord.unit_map.aux_loads()
        air = [a for a in (airs or []) if a is not None]
        if not air:
            now = _float(self.hass, self.coord.sources.get(SRC_OUTDOOR))
            air = [now] if now is not None else []
        heat = aux.heaters_kw(sorted(air)[len(air) // 2], False).kw if air else 0.0
        return rnd((self.standby_kw() + heat) * 1000.0, "power_w")

    def _cal_aux_kw(self, c) -> float:
        """The curve's watts less this: the pump alone (a curve from before aux_w: the Electronics only)."""
        return c.aux_w / 1000.0 if getattr(c, "aux_w", None) is not None else self.standby_kw()

    def pump_basis(self) -> dict:
        """Where the pump's electricity comes from: 'calibration', 'history' (the passive fit) or 'none' (not
        counted: calibrate the pump, or wait for the daily fit to find an hour of the pump running alone)."""
        if self.pump_curve is not None and self.pump_curve.p0 is not None:
            return {"basis": "calibration", "curve": self.pump_curve.summary()}
        if self.pump_passive is not None:
            return {"basis": "history", "fit": self.pump_passive.summary()}
        return {"basis": "none", "note": "the pump's electricity is not counted yet: calibrate the pump, or the daily "
                                         "fit finds it from an hour of the pump running with the compressor off"}

    def pump_kw_at(self, lpm: float) -> float:
        """The pump's electricity at a flow (0 not pumping). Calibrated: the curve's power at that flow when steered,
        else at the user's own duty (the pump does not follow the plan); the calibration measures the whole heat pump
        with the compressor off, so what else it drew then (the Electronics, a Unit heater: aux_w) is taken off. Else
        the passive fit on the history; else 0 and pump_basis says so (no declared default: ADR-0010)."""
        if lpm <= 0.5:
            return 0.0
        c = self.pump_curve_now()
        if c is not None and c.p0 is not None:
            if self.pump_steered():
                w = c.watts_at_flow(lpm)
            else:
                w = c.watts(self.pump_base) if self.pump_base is not None else c.watts_at_flow(lpm)
            if w is not None:
                return max(0.0, w / 1000.0 - self._cal_aux_kw(c))
        if self.pump_passive is not None:
            return self.pump_passive.watts_at(lpm) / 1000.0
        return 0.0

    async def async_fit_pump_passive(self, rows5: list[dict]) -> None:
        """The daily fit's passive pump fit on the 5-minute rows (models/aux_loads.fit_passive_pump); a failed fit
        keeps the last one."""
        fit = await self.hass.async_add_executor_job(fit_passive_pump, rows5, self.coord.unit_map.aux_loads(),
                                                     _time.time())
        if fit is not None:
            self.pump_passive = fit
            self.coord._store.async_delay_save(self.coord._stored, 1.0)

    def off_step_kw(self, stopped: bool) -> float:
        """An off step's electricity without the Unit heaters (per step: Step.aux_off_kw): the heat pump switched off
        (the Electronics), or on with the compressor stopped and the pump running (the Electronics + the pump at the
        off step's duty: the lowest above the minimum flow when steered, else the user's)."""
        if stopped:
            return self.standby_kw()
        c = self.pump_curve_now()
        if self.pump_steered() and c is not None and c.p0 is not None:
            mf = float(self.settings["pump_min_flow"])
            duty = next((d for d in c.duties() if c.flow(d) >= mf), c.duty_max)
            # the pump at duty
            return self.standby_kw() + max(0.0, (c.watts(duty) or 0.0) / 1000.0 - self._cal_aux_kw(c))
        return self.standby_kw() + self.pump_kw_at(self.coord.unit_map._usual_lpm())

    def _duty_range(self) -> tuple[float, float]:
        st = self.hass.states.get(self.coord.sources.get(SRC_PUMP_DUTY) or "")
        a = st.attributes if st is not None else {}
        try:
            return float(a.get("min", DUTY_RANGE[0])), float(a.get("max", DUTY_RANGE[1]))
        except (TypeError, ValueError):
            return float(DUTY_RANGE[0]), float(DUTY_RANGE[1])

    def _plan_off_for(self, now: float, secs: float) -> bool:
        """The plan has no heat from now until now + secs."""
        ts = [now + k * PLAN_LOOK_S for k in range(int(secs // PLAN_LOOK_S) + 1)] + [now + secs]
        for t in ts:
            # min on time: a fresh start counts as heat
            st = self.coord.planner._guard_on_off(self.coord.planner.step_at(t), t)
            if st is None or (st.get("q_set") or 0) > 0 or st.get("mode") not in (None, "off"):
                return False
        return True

    def tank_installed(self) -> bool:
        """A hot-water tank on the heat pump: HeishaMon's DHW installed (TOP100) says Installed; without a
        value of it, a real tank temperature (ha/discovery.installed, tank_by_temp). Else no tank."""
        from ..ha.discovery import TANK_BY_TEMP, installed, says
        st = self.hass.states.get(self.coord.sources.get(SRC_DHW_INSTALLED) or "")
        return installed(st) if says(st) else TANK_BY_TEMP in (getattr(self.coord, "source_notes", None) or {})

    def hp_stop_active(self) -> bool:
        """The stop in off steps applies (for the plan's off-step electricity too)."""
        return bool(self.settings.get("control_hp_off") and self.coord.sources.get(SRC_HP_SWITCH)
                    and not self.tank_installed())

    def pump_stops(self) -> bool:
        """The water pump stops in planned off steps: the heat pump is switched off, or DHW only with a tank."""
        return self.hp_stop_active() or not self.coord.live.park_unavailable()

    def _hp_update(self, now: float, running: bool, unsafe: bool, step: dict | None, test: bool) -> None:
        """hp_want: False to switch the heat pump off (planned off), True to switch on what we switched off."""
        self.hp_want, self.hp_reason = None, None
        st = self.hass.states.get(self.coord.sources.get(SRC_HP_SWITCH) or "")
        cur = None if st is None or str(st.state) not in ("on", "off") else st.state == "on"
        if cur is None:
            return
        if cur and self.coord.hp_off_by_us and (self.coord.live.controller.sent.get("hp", (0, None))[1] is not False
                                          or self.coord.live.controller.is_paused(now, "hp")):
            self.coord.hp_off_by_us = False                 # on again (by us, or by hand: then that item pauses)
        if step is None:
            self._no_plan_since = self._no_plan_since or now
        else:
            self._no_plan_since = None
        # reasons to switch a stopped heat pump on again (at once, except a missing plan: after a grace period)
        on_why = ("the stop is switched off or a hot-water tank is installed" if not self.hp_stop_active()
                  else "test mode" if test
                  else "pump calibration" if self.pump_cal is not None or self.pump_cal_asked
                  else (f"no plan for {HP_NO_PLAN_GRACE_S / 60:.0f} min"
                        if now - self._no_plan_since >= HP_NO_PLAN_GRACE_S else None) if step is None
                  else f"heating within {HP_ON_LEAD_S / 60:.0f} min" if not self._plan_off_for(now, HP_ON_LEAD_S)
                  else None)
        if on_why is not None:
            if self.coord.hp_off_by_us:
                self.hp_want, self.hp_reason = True, f"on again: {on_why}"
            return
        if step is None:                             # no plan yet: leave it as it is
            self.hp_reason = "no plan yet: left as it is"
            return
        # not switched off while something runs (a stopped heat pump cannot be defrosting or heating water)
        busy = ("defrost or its state unknown" if unsafe else "hot water" if self.coord.live.dhw_now
                else "compressor still running" if running else None)
        if busy is None:
            self.hp_want, self.hp_reason = False, "planned off: heat pump and pump stopped"
        else:
            self.hp_reason = f"not switched off yet: {busy}"

    def pump_curve_now(self, now: float | None = None) -> PumpCurve | None:
        """The calibrated curve as the pump runs now: corrected by its speed per duty and flow per speed measured
        while the compressor runs (pumpctl.LiveTrim); None without a calibration."""
        if self.pump_curve is None:
            return None
        return self.pump_live.apply(self.pump_curve, _time.time() if now is None else now)

    def _send_duty(self, value: int, why: str) -> None:
        eid = self.coord.sources.get(SRC_PUMP_DUTY)
        if not eid:
            return
        _LOGGER.info("Pump duty %s (%s)", value, why)
        self.coord.write_log.add(_time.time(), "pump", f"max pump duty {value}: {why}", value)
        self.hass.async_create_task(self.hass.services.async_call(
            "number", "set_value", {"entity_id": eid, "value": value}, blocking=False))

    # ---- each update
    def _pump_update(self, now: float, running: bool, unsafe: bool, step: dict | None, test: bool) -> None:
        """Run the calibration, and set pump_want for the controller."""
        live = self.coord.frequency_report.steering_live()
        cur = self.duty_seen(now)
        if self._pump_restore is not None and live and cur is not None:
            if round(cur) != self._pump_restore:
                self._send_duty(int(self._pump_restore), "back to the duty before a calibration that was interrupted")
            self._pump_restore = None
        self._pump_calibrate(now, running, unsafe, live, cur)
        self.pump_want = None
        if self.pump_cal is not None or cur is None:
            return
        if self.pump_curve is not None:                 # learn the curve as it runs (steady, compressor on)
            self.pump_live.update(now, self.pump_curve, cur, _float(self.hass, self.coord.sources.get(SRC_PUMP_SPEED)),
                                  self.coord.flow_lpm(now), running and not unsafe and not self.coord.live.dhw_now)
        if self.pump_base is None:
            self.pump_base = int(round(cur))
        if self.coord.live.controller.is_paused(now, "pump") and round(cur) != self.pump_base:
            self.pump_base = int(round(cur))          # changed by hand: that is the user's duty now
        base = int(self.pump_base)
        c = self.pump_curve_now(now)
        if not self.pump_steered() or c is None:
            if round(cur) != base and self._pump_state != "base":
                self.pump_want = (base, True, "steering off: back to the user's duty")
            self._pump_state = "base"
            return
        q = (step or {}).get("q_set") or 0.0
        if unsafe or self.coord.live.dhw_now or (step or {}).get("tank") or test or step is None:
            # a planned Tank run too: the valve may not be on the tank yet, and the run takes the user's duty
            state, duty, why = "base", base, "hot water, defrost, test mode or no plan: the user's duty"
        elif q <= 0 and not running:
            # the lowest duty, but not below the minimum flow (the heat pump may still start by itself)
            mf = float(self.settings["pump_min_flow"])
            duty = next((d for d in c.duties() if c.flow(d) >= mf), c.duty_max)
            state, why = "off", f"planned off: lowest duty ({c.flow(duty):.1f} l/min)"
        elif q <= 0:
            self.pump_want = None                    # running on into an off step: leave it until it stops
            return
        else:
            state = "run"
            duty, why = self._duty_for_plan(c, step, base)
            if self._pump_state == "run" and c.floor_duty <= cur <= c.duty_max and abs(duty - cur) < DUTY_BAND:
                duty, why = int(round(cur)), f"{why} (within {DUTY_BAND} of the duty now)"
        urgent = state != self._pump_state
        self._pump_state = state
        self.pump_want = (int(duty), urgent, why)

    def plan_pump(self, step: dict) -> tuple[float | None, float | None]:
        """The expected pump flow (l/min) and return temperature of a plan step (display only).
        Heating: the duty the pump steering would choose for the step, else the user's duty on the calibrated
        curve, else the pump flow measured now; the return is the step's mean flow minus the heat pump's heat over
        that flow. Off: 0 when the heat pump is stopped in off steps (mode on), else the lowest duty the steering
        sets (not below the minimum flow), else the user's duty; no return. None where there is nothing to go by."""
        q, flow = step.get("q") or 0.0, step.get("flow")
        c = self.pump_curve_now()
        steer = c is not None and bool(self.settings.get("control_pump"))
        if q <= 0 or flow is None:
            if self.coord.frequency_report.steering_live() and self.pump_stops():
                return 0.0, None
            if steer:
                mf = float(self.settings["pump_min_flow"])
                d = next((d for d in c.duties() if c.flow(d) >= mf), c.duty_max)
                return rnd(c.flow(d), "flow_lpm"), None
            if c is not None and self.pump_base is not None:
                return rnd(c.flow(self.pump_base), "flow_lpm"), None
            return None, None
        if steer and step.get("pump_lpm_plan"):
            lpm = c.flow(self._duty_for_plan(c, step, self.pump_base)[0])
        elif c is not None and self.pump_base is not None:
            lpm = c.flow(self.pump_base)
        else:
            lpm = self.coord.flow_lpm()
        if not lpm or lpm < 1.0:
            return None, None
        return rnd(lpm, "flow_lpm"), rnd(flow - delta_t(q, lpm), "temperature")

    def loop_dt_table(self) -> list | None:
        """The heat pump's ΔT per heat for the plan and the fits (model.Params.loop_dt): [[q kW, ΔT K], ...] at the
        pump flow it runs at for that heat: the duty the pump steering chooses (the compressor's W per K at the
        plan's first heating step), else the user's duty on the calibrated curve, else the pump flow last measured
        while heating, else the ΔT the steering aims for (Pump: ΔT to aim for). None without an inlet reading: the
        water's mean is then unknown and the outlet stays the water node."""
        if not self.coord.sources.get(SRC_INLET):
            return None
        c = self.pump_curve_now()
        steer = c is not None and bool(self.settings.get("control_pump"))
        st0 = next((st for st in (self.coord.planner.plan.steps if getattr(self.coord.planner, "plan", None) else [])
                    if (st.get("q_set") or 0) > 0 and st.get("flow") is not None), None)
        dt_k = float(self.settings["pump_dt_k"])
        p0 = self.coord.local_fit.params_set()
        # the unit map (None before it is loaded: no pump choice then)
        p0.unit = self.coord.unit_map.unit_model()
        out = []
        for q in LOOP_DT_Q:
            pc = (pump_choice(p0, self.coord.planner.opt_settings(), q, st0["flow"], unit_air(st0), st0.get("rh"),
                              st0.get("irr"), st0.get("wind")) if steer and st0 and p0.unit is not None else None)
            if pc is not None:
                lpm = pc[0]
            elif c is not None and self.pump_base is not None:
                lpm = c.flow(self.pump_base)
            else:
                lpm = getattr(self.coord.live, "_lpm_heating", None)
            dt = delta_t(q, lpm) if lpm and lpm >= WATER_PUMP_MIN else dt_k
            out.append([q, rnd(dt, "temperature")])
        return out

    def pump_flows(self) -> tuple:
        """The pump flows the steering can set while heating, with the pump's electricity at each (plan_types.Settings
        .pump_flows): the calibrated curve's duties from the minimum flow up to the maximum flow (_heating_duties),
        about PUMP_PLAN_FLOWS of them evenly spread; the pump's kW from the curve's power, else None (the unit map's own
        pump). Empty when the pump is not steered or has no curve."""
        c = self.pump_curve_now()
        if c is None or not self.pump_steered():
            return ()
        ok = self._heating_duties(c)
        k = max(1, math.ceil(len(ok) / PUMP_PLAN_FLOWS))
        pick = ok[::k] + ([ok[-1]] if (len(ok) - 1) % k else [])
        out = []
        for d in pick:
            w = c.watts(d)
            if w is not None:
                kw = max(0.0, w / 1000.0 - self._cal_aux_kw(c))
            elif self.pump_passive is not None:            # no power curve: the history fit (pump alone)
                kw = self.pump_passive.watts_at(c.flow(d)) / 1000.0
            else:
                kw = None
            out.append((rnd(c.flow(d), "flow_lpm"), kw))
        return tuple(out)

    def _heating_duties(self, c: PumpCurve) -> list[int]:
        """The duties the pump steering may set while heating: from the minimum flow up (Pump: minimum flow while
        running) and, with Pump: maximum flow while heating above 0, not above that flow (noise). The minimum wins
        where the two leave nothing: the lowest duty at the minimum flow, else the highest duty."""
        mf = float(self.settings["pump_min_flow"])
        mx = float(self.settings.get("pump_max_flow") or 0.0)
        ok = [d for d in c.duties() if c.flow(d) >= mf] or [c.duty_max]
        if mx > 0:
            ok = [d for d in ok if c.flow(d) <= mx + 0.05] or ok[:1]
        return ok

    def _duty_for_plan(self, c: PumpCurve, step: dict, base: int | None) -> tuple[int, str]:
        """The duty for the plan step's pump flow (pump_lpm_plan): the lowest duty giving at least that flow (never
        below the minimum flow, never above the maximum flow: _heating_duties); without one the user's duty."""
        lpm = step.get("pump_lpm_plan")
        ok = self._heating_duties(c)
        if not lpm:
            d = int(base) if base is not None else ok[0]
            return d, f"no pump flow in the plan: the user's duty ({c.flow(d):.1f} l/min)"
        d = next((d for d in ok if c.flow(d) >= lpm - 0.05), ok[-1])
        return d, f"the plan's pump flow {lpm:.1f} l/min (least heat pump + pump electricity): duty {d}"

    def _cal_note(self, cal: Calibration) -> None:
        since = dt_util.as_local(dt_util.utc_from_timestamp(cal.started)).strftime("%H:%M")
        self.pump_cal_msg = f"running since {since}: duties {min(cal.grid)}..{max(cal.grid)}"

    def _pump_calibrate(self, now: float, running: bool, unsafe: bool, live: bool, cur: float | None) -> None:
        cal = self.pump_cal
        rpm = _float(self.hass, self.coord.sources.get(SRC_PUMP_SPEED))
        flow = self.coord.flow_lpm(now)                      # the corrected flow: the curve is then the true flow
        if cal is None:
            if not self.pump_cal_asked:
                return
            # right away: the steering holds the compressor off (cal_hold) until it has stopped, at most CAL_STOP_WAIT_S
            wait = ("mode is no longer on" if not live else "a defrost or its state unknown" if unsafe
                    else "hot water" if self.coord.live.dhw_now else "the compressor still runs" if running
                    else "the max pump duty is unknown" if cur is None else None)
            if wait is not None:
                if not live or now - (self._cal_asked_at or now) > CAL_STOP_WAIT_S:
                    self.pump_cal_asked = False
                    self.pump_cal_msg = (f"{dt_util.now().strftime('%d-%m %H:%M')}: not started: {wait}"
                                         + ("" if not live else f" after {CAL_STOP_WAIT_S / 60:.0f} min")
                                         + "; press again later")
                    _LOGGER.warning("Pump calibration not started: %s", wait)
                    self.coord._notify()
                else:
                    self.pump_cal_msg = f"turning the compressor off for the calibration: {wait}"
                return
            lo, hi = self._duty_range()
            base = int(self.pump_base) if self.pump_base is not None else int(round(cur))
            probe = Calibration.start(now, base, lo, hi, wide=bool(self.settings.get("test_mode")),
                                      floor=self.duty_floor(),
                                      # not where the unit sets the speed itself and the duty only caps it
                                      search=not self.pump_mode_delta_t() and not self.duty_is_cap())
            if len(probe.grid) < 4:
                self.pump_cal_asked = False
                self.pump_cal_msg = (f"not started: the max pump duty range {lo:.0f}..{hi:.0f} leaves fewer than 4 "
                                     f"duties")
                return
            self.pump_cal, self.pump_cal_asked, self._pump_cal_sent = probe, False, None
            self.pump_base = base
            self._cal_note(probe)
            _LOGGER.info("Pump calibration started: duties %s, then back to %s", probe.grid, base)
            self.coord._store.async_delay_save(self.coord._stored, 1.0)
            cal = probe
        if not cal.done:
            why = ("the compressor started" if running else "a defrost or its state unknown" if unsafe
                   else "hot water" if self.coord.live.dhw_now else "mode is no longer on" if not live
                   else "a pump reading is missing" if (rpm is None or flow is None) and self._cal_gap(now) else None)
            if why:
                cal.abort(why)
                _LOGGER.warning("Pump calibration stopped: %s", why)
        if rpm is not None and flow is not None:
            self._cal_missing_since = None
        # a minute per duty: too short for an S0 meter (the power curve: keep_power, the history fit)
        watts = None
        temps = (_float(self.hass, self.coord.sources.get(SRC_INLET)),
                 _float(self.hass, self.coord.sources.get(SRC_OUTLET)),
                 _float(self.hass, self.coord.sources.get(SRC_HEX_OUT)),
                 _float(self.hass, self.coord.sources.get(SRC_OUTDOOR)))
        grid = cal.grid
        duty = cal.update(now, rpm, flow, watts, temps if temps[2] is not None else temps[:2] + (temps[0], temps[3]))\
            if not cal.done else cal.base
        if not cal.done and cal.grid is not grid:               # it looks lower, or calibrates around the duty it found
            self._cal_note(cal)
        if live and duty != self._pump_cal_sent:
            self._send_duty(duty, "calibration" if not cal.done else "calibration done: back to the user's duty")
            self._pump_cal_sent = duty
        if cal.done:
            stamp = dt_util.now().strftime("%d-%m %H:%M")
            if cal.why:
                hint = (DELTA_T_HINT
                        if cal.why == STUCK_WHY and self.pump_mode_delta_t()
                        else CAP_HINT if cal.why == STUCK_WHY and self.pump_mode() is None else "")
                self.pump_cal_msg = f"{stamp}: stopped ({cal.why}); the curve is unchanged{hint}"
            else:
                curve = PumpCurve.fit(cal.points, now)
                if curve is not None:
                    curve.keep_power(self.pump_curve)
                if curve is not None:
                    curve.aux_w = self._cal_aux_w([p[5] for p in cal.temps or [] if len(p) > 5])
                if curve is None:
                    self.pump_cal_msg = f"{stamp}: done, but the readings show no pump curve (unchanged)" + (
                        DELTA_T_HINT if self.pump_mode_delta_t() else "")
                else:
                    self.pump_curve = curve
                    self.pump_live.flow_k = 1.0                    # a new calibration measured the flow per speed
                    self.pump_cal_msg = (f"{stamp}: done, {len(cal.points)} points"
                                         + ("; the power curve kept from the earlier calibration"
                                            if curve.p0 is not None else "; the pump's electricity from the history fit"
                                            if self.pump_passive is not None
                                            else "; the pump's electricity: from the daily fit once it finds an hour "
                                                 "of the pump running alone"))
                _LOGGER.info("Pump calibration done: %s", self.pump_curve.summary() if self.pump_curve else cal.points)
            if cal.temps and not cal.why:
                self.pump_cal_temps = {"at": now, "points": cal.temps}   # the water's drop over the unit per flow
            self.pump_cal = None
            self.coord.live.controller.sent.pop("pump", None)
            self.coord.live.controller.paused.pop("pump", None)
            self._pump_state = "base"
            self.coord._store.async_delay_save(self.coord._stored, 1.0)

    def pump_attrs(self) -> dict:
        now = dt_util.utcnow().timestamp()
        c = self.pump_curve
        cl = self.pump_curve_now(now)
        cur = self._duty_now()
        out = {"steering": bool(self.settings.get("control_pump")), "state": self._pump_state,
               "duty_is_cap": self.duty_is_cap(),
               "wanted": None if self.pump_want is None else self.pump_want[0],
               "reason": None if self.pump_want is None else self.pump_want[2],
               "user_duty": self.pump_base,
               "flow_now": self.coord.flow_lpm(now), "flow_raw": _float(self.hass, self.coord.sources.get(SRC_PUMP)),
               "flow_sensor": self.coord.flow_zero.info(now),
               "speed_now": _float(self.hass, self.coord.sources.get(SRC_PUMP_SPEED)),
               "calibration": self.pump_cal.progress(now) if self.pump_cal is not None else self.pump_cal_msg,
               "calibration_temperatures": cal_drop(getattr(self, "pump_cal_temps", None)),
               "stop_in_off_steps": self.hp_stop_active(), "stopped_by_us": self.coord.hp_off_by_us,
               "stop_reason": self.hp_reason,
               "curve": c.summary() if c else None,
               "calibrated": dt_util.as_local(dt_util.utc_from_timestamp(c.ts)).isoformat() if c and c.ts else None,
               "points": [[p[0], round(p[1]), rnd(p[2], "flow_lpm"), None if p[3] is None else rnd(p[3], "power_w")]
                          for p in c.points] if c else None}
        out["curve_line"] = curve_line(c)          # the panel's graph "Pump: flow against power"
        out["aux_w"] = None if c is None or c.aux_w is None else rnd(c.aux_w, "power_w")
        if cl is not None and cur is not None:
            out["flow_at_duty_now"] = rnd(cl.flow(cur), "flow_lpm")
        out["live_correction"] = self.pump_live.info(c, now)
        out["electricity"] = self.pump_basis()
        return out
