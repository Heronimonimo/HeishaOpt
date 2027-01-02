"""Result sensors: the plan, its cost, the comfort band and the fit."""
from __future__ import annotations

import math
import time as _time
from typing import Any, Callable

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory

from .models.model_support import support_of
from .const import FIT_UNITS, FITTED_KEYS, NUM_BY_KEY, SRC_ALT
from .heatpump.water_target import DIRECT_MIN_C
from .models.defrost import OFFSET_MIN_H
from .models.house_model import emit, unit_air
from .ha.entity import WpoListeningEntity
from .ha.states import iso_time as _iso
from .models.physics import cop_line
from .models.rounding import rnd
from .models.units import PLAN_STEP_S
from .plan.inputs import price_at
from .plan.tariff import from_market, gas_heat_price
from .ha import currency as CUR


def _half(v):
    """To 0.5 (the frequency estimate wobbles by tenths with every reading)."""
    return None if v is None else round(float(v) * 2) / 2


def _r(v, kind: str):
    """rnd() that also drops a non-finite value (None)."""
    return None if v is None or (isinstance(v, float) and not math.isfinite(v)) else rnd(v, kind)


class WpoSensor(WpoListeningEntity, SensorEntity):
    def __init__(self, coord, key, name, value: Callable, unit=None, icon=None, attrs: Callable | None = None,
                 state_class=SensorStateClass.MEASUREMENT) -> None:
        super().__init__(coord, "sensor", key, name)
        self._value, self._attrs = value, attrs
        self._attr_native_unit_of_measurement = CUR.unit(unit, getattr(coord, "hass", None))   # € → the user's currency
        self._attr_icon = icon
        self._attr_state_class = state_class

    @property
    def native_value(self):
        try:
            return self._value(self.coordinator)
        except (AttributeError, IndexError, KeyError, TypeError):
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attrs(self.coordinator) if self._attrs else None


try:                                                   # restore the counters' last state (not in every stand-in HA)
    from homeassistant.components.sensor import RestoreSensor as _RestoreBase
except ImportError:                                    # pragma: no cover - the tests' stand-in
    _RestoreBase = SensorEntity

TOTAL_INCREASING = getattr(SensorStateClass, "TOTAL_INCREASING", "total_increasing")


def _corrections(c) -> dict:
    """The corrections applied to the water readings now (measured_history), as attributes."""
    w = getattr(c.live, "water_corrected", None) or {}
    return {"water_offset_k": w.get("water_offset_k"), "flow_zero_lpm": w.get("flow_zero_lpm"),
            "flow_factor": w.get("flow_factor")}


class WpoEnergySensor(WpoListeningEntity, _RestoreBase):
    """An energy counter (kWh, only increasing) from the coordinator's HeatCounters, for the Energy dashboard; on
    start it takes the larger of the stored counter and the sensor's last state, so a restart never looks like a
    meter reset."""
    _attr_device_class = "energy"
    _attr_native_unit_of_measurement = "kWh"
    _attr_state_class = TOTAL_INCREASING

    def __init__(self, coord, key: str, name: str, field: str, icon: str) -> None:
        super().__init__(coord, "sensor", key, name)
        self._field = field
        self._attr_icon = icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        get_last = getattr(self, "async_get_last_sensor_data", None)
        last = await get_last() if get_last else None
        try:
            v = float(last.native_value) if last is not None and last.native_value is not None else None
        except (TypeError, ValueError):
            v = None
        hc = self.coordinator.heat_counters
        if v is not None and v > getattr(hc, self._field):
            setattr(hc, self._field, v)

    @property
    def native_value(self):
        return rnd(getattr(self.coordinator.heat_counters, self._field), "energy_kwh")


class WpoBigSensor(WpoSensor):
    """Sensor whose large list attributes are kept out of the recorder (16 KB limit)."""
    _unrecorded_attributes = frozenset({"plan", "validation", "qmin_points", "heat_balance"})


class WpoPowerPlanSensor(WpoBigSensor):
    """The planned electricity (#190)."""
    _attr_device_class = "power"


class WpoLiveSensor(WpoSensor):
    """Sensor with live diagnostics that change with every reading: shown, but kept out of the recorder (they
    made 1400 history rows an hour; charts use the small frequency sensors instead)."""
    _unrecorded_attributes = frozenset({"freq_estimate", "freq_estimate_sd", "minutes_since_start", "compressor_freq",
                                        "freq_30s", "check_clock",
                                        "recent_moves", "test", "outlet", "min_heat_kw_now", "rule", "plan_age_min",
                                        "flow_now", "speed_now", "calibration"})


class WpoFittedSensor(WpoSensor):
    """The fitted model in shadow mode and the Unit outdoor offset; the large attributes stay out of the recorder."""
    _unrecorded_attributes = frozenset({"now", "last_hour", "last_day", "source", "fitted_model", "by_hour",
                                        "definition"})


def _now_step(c) -> dict | None:
    return c.planner.step_at(_time.time())


def _plan_attrs(c) -> dict:
    out = {"message": c.plan_message, "generated_at": c.planner.plan_at.isoformat() if c.planner.plan_at else None}
    st = _now_step(c)
    # the state is the setpoint; this is what is expected to come out (start ramp)
    if st:
        out["expected_heat_now_kw"] = st.get("q")
    return out | _plan_shown(c) if c.planner.plan else out


def _plan_shown(c) -> dict:
    """The plan in the attributes: made once per plan, as the sensor is written every ATTR_WRITE_S (ha/entity.py)."""
    p, wo = c.planner.plan, rnd(c.water_off(), "temperature")
    kept = getattr(c.planner, "shown", None)
    if kept is None or kept[0] is not p or kept[1] != wo:
        # the plan's water is true; shown as the heat pump reads it
        sh = (lambda k, v: rnd(v + wo, "temperature") if wo and k in ("water", "flow", "ret")
              and isinstance(v, (int, float)) else v)
        kept = c.planner.shown = p, wo, {
            "plan": [{"start": _iso(s["ts"]), **{k: sh(k, v) for k, v in s.items() if k != "ts"}} for s in p.steps],
            "water_offset_k": wo, "horizon_end": _iso(p.steps[-1]["ts"]) if p.steps else None,
            "not_counted": _not_counted(c, p.steps)}
    return kept[2]


def _planned_power(step: dict, dt_s: float) -> float:
    """kW of electricity a plan step takes on average: the heat pump with its Tank run, and an electric second heat
    source (the backup heater too)."""
    return rnd(step["p_el"] + (step.get("source_el_kwh") or 0.0) * 3600 / dt_s, "power_kw")


def _power_now(c) -> float | None:
    return _planned_power(_now_step(c), _step_s(c.planner.plan.steps))


def _power_attrs(c) -> dict:
    """The planned electricity per plan step from now on, for other planners (#190). Its layout is a promise (docs/
    using-it.md): `plan` = [{start, power_kw}], so other fields go elsewhere."""
    steps = c.planner.plan.steps if c.planner.plan else []
    dt, now, current = _step_s(steps), _time.time(), _now_step(c)
    if current and steps and current["ts"] < steps[0]["ts"]:       # the previous plan's step is still in force
        steps = [current, *steps]
    return {"plan": [{"start": _iso(s["ts"]), "power_kw": _planned_power(s, dt)} for s in steps if s["ts"] + dt > now],
            "generated_at": c.planner.plan_at.isoformat() if c.planner.plan_at else None}


def _not_counted(c, steps: list) -> list[str]:
    """What the plan's electricity leaves out (ADR-0010): a Unit heater that runs in some step but whose power is
    unknown, and the pump before a calibration or the passive fit; an assumed heater setting is said too."""
    try:
        aux = c.unit_live.aux_loads()
        out: set[str] = set()
        for s in steps:
            air = s.get("t_air_unit") if s.get("t_air_unit") is not None else s.get("t_out")
            if air is None:
                continue
            h = aux.heaters_kw(air, bool(s.get("q")))
            out |= {f"{m}: power unknown" for m in h.missing} | set(h.assumed)
        if c.pump.pump_basis()["basis"] == "none":
            out.add("pump: not counted until a pump calibration or the daily fit's history fit")
        return sorted(out)
    except Exception:  # noqa: BLE001 - diagnostics only
        return []


def _step_s(steps: list) -> float:
    """Seconds a plan step takes."""
    return steps[1]["ts"] - steps[0]["ts"] if len(steps) > 1 else PLAN_STEP_S


def _hours(p) -> float:
    return len(p.steps) * _step_s(p.steps) / 3600


def _per_day(p) -> float:
    """Plan totals cover the whole horizon (up to 48 h); the sensors report them per 24 h."""
    h = _hours(p)
    return 24.0 / h if h > 0 else 0.0


def _activity_state(c) -> str:
    """What it is busy with now (issue #6): a fit, a plan, a pump calibration, or idle."""
    a = c.activity
    if a.running("fit"):
        return "fitting"
    if a.running("plan"):
        return "planning"
    if c.pump.pump_cal is not None:
        return "calibrating the pump"
    if c.pump.pump_cal_asked:
        return "pump calibration requested"
    return "idle"


def _activity_attrs(c) -> dict:
    a = c.activity
    return {"fit": a.info("fit"), "plan": a.info("plan"),
            "pump_calibration": {"state": "running" if c.pump.pump_cal is not None else "requested"
                                 if c.pump.pump_cal_asked else "idle", "message": c.pump.pump_cal_msg,
                                 "progress": c.pump.cal_progress(_time.time()),
                                 "pump_mode": c.pump.pump_mode()}}


def _boiler_state(c):
    b = c.planner.boiler_now()
    return None if b is None else ("on" if b["on"] else "off")


HOW = {
    "gas_boiler": "'on' → your boiler controller on with 'water_temperature' (OpenTherm: "
                  "opentherm_gw.set_control_setpoint), "
                  "'off' → off. An on/off boiler only uses on/off.",
    "electric_element": "'on' → switch the element on (with a level: 'heat_kw' of its maximum), 'off' → off.",
    "pellet_stove": "'on' → the stove on at 'heat_kw' (its level or a matching setpoint), 'off' → off. Set its own "
                    "minimum on/off times (Hybrid: second heat source minimum on / off time).",
    "airco": "'on' → the airco to heat at 'heat_kw' (a fan level or a room setpoint that gives it), 'off' → off.",
}


def _boiler_attrs(c) -> dict:
    s = c.settings
    if not s.get("hybrid"):
        return {"reason": "hybrid off (switch 'Hybrid: a second heat source')"}
    b = c.planner.boiler_now() or {}
    kind = s.get("hybrid_source") or "gas_boiler"
    steps = c.planner.plan.steps if c.planner.plan else []
    now = _time.time()
    cur = next((x for x in steps if x["ts"] <= now < x["ts"] + PLAN_STEP_S), None)
    nxt = next((x for x in steps if x["ts"] > now and ((x.get("q_boiler") or 0) > 0) != bool(b.get("on"))), None)
    if kind in ("electric_element", "airco"):
        t = cur.get("t_out") if cur else None
        cop = None if t is None else cop_line(t, float(s.get("hybrid_cop_7") or 1), float(s.get("hybrid_cop_m7") or 1))
        cost = {"cop_now": _r(cop, "cop"), "eur_kwh_heat_now": _r(cur["price"] / cop, "price") if cur and cop else None}
    else:
        cost = {"eur_kwh_heat": _r(gas_heat_price(s), "price")}
    return {"kind": kind, "in": "room" if b.get("room") else "water",
            "available": bool(s.get("hybrid_available", True)),
            "source": b.get("source"),
            "heat_kw": b.get("heat_kw"), "level": _r(b["heat_kw"] / float(s["hybrid_boiler_max_kw"]), "ratio")
            if b.get("heat_kw") and float(s["hybrid_boiler_max_kw"]) > 0 else None,
            "water_temperature": b.get("water_temperature"),
            "modulating": bool(s.get("hybrid_modulating")),
            "parallel": bool(s.get("hybrid_parallel")) or bool(b.get("room")),
            "next_change": _iso(nxt["ts"]) if nxt else None, "mode": s.get("mode"),
            **cost, "electricity_price_now": cur.get("price") if cur else None,
            "how": "wire it yourself: " + HOW.get(kind, HOW["gas_boiler"]) + " unknown (no plan, hybrid off) → hand it "
                   "back to its own control."}


def _cost_attrs(c) -> dict:
    p = c.planner.plan
    if not p:
        return {}
    f = _per_day(p)
    return {"per": "24 h (plan totals scaled to a day; starts_in_plan and tank_runs count the whole plan)",
            "plan_hours": _r(_hours(p), "duration"),
            "baseline_cost": _r(p.baseline_cost * f, "money"), "saving": _r((p.baseline_cost - p.cost) * f, "money"),
            # the heat the plan leaves in the house above the thermostat's (included in baseline_cost)
            "stored_heat_credit": _r(getattr(p, "stored_heat_credit", 0.0) * f, "money"),
            "heat_kwh": _r(p.energy_heat * f, "energy_kwh"), "electricity_kwh": _r(p.energy_el * f, "energy_kwh"),
            "starts": _r(p.starts * f, "duration"), "starts_in_plan": p.starts,
            "comfort_kh_below_target": _r(p.comfort_kh_below * f, "temperature"),
            **({"gas_m3": _r(p.gas_m3 * f, "gas_m3"), "gas_cost": _r(p.gas_cost * f, "money"),
                "electricity_cost": _r((p.cost - p.gas_cost) * f, "money")}
               if c.settings.get("hybrid") else {}),
            # the planned Tank runs (ADR-0012; included in the totals above), only when the plan holds the tank
            **({"tank_cost": _r(getattr(p, "tank_cost", 0.0) * f, "money"),
                "tank_electricity_kwh": _r(getattr(p, "tank_el_kwh", 0.0) * f, "energy_kwh"),
                "tank_heat_kwh": _r(getattr(p, "tank_heat_kwh", 0.0) * f, "energy_kwh"),
                "tank_runs": getattr(p, "tank_runs", 0),
                # the heat pump's own reheat in the thermostat comparison (included in baseline_cost)
                "tank_baseline_cost": _r(getattr(p, "baseline_tank_cost", 0.0) * f, "money")}
               if p.steps and "tank" in p.steps[0] else {})}


def _radiator_heat(c):
    """Heat the radiators give the house now (kW): the emitter law on the live water node (water_x, the heating
    water's excess over the room). Unlike the heat pump's output it goes on after a stop while the water cools,
    and lags after a start while the water warms."""
    p = c.local_fit.params()
    if c.live.water_x is None:
        return None
    return _r(emit(p, c.live.water_x), "power_kw")


def _fit_attrs(c) -> dict:
    f = c.local_fit.fit
    if not f:
        return {}
    return {"message": f.message, "fitted_at": c.local_fit.fit_at.isoformat() if c.local_fit.fit_at else None,
            "house_r2": _r(f.house_r2, "ratio"), "house_rmse_24h": _r(f.house_rmse_24h, "temperature"),
            "hours_house": f.hours_house, "observed_heat_kw": f.observed_q,
            "validation": [{"start": _iso(ts), "measured": m, "model": s} for ts, m, s in f.validation],
            "local_air": f.local_air, "off_drop": f.off_drop, "water_loop": getattr(f, "water_loop", None),
            "house_diag": f.house_diag, "house_envelope": getattr(f, "house_envelope", None),
            "min_compressor_freq": _r(f.min_freq, "frequency_hz"), "qmin_hours": f.qmin_hours,
            "qmin_points": [{"t_out": t, "flow": fl, "q": q} for t, fl, q in f.qmin_points],
            "starts_used": f.n_starts, "start_profile": f.start_profile, "other_heat": getattr(f, "other_heat", None),
            "start_ramp_in_use": c.local_fit.build_ramp(int(c.settings["step_min"])),
            "heat_balance": c.local_fit.heat_balance()}


def _control_state(c):
    mode = c.settings.get("mode")
    if mode == "off":
        return "off"
    if mode != "on":
        return "shadow"
    st = c.frequency_report.steering_support()["state"]
    if st == "unsupported":
        return "shadow (Model not supported)"
    if st != "steerable":
        return "shadow (limits not verified)"
    if c.frequency_report.risk_open():
        return "shadow (confirm the notice under Repairs)"
    if getattr(c.live, "zone1", None) == "curve" and c.settings.get("control_target"):
        return "waiting (zone 1 not in direct mode)"
    if getattr(c.live, "zone1", None) == "room" and c.settings.get("control_target"):
        return "waiting (zone 1 on a room thermostat)"
    if getattr(c.live, "zone1", None) == "range" and c.settings.get("control_target"):
        return "waiting (restart the PanaProxy)"
    return "paused" if any(c.live.controller.is_paused(_time.time(), i)
                           for i in ("target", "alt", "defrost", "pump")) else "on"


def _control_attrs(c) -> dict:
    ctl = c.live.controller
    return {"log": [{**e, "ts": _iso(e["ts"])} for e in list(ctl.log)[:20]],
            "paused_until": {k: _iso(v) for k, v in ctl.paused.items()},
            "last_commands": [{**e, "ts": _iso(e["ts"])} for e in c.live.control_last],
            "items": {k: c.settings.get(f"control_{k}") for k in ("target", "alt", "pump")},
            "steering_support": c.frequency_report.steering_support(),
            "note": "mode shadow: the log shows what would be sent (dry run); mode on: what was sent (only for a "
                    "Steerable Model, its frequency limits verified; else shadow)"}


def _alt_now(c):
    v = c.live.alt_want
    return None if v is None else ("on" if v else "off")


def _alt_attrs(c) -> dict:
    st = _now_step(c) or {}
    if not c.settings.get("use_alt"):
        reason = "not used: switch on 'Use the alternative outdoor sensor'"
    else:
        reason = c.alt_decider.reason
    nxt = next(((t, n) for t, n in c.live.alt_needs[1:] if n), None)
    return {"reason": reason,
            "rule": "on when the wanted frequency is above the limit the heat pump applies at its reading without the "
                    "sensor (judged 1 K warmer); on up to 15 min before, kept on while needed within an hour, at least "
                    "an hour",
            "needed_now": c.live.alt_needs[0][1] if c.live.alt_needs else None,
            "next_need": _iso(nxt[0]) if nxt else None,
            "planned_kw": st.get("q_set"), "max_without_kw": st.get("q_max_off"), "max_with_kw": st.get("q_max"),
            "reading_offset_off": rnd(c.local_fit.params().air_offset, "temperature"),
            "sensor_on_reading": "T {:+g} {:+g}·T ({})".format(*c.live.alt_params()),
            "sensor_on_learned": c.alt_offset.fitted,
            "top108": c.live.alt_top108(), "on_by_heishaopt": c.alt_on_by_us,
            "actual_state": c.alt.state, "actual_from": c.alt.source, "reported_state": c.live.alt_reported,
            "reading_minus_real": None if c.alt.diff is None else rnd(c.alt.diff, "temperature"),
            # the boost only with HeishaOpt's defrost guard in HeishaMon's rules (heatpump/defrost_guard.py)
            "defrost_guard": c.defrost_guard.guard_info()}


def _alt_reading_attrs(c) -> dict:
    """The reading the unit's frequency steps go by: without the alternative sensor the air at the unit (+ the learned
    offset), with it T + offset + slope·T (the settings); whether the sensor is there, in use and on now."""
    try:
        off = rnd(c.local_fit.params().air_offset, "temperature")
    except Exception:  # noqa: BLE001  (no parameters yet)
        off = None
    return {"available": bool(c.sources.get(SRC_ALT)), "in_use": bool(c.settings.get("use_alt")),
            "offset_k": c.live.alt_params()[0], "slope": c.live.alt_params()[1], "offset_from": c.live.alt_params()[2],
            "reading_offset_off": off,
            "state": getattr(getattr(c, "alt", None), "state", None)}


def _table_attrs(c) -> dict:
    """The Model (models/catalogue.py): why this one, fitted model, frequency steps and limits, support."""
    mu = c.unit_live.unit_model()
    out = {"reason": c.local_fit.model_reason, "unit_map": mu.info() if mu else {"source": None},
           "frequency_steps": [{"reading_up_to": th, "max_hz": hz} for th, hz in (c.local_fit.freq_steps() or [])],
           # supported (in the catalogue) and tried on a user's unit
           "support": support_of(c.local_fit.model_code),
           # the steps go by the unit's own reading; with the alternative sensor on it reads T + offset + slope·T
           # (the panel draws the steps against the real air both ways)
           "alt_reading": _alt_reading_attrs(c)}
    lim = c.local_fit.frequency_limits()
    if lim:
        # the table shipped with HeishaOpt (nothing learned here)
        out["frequency_limits"] = [{**r, "origin": {k: "model file" for k in ("min_hz", "max_hz", "min_stable_hz")
                                                    if r.get(k) is not None}} for r in lim.rows]
    st = _now_step(c)
    if mu is not None and st and st.get("t_out") is not None:
        flow = st.get("flow") or DIRECT_MIN_C
        q = st.get("q_set") or 0.0
        mid = (mu.bottom_hz() + mu.top_hz()) / 2.0             # heat per Hz in the middle of the Model's range
        air = unit_air(st)                                     # the model at the air at the unit, as the plan
        out.update(t_out=st["t_out"], t_air_unit=air, flow=flow, unit_source=mu.source,
                   cop_now=_r(mu.cop(q or 1.0, air, flow, st.get("rh")), "cop"),
                   heat_per_hz_kw=_r(mu.heat(mid, air, flow, st.get("rh")) / mid, "power_kw"),
                   hz_range=[mu.bottom_hz(), mu.top_hz()])
    return out


def _comfort_attrs(c) -> dict:
    st = _now_step(c) or {}
    f = c.room_filter
    return {"min": st.get("tmin"), "max": st.get("tmax"),
            "band_low": st.get("band_low"), "band_high": st.get("band_high"),
            "target": c.settings.get("target_temp"),
            "room_reading": None if f.raw is None else rnd(f.raw, "temperature"),
            "room_estimate": None if f.value is None else rnd(f.value, "temperature")}


def _param_sensor(coord, k: str) -> WpoSensor:
    n = NUM_BY_KEY[f"p_{k}"]
    s = WpoSensor(
        coord, f"fit_{k}", f"Fitted {n.name.removeprefix('Model ')}",
        lambda c, k=k: _r(c.local_fit.fit.params.get(k), "parameter") if c.local_fit.fit else None, FIT_UNITS[k],
                  "mdi:chart-bell-curve-cumulative",
        lambda c, k=k: {"stderr": _r(c.local_fit.fit.stderr.get(k), "parameter") if c.local_fit.fit else None,
                        "in_use": c.settings.get(f"p_{k}")})
    s._attr_entity_registry_enabled_default = False    # the same values are in sensor.wpo_fit_status
    s._attr_entity_category = EntityCategory.DIAGNOSTIC
    return s


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    ents = [
        WpoBigSensor(c, "plan_heat", "Planned heat output now", lambda c: _now_step(c)["q_set"], "kW", "mdi:fire",
                  _plan_attrs),
        WpoPowerPlanSensor(c, "plan_power", "Planned electricity now", _power_now, "kW", "mdi:lightning-bolt",
                           _power_attrs),
        WpoSensor(c, "plan_flow", "Planned flow temperature now", lambda c: _now_step(c)["flow"], "°C",
                  "mdi:thermometer-water"),
        WpoLiveSensor(c, "water_target", "Water target now (direct)", lambda c: c.steer.target_now, "°C",
                  "mdi:thermometer-water", lambda c: {"reason": c.steer.target_reason,
                                                      "command": "SetZ1HeatRequestTemperature (direct mode)",
                                                      "buffer_offset_k": c.heishamon.buffer_offset()
                                                      if c.heishamon.buffer_seen == "ok" else None,
                                                      **c.live.target_info}),
        WpoSensor(c, "model_bias", "Model bias (unmodelled heat)", lambda c: _r(c.observer.bias_kw, "power_kw"), "kW",
                  "mdi:delta", lambda c: {"last_error_k": c.observer.last_error,
                                          "history": [{"time": _iso(t), "error_k": e, "bias_kw": b}
                                                      for t, e, b in c.observer.history]}),
        WpoSensor(c, "sources", "Sources", lambda c: sum(1 for v in c.sources.values() if v), None, "mdi:link-variant",
                  lambda c: {"in_use": c.sources, "notes": c.source_notes}, state_class=None),
        WpoSensor(c, "heat_power", "Heat power", lambda c: _r(c.live.heat_power, "power_kw"), "kW",
                  "mdi:water-thermometer",
                  lambda c: {"hot_water_now": c.live.dhw_now, "sensor_offset_k": rnd(c.dt_offset.offset, "temperature"),
                             "offset_learned_hours": rnd(c.dt_offset.hours, "duration"),
                             "offset_applied": c.dt_offset.hours >= OFFSET_MIN_H,
                             "how": "corrected flow × corrected ΔT: all heat into the water, the hot-water tank "
                                    "included; negative in a defrost or cooling (= House heat power + Hot water heat "
                                    "power; until 0.28 this sensor was the heat into the house only)",
                             **_corrections(c)}),
        WpoSensor(c, "house_heat_power", "House heat power", lambda c: _r(c.live.house_heat_power, "power_kw"), "kW",
                  "mdi:home-thermometer",
                  lambda c: {"how": "the Heat power while heating the house (negative in a defrost or cooling), 0 "
                                    "while "
                                    "heating the hot-water tank: what the house model is fitted on"}),
        WpoSensor(c, "hot_water_heat_power", "Hot water heat power",
                  lambda c: _r(c.live.hot_water_heat_power, "power_kw"), "kW",
                  "mdi:water-boiler", lambda c: {"how": "the Heat power while the valve is on the tank, else 0"}),
        WpoSensor(c, "corrected_flow_temperature", "Corrected flow temperature",
                  lambda c: _r(c.live.water_corrected.get("flow"), "temperature"), "°C", "mdi:thermometer-chevron-up",
                  _corrections),
        WpoSensor(c, "corrected_return_temperature", "Corrected return temperature",
                  lambda c: _r(c.live.water_corrected.get("inlet"), "temperature"), "°C",
                  "mdi:thermometer-chevron-down", _corrections),
        WpoSensor(c, "corrected_flow_rate", "Corrected flow rate",
                  lambda c: _r(c.live.water_corrected.get("lpm"), "flow_lpm"), "L/min", "mdi:pump",
                  lambda c: {**_corrections(c), "flow_sensor": c.flow_zero.info(_time.time())}),
        WpoSensor(c, "outdoor_air", "Outdoor air at the unit",
                  lambda c: (getattr(c.live, "outdoor_air", None) or {}).get("value"), "°C", "mdi:thermometer",
                  lambda c: {k: (getattr(c.live, "outdoor_air", None) or {}).get(k)
                             for k in ("base", "base_c", "offset_k")}),
        WpoEnergySensor(c, "heat_delivered", "Heat delivered", "delivered", "mdi:heat-wave"),
        WpoEnergySensor(c, "heat_delivered_house", "Heat delivered to house", "house", "mdi:home-thermometer"),
        WpoEnergySensor(c, "heat_delivered_hot_water", "Heat delivered to hot water", "hot_water", "mdi:water-boiler"),
        WpoEnergySensor(c, "heat_removed_cooling", "Heat removed by cooling", "cooling", "mdi:snowflake"),
        WpoEnergySensor(c, "heat_removed_defrost", "Heat removed by defrost", "defrost", "mdi:snowflake-melt"),
        WpoSensor(c, "radiator_heat", "Heat into the house (radiators)", _radiator_heat, "kW", "mdi:radiator",
                  lambda c: {"water_excess_k": None if c.live.water_x is None else rnd(c.live.water_x, "temperature"),
                             "water_correction_k": c.water_correction_live.value,
                             "how": "the radiator law on the heating water's temperature over the room: measured "
                                    "(outlet) "
                                    "while the pump runs, carried on by the water model when it stands still"}),
        WpoSensor(c, "cop_now", "COP now (measured)", lambda c: c.live.cop_now, None, "mdi:speedometer",
                  # the electricity now in kW, also from a kWh meter (its rate): the panel's chip and Energy flows (#92)
                  lambda c: {"electricity_kw": _r(getattr(c.live, "elec_now", None), "power_kw")}),
        WpoSensor(c, "other_heat", "Other heat sources (observed)", lambda c: c.other_heat.kw, "kW", "mdi:fireplace",
                  lambda c: c.other_heat.info()),
        WpoFittedSensor(c, "unit_map", "Fitted model: power now",
                        lambda c: (c.unit_live.unit_info().get("now") or {}).get("power_kw"), "kW", "mdi:heat-pump",
                        lambda c: c.unit_live.unit_info()),
        WpoSensor(c, "water_loop_model", "Water loop model: water capacity",
                  lambda c: (c.local_fit.water_loop or {}).get("water_mass"), "kWh/K", "mdi:pipe",
                  lambda c: c.pump.water_loop_info()),
        WpoSensor(c, "second_heat_source", "Second heat source (hybrid)", _boiler_state, None, "mdi:fire",
                  _boiler_attrs, state_class=None),
        WpoSensor(c, "second_heat_source_water_temperature", "Second heat source water temperature request",
                  lambda c: (c.planner.boiler_now() or {}).get("water_temperature"), "°C", "mdi:thermometer-water"),
        WpoSensor(c, "second_heat_source_heat", "Second heat source heat (planned)",
                  lambda c: None if c.planner.boiler_now() is None
                  else _r(c.planner.boiler_now()["heat_kw"], "power_kw"), "kW", "mdi:fire"),
        WpoSensor(c, "freq_wanted", "Frequency wanted",
                  lambda c: _r(c.live.target_info.get("freq_wanted"), "frequency_hz"), "Hz",
                  "mdi:sine-wave"),
        WpoSensor(c, "power_limit_hz", "Frequency limit from the power limit",
                  lambda c: _r(getattr(c.live, "hz_power", None), "frequency_hz"), "Hz", "mdi:transmission-tower",
                  lambda c: {"heat_kw": c.live.power_limit_heat(), "limit_w": c.planner.power_limit_w() or None,
                             "schedules": c.planner.power_schedule_info()}),
        WpoSensor(c, "freq_estimate", "Frequency estimate", lambda c: _half(c.live.target_info.get("freq_estimate")),
                  "Hz",
                  "mdi:sine-wave"),
        WpoLiveSensor(c, "health", "Sensor health", lambda c: c.health()[0], None, "mdi:heart-pulse",
                  lambda c: c.health()[1], state_class=None),
        WpoSensor(c, "plan_cost", "Plan cost per day",
                  lambda c: _r(c.planner.plan.cost * _per_day(c.planner.plan), "money"), "€", "mdi:cash",
                  _cost_attrs),
        WpoSensor(c, "plan_saving", "Plan saving per day",
                  lambda c: _r((c.planner.plan.baseline_cost - c.planner.plan.cost) * _per_day(c.planner.plan),
                               "money"),
                  "€", "mdi:piggy-bank"),
        WpoSensor(c, "saving_k_day", "Saving per K lower per day", lambda c: _r(c.planner.saving_k_day, "money"),
                  "€/K·d",
                  "mdi:thermometer-minus"),
        WpoSensor(c, "plan_status", "Plan status", lambda c: c.plan_message[:250], None, "mdi:information-outline",
                  state_class=None),
        WpoSensor(c, "comfort_target", "Room target now", lambda c: _now_step(c)["target"], "°C",
                  "mdi:thermometer", _comfort_attrs),
        WpoSensor(c, "steering", "Steering", _control_state, None, "mdi:steering", _control_attrs, state_class=None),
        WpoSensor(c, "heat_curve", "Heating curve (for the heat pump)",
                  lambda c: None if c.heat_curve.curve is None else
                  f"{c.heat_curve.curve.w_cold:g} °C at {c.heat_curve.curve.t_cold:g} °C, "
                  f"{c.heat_curve.curve.w_warm:g} °C from {c.heat_curve.curve.t_warm:g} °C",
                  None, "mdi:chart-bell-curve-cumulative", lambda c: c.heat_curve.info, state_class=None),
        WpoSensor(c, "hp_writes", "Heat pump writes (last hour)", lambda c: c.heishamon.writes.last_hour(_time.time()),
                  None,
                  "mdi:counter", lambda c: c.heishamon.writes_info()),
        WpoLiveSensor(c, "pump", "Pump duty", lambda c: c.pump._duty_now(), None, "mdi:pump",
                      lambda c: c.pump.pump_attrs()),
        WpoSensor(c, "alt_sensor", "Alternative outdoor sensor (advice)", _alt_now, None,
                  "mdi:thermometer-chevron-down",
                  _alt_attrs, state_class=None),
        WpoSensor(c, "model", "Heat pump Model", lambda c: c.local_fit.model_code or "none", None, "mdi:heat-pump",
                  _table_attrs, state_class=None),
        WpoSensor(c, "heat_pump_error", "Heat pump error", lambda c: c.errors.state(), None, "mdi:alert-circle",
                  lambda c: c.errors.attrs(), state_class=None),
        WpoSensor(c, "activity", "Activity", _activity_state, None, "mdi:progress-clock", _activity_attrs,
                  state_class=None),
        WpoBigSensor(c, "fit_status", "Fit status",
                  lambda c: "not run" if not c.local_fit.fit else ("ok" if c.local_fit.fit.ok else "failed"), None,
                  "mdi:check-decagram", _fit_attrs, state_class=None),
        WpoSensor(c, "fit_rmse", "Fit error (24 h simulation)",
                  lambda c: _r(c.local_fit.fit.house_rmse_24h, "temperature") if c.local_fit.fit else None, "K",
                  "mdi:target"),
        *[_param_sensor(c, k) for k in FITTED_KEYS],
    ]
    if from_market(c.settings):                            # the recorder keeps the prices for the graphs and the costs
        ents.append(WpoSensor(c, "market_price", "Market price (without tax)",
                              lambda c: rnd(price_at(c.forecast.market_now()[0], _time.time()), "price"), "€/kWh",
                              "mdi:transmission-tower", lambda c: {"source": "EpexPredictor"}))
    async_add_entities(ents)
