"""The heating plan: dynamic programming over the room temperature and everything else the plan tells apart
(state_space.py). The backward pass (backward.py) works out the value of every state a plan can get to, from the
horizon's end to now; the forward pass then follows the best choice (options.py) from the actual state. The cost:
electricity (and the second heat source's fuel), the comfort penalty (free inside the soft band; between a soft and a
hard edge it grows quadratically to its full slope, below_min_penalty, and linearly beyond) and a small one per
start."""
from __future__ import annotations

from dataclasses import replace
from typing import NamedTuple

import numpy as np

from ..config import CFG
from ..models.house_model import Params, flow_for, mass_step, qmin_at
from .options import Options
from .plan_rows import Chosen, nominal, plan_from, where
from .plan_types import Plan, Settings, Step, TankIn
from .reach import Corridor, start_state
from .state_space import State, StateSpace, floor_penalty
from .step_limits import with_limits, with_heat_value
from .step_physics import StepPhysics, cop_at, mass_nominal
from .thermostat import held_heat, thermostat
from .values import PlanValues

_P = CFG["plan"]
STEP_MB = _P["step_mb"]              # MB: the most the values of one step may take (_choices)
MASS_PASSES = _P["mass_passes"]      # the most times the plan is worked out, each time along its own path ...
MASS_OFF = _P["mass_off_k"]          # K: ... for a building mass further than this from what the backward pass read
COMFORT_END_H = _P["comfort_end_h"]  # h: the room at the horizon's end counts as if it stayed so for this long
TOO_MANY = ("no plan: the minimum times are too long together, choose shorter ones "
            "(heat pump, hot water or second heat source)")


def optimise(p: Params, s: Settings, steps: list[Step], t0: float, on0: bool, m0: float | None = None,
             b_on0: bool = False, d0: float = 0.0, x0: float | None = None, hold_first: bool = False,
             tank: TankIn | None = None, run0: int | None = None, heating0: bool | None = None,
             heat0: float | None = None) -> Plan:
    """The plan. run0: the whole plan steps the heat pump has heated the house (heating0; None: on0) or not before the
    first step, for its min on / min off time (#83: a plan that took a run of 15 minutes as done with its min on time of
    60 showed off while the steering held it on); None: long enough. m0: the building-mass temperature now (None or
    mass_coupling 0: one node). The backward pass reads the mass along a nominal room path (Step.t_nom: the previous
    plan's, else the target). A plan that goes elsewhere (the first one, another wish, a room that jumped) is worked
    out again along its own path, and the cheapest is taken. tank: the hot-water tank (TankIn; None: no tank in the
    plan, the plan as without one). heat0: kW the heat pump gives now (None: off or not known)."""
    if not p.mass_coupling:
        m0 = None
    if tank is not None and len(tank.fall) < len(steps):
        tank = None
    steps = with_heat_value(p, s, with_limits(p, s, steps))
    cop_memo: dict = {}                                # the COP tables, shared by all passes

    def work_out(along: list[Step], first_on: bool | None) -> tuple[StateSpace, list[Chosen]] | str:
        return _choices(p, s, along, t0, on0, m0, b_on0, d0, x0, first_on, cop_memo, tank, run0, heating0, heat0)

    found = _passes(p, work_out, steps, m0, on0 if hold_first else None, tank)
    if isinstance(found, str):
        return Plan(message=found)
    if not found.settled and not hold_first:
        # air and walls that affect each other strongly: the passes can go round and round near a dearer plan (#203:
        # heating on 0.6 K above the target, 0.44 € dearer than stopping). So from there with the other first step too
        def if_allowed(along: list[Step], first_on: bool) -> tuple[StateSpace, list[Chosen]] | str:
            tried = work_out(along, first_on)
            as_asked = isinstance(tried, str) or tried[1][0].option.heat_pump_on == first_on
            return tried if as_asked else "the minimum times do not allow it"

        on = found.chosen[0].option.heat_pump_on
        other = _passes(p, if_allowed, _along(p, steps, found.chosen), m0, not on, tank)
        if not isinstance(other, str) and other.cost < found.cost:
            found = other
    sp, chosen = found.sp, found.chosen
    plan = plan_from(sp, chosen)
    start = start_state(sp, steps[0], t0, x0, d0, on0, b_on0, run0, heating0)
    spent, held = thermostat(sp, steps, start, m0)
    plan.stored_heat_credit = steps[-1].heat_eur * (held_heat(sp, chosen[-1].option.after, chosen[-1].mass) - held)
    plan.baseline_cost = spent + plan.stored_heat_credit
    return plan


class _Found(NamedTuple):
    """The cheapest plan of some passes, € as _cost. settled: the last pass got the building mass where it was read."""
    sp: StateSpace
    chosen: list[Chosen]
    cost: float
    settled: bool


def _passes(p: Params, work_out, steps: list[Step], m0: float | None, first_on: bool | None,
            tank: TankIn | None) -> _Found | str:
    """A plan worked out again along its own path until the building mass fits, or the message of a first pass without
    a plan. work_out(steps, first_on): one pass; first_on: the heat pump on or off in the first step (None: free)."""
    best, settled = None, False
    for _ in range(MASS_PASSES):
        found = work_out(steps, first_on)
        if isinstance(found, str):
            return best or found
        sp, chosen = found
        cost = _cost(sp, chosen, tank and tank.t0)
        settled = m0 is None or _mass_off(steps, m0, chosen) <= MASS_OFF
        if best is None or cost < best.cost:
            best = _Found(sp, chosen, cost, settled)
        if settled:
            break
        steps = _along(p, steps, chosen)
    return best._replace(settled=settled)


def _along(p: Params, steps: list[Step], chosen: list[Chosen]) -> list[Step]:
    """The steps with this plan's path as the one to read the values along."""
    return [replace(st, **nominal(p, where(p, choice.option))) for st, choice in zip(steps, chosen)]


def _mass_off(steps: list[Step], m0: float, chosen: list[Chosen]) -> float:
    """K: how far the building mass gets from the one the backward pass read (mass_nominal)."""
    read = mass_nominal(steps, m0)
    return max((abs(choice.mass - mass) for choice, mass in zip(chosen, read[1:])), default=0.0)


def _cost(sp: StateSpace, chosen: list[Chosen], tank: float | None) -> float:
    """€: what a plan costs as the plan weighs it (Option.value), but along its path, not read between the nodes.
    tank: its temperature now."""
    cost = 0.0
    for choice in chosen:
        cost += choice.option.now + (floor_penalty(sp, choice.step, tank) if sp.tank else 0.0)
        tank = choice.option.after.tank
    return cost + _end_cost(sp, chosen[-1].step, chosen[-1].option.after.room, tank)


def _end_cost(sp: StateSpace, last: Step, room: float, tank: float) -> float:
    """€: at the horizon's end, the heat the room holds at its worth (less than at the target costs, more pays; the
    building mass's heat counts in every step), the room below the target, and the tank's shortfall below its target
    at the cost to reheat it (else the plan would leave it empty), below the floor the floor's penalty as in a step."""
    off = sp.s.comfort_weight * sp.p.heat_loss * last.make_eur * (room - last.target) ** 2      # € per hour
    cost = (sp.pen_lo * max(0.0, last.tmin - room) + COMFORT_END_H * off
            + last.heat_eur * sp.p.thermal_mass * (last.target - room))
    if sp.tank is None:
        return cost
    return cost + (sp.tank.end_k * max(0.0, sp.tank.target - tank) + floor_penalty(sp, last, tank))


def _forward(sp: StateSpace, steps: list[Step], values, start: State, mass: float | None,
             first_on: bool | None, heat0: float | None) -> list[Chosen] | str:
    """The best choice in each step from the actual state on, or a message. first_on: the heat pump on (True) or off
    (False) in the first step, if it may be. heat0: kW it gives now (None: off or not known)."""
    options = Options(sp)
    options.before = heat0
    chosen, state = [], start
    for k, st in enumerate(steps):
        physics = StepPhysics(sp.p, sp.s, sp.A, st, mass, sp.cop_memo)
        after = values.at(k + 1, physics, state)
        found = options.at(physics, k, state, after)
        if k == 0 and first_on is not None:
            # a plan made during a step that has begun keeps the heat pump on or off in it: a start or stop only on
            # the step's boundary (3 Dec 22:49: a first plan after a restart started a step half over: 4 min run)
            found = [option for option in found if option.heat_pump_on == first_on] or found
        if not found:
            found = options.at(physics, k, State(*sp.timers.way_out(state.timers), *state[3:]), after)
        if not found:
            return f"no feasible action at step {k}"
        best = min(found, key=lambda option: option.value)
        mass = None if mass is None else mass_step(mass, best.after.room, st.dt_h)
        chosen.append(Chosen(st, best, mass))
        options.before = best.heat or None
        state = best.after
    return chosen


def _choices(p: Params, s: Settings, steps: list[Step], t0: float, on0: bool, m0: float | None,
             b_on0: bool = False, d0: float = 0.0, x0: float | None = None, first_on: bool | None = None,
             cop_memo: dict | None = None, tank: TankIn | None = None, run0: int | None = None,
             heating0: bool | None = None, heat0: float | None = None) -> tuple[StateSpace, list[Chosen]] | str:
    """The best choice in each step, or a message (optimise() may ask more than once). Dynamic programming: from the
    last step back the values of every state that can be reached (values.py, backward.py: the heat in levels), then
    from now on the best choice in each step (options.py: the heat between the levels too, so the plan needs no
    averaging afterwards). Only in the rooms where the plan is expected; when it comes near their edge, once more in
    a wider corridor (reach.Corridor). A state (state_space.State) is the room, the heating water, the drop after a
    stop, the tank and the timers: the minimum on and off times, the Start-up profile, the second heat source's and
    a Tank run's. x0: the water excess now (None: steady for the heat now). first_on: as in
    _passes(). tank: the hot-water tank (ADR-0012)."""
    if not steps:
        return "no steps (prices or weather missing)"
    sp = StateSpace(p, s, steps, t0, tank)
    # the timers' states multiply (heat pump × second heat source × Tank run): long minimum times together make a plan
    # that takes too much memory and time (#141). No plan then, rather than a coarser one (owner, 25 Dec 2026)
    if sp.step_mb() > STEP_MB:
        return TOO_MANY
    sp.prepare(steps, cop_memo)
    V_end = np.array([[_end_cost(sp, steps[-1], room, node) for room in sp.grid] for node in sp.TN])
    start = start_state(sp, steps[0], t0, x0, d0, on0, b_on0, run0, heating0)
    corridor = Corridor.first(sp, steps, start.room)
    while corridor:
        values = PlanValues(sp, steps, mass_nominal(steps, m0), V_end, start, corridor)
        chosen = _forward(sp, steps, values, start, m0, first_on, heat0)
        if isinstance(chosen, str):
            return chosen
        corridor = corridor.wider([start.room] + [choice.option.after.room for choice in chosen])
    return sp, chosen


def saving_per_k_day(p: Params, s: Settings, t_out: float, target: float, price: float, rh: float | None = None,
                     air: float | None = None) -> float:
    """What lowering the room 1 K for a day saves (€), at these conditions (air: the air at the outdoor unit, the
    fitted model's; None: t_out)."""
    q = p.heat_loss * max(0.0, target - t_out)
    air = t_out if air is None else air
    q = max(q, qmin_at(p, air, None, rh, air))
    f = max(s.flow_min, min(s.flow_max, flow_for(p, q, target)))
    c = cop_at(p, s, q, f, air, rh)
    return p.heat_loss * 24.0 / c * price
