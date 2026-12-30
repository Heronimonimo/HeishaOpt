"""The plan comparison's thermostat: it holds the target, whatever the price, in the same steps as the plan and with the
same physics (options.Here.stage: the heating water, the start-up profile, the drop after a stop) and minimum on and off
times. Only what the plan decides differs. Until b61 it heated with the water at once at its full temperature, so in a
house that starts and stops a lot the plan seemed to save up to 25 % more than it did (#176)."""
from __future__ import annotations

from ..config import CFG
from ..models.energy_balance import house_heat
from ..models.house_model import mass_step, water_mass
from .options import Here, Options, Stage
from .plan_types import Step
from .state_space import State, StateSpace
from .step_physics import StepPhysics

_P = CFG["plan"]
BACKOFF = _P["baseline_backoff_kw"]          # kW: it backs off in these steps when the emitters cannot deliver
RECOVER_H = _P["thermostat_recover_h"]       # h: the time in which it makes up for a room off the target


def held_heat(sp: StateSpace, state: State, mass: float | None) -> float:
    """kWh in the house and its heating water above 0 °C: only differences mean something."""
    water = water_mass(sp.p) * (state.room + state.excess) if sp.water else 0.0
    return house_heat(sp.p, state.room, mass) + water


def thermostat(sp: StateSpace, steps: list[Step], state: State, mass: float | None) -> tuple[float, float]:
    """From the plan's own start: (what it costs in €, held_heat at the end). Without hot water, a second heat source
    and the alternative outdoor sensor."""
    options, times, cost = Options(sp), sp.timers, 0.0
    for k, st in enumerate(steps):
        physics = StepPhysics(sp.p, sp.s, sp.A, st, mass, sp.cop_memo)
        here = Here(options, physics, k, None, state)
        heat = _wanted(physics, state, sp.p.thermal_mass)
        after = times.heat_pump_after(state.heat_pump, heat > 0)
        if after is None:                              # too soon to stop (on at minimum load) or to start
            heat = physics.qlo if heat <= 0 and physics.qhi > 0 else 0.0
            after = times.heat_pump_after(state.heat_pump, heat > 0)
        stage = _running(here, heat, times.ramp_step(after)) if heat > 0 and after is not None else None
        if stage is None:                              # off, also when even minimum load makes the water too warm
            after = times.heat_pump_after(state.heat_pump, False) or 0
            stage = here.stage(0.0, times.steady, 0.0)
        cost += stage.cost
        state = State(after, 0, 0, stage.room, stage.excess, stage.drop, state.tank)
        mass = None if mass is None else mass_step(mass, stage.room, st.dt_h)
    return cost, held_heat(sp, state, mass)


def _wanted(physics: StepPhysics, state: State, thermal_mass: float) -> float:
    """kW: the heat that keeps the room at the target, and makes up for what it is off now. Below minimum load: on at
    minimum load while the room is below the target."""
    st, off = physics.st, physics.st.target - (state.room + state.drop)
    keep = ((1.0 - physics.a) * st.target - physics.c) / physics.b
    most = physics.qhi if st.qmax_off is None else min(physics.qhi, st.qmax_off)
    heat = min(most, keep + thermal_mass * off / RECOVER_H)
    if most <= 0:
        return 0.0
    return heat if heat >= physics.qlo else physics.qlo if off > 0 else 0.0


def _running(here: Here, heat: float, ramp: int) -> Stage | None:
    """The step with this heat, or the most the emitters can take. None: not even minimum load."""
    lowest = here.physics.qlo
    stage = here.stage(heat, ramp, 0.0)
    while stage is None and heat > lowest:
        heat = max(lowest, heat - BACKOFF)
        stage = here.stage(heat, ramp, 0.0)
    return stage
