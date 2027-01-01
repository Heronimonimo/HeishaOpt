"""The Plan as everything else reads it: a row per plan step from the choices of the forward pass, and the totals."""
from __future__ import annotations

from typing import NamedTuple

import numpy as np

from ..models.house_model import Params, hz_at, into_store
from ..models.rounding import rnd
from ..models.unit_view import REF_FLOW
from .options import Option
from .plan_types import Plan, Settings, Step
from .state_space import StateSpace
from .step_physics import alt_needed, conditions, is_low, max_rows, pump_choice, qmax_step, src_cop_at, src_eur_kwh
from .timers import Act


class Chosen(NamedTuple):
    """The choice in a step."""
    step: Step
    option: Option
    mass: float | None                                 # °C: the building mass after it


class _Source(NamedTuple):
    """The second heat source in a step."""
    cost: float = 0.0                                  # €: fuel or electricity
    fuel: float = 0.0                                  # m³ or kg
    electricity: float = 0.0                           # kWh


def plan_from(sp: StateSpace, chosen: list[Chosen]) -> Plan:
    """The Plan of these choices."""
    p, s = sp.p, sp.s
    plan = Plan(ok=True, message="ok")
    ran = running = False                              # a Tank run, the compressor in the step before
    most = max_rows(p, s, [choice.step for choice in chosen])
    for k, (choice, row) in enumerate(zip(chosen, _rows(sp, chosen))):
        st, option, stage = choice.step, choice.option, choice.option.stage
        source = _source_use(s, st, option.source)
        electricity = st.price * stage.power * st.dt_h
        row |= {"cost": rnd(electricity + source.cost, "money")} | most[k]
        if s.hybrid:
            row |= _source_row(option, source)
        if s.source_heater:
            row["q_heater"] = rnd(option.source, "power_kw")    # the backup heater's: not a hybrid's
        if option.tank is not None:                    # ADR-0012
            row |= _tank_row(sp, k, option)
            if option.tank.run:
                plan.tank_cost += st.price * option.tank.power * st.dt_h
                plan.tank_el_kwh += option.tank.power * st.dt_h
                plan.tank_heat_kwh += sp.tank.heat[k] * option.tank.share * st.dt_h
                plan.tank_runs += 0 if ran else 1
            ran = option.tank.run
        plan.steps.append(row)
        plan.cost += electricity + source.cost
        plan.gas_cost += source.cost
        plan.gas_m3 += source.fuel
        plan.energy_heat += (stage.heat + option.source) * st.dt_h
        plan.energy_el += stage.power * st.dt_h
        # in the first step the timers know what came before it, in the others the plan itself (Timers.compressor_on)
        plan.starts += 1 if (option.starts if k == 0 else option.heat_pump_on and not running) else 0
        running = option.heat_pump_on
        plan.comfort_kh_below += max(0.0, st.target - (stage.room + stage.drop)) * st.dt_h
    if sp.tank is not None:
        _mark_run_ends(plan.steps)
    return plan


def where(p: Params, option: Option) -> dict:
    """The part of a step's row that says where the plan is after it, and what it does in it."""
    stage = option.stage
    row = {"t_room": rnd(stage.room + stage.drop, "temperature"), "drop": rnd(stage.drop, "temperature"),
           "q": rnd(stage.heat, "power_kw"), "q_set": rnd(option.heat, "power_kw"),
           "water": rnd(stage.room + stage.excess + into_store(p, stage.heat), "temperature")}
    if option.source > 0:
        row["q_boiler"] = rnd(option.source, "power_kw")
    if option.tank is not None:
        row |= {"tank_temp": rnd(option.after.tank, "temperature"), "tank": option.tank.run}
    return row


def nominal(p: Params, row: dict) -> dict:
    """What a plan's row says of where the plan is after the step, as the next plan's Step has it. Of a where() alone
    without its price: the second pass of a first plan often goes elsewhere (values.Nearby.known)."""
    room, water = row["t_room"] - row.get("drop", 0.0), row.get("water")
    excess = None if water is None else water - room - into_store(p, row["q"])
    act = Act(row["q_set"] > 0, (row.get("q_boiler") or 0.0) > 0, bool(row.get("tank")))
    return {"t_nom": room, "x_nom": excess, "tank_nom": row.get("tank_temp"), "act_nom": act,
            "price_nom": row.get("price")}


def _source_use(s: Settings, st: Step, heat: float) -> _Source:
    if not s.hybrid:
        return _Source()
    cost = src_eur_kwh(s, st) * heat * st.dt_h
    if heat <= 0:
        return _Source(cost)
    if s.source_elec:
        return _Source(cost, electricity=heat * st.dt_h / src_cop_at(s, st.t_out))
    if s.gas_kwh_m3 > 0 and s.boiler_eff > 0:
        return _Source(cost, fuel=heat * st.dt_h / (s.gas_kwh_m3 * s.boiler_eff))
    return _Source(cost)


def _rows(sp: StateSpace, chosen: list[Chosen]) -> list[dict]:
    """The house and the heat pump in every step."""
    p, s = sp.p, sp.s
    air, rh = conditions([choice.step for choice in chosen])
    heat = np.array([choice.option.heat for choice in chosen])
    limit = np.array([choice.step.q_limit or 0.0 for choice in chosen])
    outlet = [choice.option.stage.outlet for choice in chosen]
    outlet = np.array([REF_FLOW if water is None else water for water in outlet])
    outlet = outlet - [sp.heater_rise if choice.option.source > 0 else 0.0 for choice in chosen]    # its own outlet
    pump = pump_choice(p, s, heat, outlet, air, rh)
    flows = [None] * len(chosen) if pump is None else pump[0].tolist()
    hz, hz_limit = (hz_at(p, q, air, outlet, rh).tolist() for q in (heat, limit))
    return [_row(sp, *step) for step in zip(chosen, hz, hz_limit, flows)]


def _row(sp: StateSpace, choice: Chosen, hz: float, hz_limit: float, pump: float | None) -> dict:
    """The house and the heat pump in a step. From the fitted model: the frequency for its heat and for the most heat
    the power limit allows, and with the pump steering on the pump flow (l/min)."""
    p, s = sp.p, sp.s
    st, option, stage, mass = choice.step, choice.option, choice.option.stage, choice.mass
    heat, on, outlet = option.heat, option.heat > 0, stage.outlet
    most = st.qmax_heater if option.source > 0 and st.qmax_heater is not None else qmax_step(p, s, st)
    return {
        "ts": st.ts, **where(p, option),
        "tmin": st.tmin, "target": st.target, "tmax": st.tmax, "hmin": st.hmin, "hmax": st.hmax,
        "flow": rnd(outlet, "temperature"),
        "mode": "off" if not on else "low" if is_low(p, s, st, heat) else "normal",
        "cop": rnd(stage.heat / stage.power, "cop") if on and stage.power > 0 else None,
        "start_ramp": on and sp.timers.ramp_step(option.after.heat_pump) < sp.timers.steady,
        "p_el": rnd(stage.power, "power_kw"),
        "price": rnd(st.price, "price"), "price_est": st.price_est,
        "t_out": rnd(st.t_out, "temperature"),
        "t_air_unit": rnd(st.t_air_unit, "temperature"),
        "t_reading": rnd(st.t_reading, "temperature"),
        "t_reading_alt": rnd(st.t_reading_alt, "temperature"),
        "irr": round(st.irr), "wind": rnd(st.wind, "wind"), "rh": None if st.rh is None else round(st.rh),
        "hz": round(hz),
        "t_mass": rnd(mass, "temperature"),
        "alt_sensor": alt_needed(st, heat),
        "pump_lpm_plan": rnd(pump, "flow_lpm") if on else None,
        "q_max": rnd(most, "power_kw"),
        "q_max_off": rnd(st.qmax_off, "power_kw"),
        "q_limit": rnd(st.q_limit, "power_kw"),
        "p_limit": rnd(st.p_limit, "power_kw"),
        "limit_by": list(st.limit_by) or None,
        "q_other": rnd(st.q_other, "power_kw") if st.q_other else 0.0,
        "hz_limit": None if st.q_limit is None else round(hz_limit),
    }


def _source_row(option: Option, use: _Source) -> dict:
    """The second heat source in a step."""
    on, source_on = option.heat > 0, option.source > 0
    return {
        "q_boiler": rnd(option.source, "power_kw"),
        "boiler_flow": rnd(option.stage.source_flow, "temperature"),
        "gas_m3": rnd(use.fuel, "gas_m3"), "gas_cost": rnd(use.cost, "money"),
        "source_el_kwh": rnd(use.electricity, "energy_kwh"),
        "source": "both" if on and source_on else "heat pump" if on else "boiler" if source_on else "off",
    }


def _tank_row(sp: StateSpace, k: int, option: Option) -> dict:
    """A planned Tank run's electricity and heat in a step (the run itself and the tank after it: where())."""
    tank = option.tank
    return {"tank_pel": rnd(tank.power, "power_kw"),
            "tank_q": rnd(sp.tank.heat[k] * tank.share, "power_kw")}


def _mark_run_ends(rows: list[dict]) -> None:
    """On each step of a Tank run the tank at the run's end: the Tank target the steering gives it (Tank preloading)."""
    end = None
    for row in reversed(rows):
        if not row["tank"]:
            end = None
            continue
        end = row["tank_temp"] if end is None else end
        row["tank_end"] = end
