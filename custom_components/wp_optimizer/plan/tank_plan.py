"""The hot-water tank in the plan (ADR-0012 stage 2): the optimiser's tank input (optimizer.TankIn) from the Tank model
(models/tank_model.py), the tank settings and the plan steps. Pure logic, no Home Assistant.

Per plan step: the tank's fall outside a run (the model's standing loss and use for that hour), what a whole run step
adds (the learned run's heat over the tank's heat capacity) and the run's electricity: the learned run's where enough
runs were measured near the step's outdoor temperature (model.learned_at), else the run's heat over the unit map's
COP at the tank's water temperature (the tank + run_water_k), linear between the floor and the target. A step whose
run electricity does not fit under its power limit (*Power limit for the plan* and the schedules: Step.p_limit) holds
no run (ADR-0012 decision 9: a run cannot be capped, so all or nothing).

reheat_cost: the heat pump's own reheat over the same steps (a run whenever the tank falls the reheat delta below the
Normal tank target, to the target), for the plan comparison's baseline (ADR-0012 stage 3)."""
from __future__ import annotations

import math

from ..config import CFG
from ..models.house_model import local_hour, unit_air, unit_of
from .optimizer import TankIn

_T = CFG["tank"]
NODE_K = _T["plan_node_k"]          # K: the plan's tank nodes between the floor and the target at most this far apart
BELOW_K = _T["run_below_k"]         # K: a run starts or goes on only with the tank this far below the target
WATER_K = _T["run_water_k"]         # K: the water a run heats with above the tank (the unit map's COP there)


def tank_nodes(floor: float, target: float) -> list[float]:
    """The plan's tank axis: floor − 1, the floor … the target (at most NODE_K apart), target + 1. The floor and the
    target are nodes: the floor's penalty and the run's end are exact there."""
    n = max(2, int(math.ceil((target - floor) / NODE_K - 1e-9)) + 1)
    return [floor - 1.0] + [floor + (target - floor) * i / (n - 1) for i in range(n)] + [target + 1.0]


def tank_input(model, steps: list, p, *, floor: float, target: float, min_run_min: float, t0: float | None,
               running: bool = False, mode: str | None = None) -> TankIn | None:
    """The optimiser's tank input, or None when the plan cannot hold the tank: no usable model, no tank temperature
    now, a target not above the floor, or no step where a run is known (no learned run and no unit-map value)."""
    if model is None or not model.ready or t0 is None or not steps or target <= floor + 0.5:
        return None
    dt_min = steps[0].dt_h * 60.0
    n = max(1, int(math.ceil(float(min_run_min) / dt_min - 1e-9)))
    nodes = tank_nodes(floor, target)
    try:
        unit = unit_of(p)
    except Exception:  # noqa: BLE001 - no unit map: the learned runs only
        unit = None
    fall, gain, pel0, pel1, heat, per_k = [], [], [], [], [], []
    for st in steps:
        fall.append(model.fall_k(local_hour(st.ts), st.dt_h))
        q = model.run_heat(st.t_out, mode)
        e = model.run_elec(st.t_out, mode) if model.learned_at(st.t_out, mode) else None
        e0 = e1 = None
        if q is not None and q > 0:
            if e is not None and e > 0:
                e0, e1 = e, 0.0                        # the learned run: its measured electricity
            elif unit is not None:                     # else the unit map's COP at the tank's water temperature
                try:
                    hi = q / unit.cop(q, unit_air(st), target + WATER_K, st.rh)
                    lo = q / unit.cop(q, unit_air(st), floor + WATER_K, st.rh)
                    e0, e1 = hi, (hi - lo) / (target - floor)
                except Exception:  # noqa: BLE001 - no map value here: no run in this step
                    e0 = None
        top = None if e0 is None else max(e0 + e1 * (y - target) for y in (nodes[0], nodes[-1]))
        ok = top is not None and top > 0 and (st.p_limit is None or top + st.aux_on_kw <= st.p_limit)
        gain.append(model.gain_k(q, st.dt_h) if ok else 0.0)
        pel0.append(e0 if ok else 0.0)
        pel1.append(e1 if ok else 0.0)
        heat.append(q if ok else 0.0)
        if ok:
            per_k.append(e0 / q)                        # kWh of electricity per kWh of the tank's heat at the target
    if not per_k:
        return None
    price = sum(st.price for st in steps) / len(steps)
    end_k = model.capacity * sum(per_k) / len(per_k) * price
    return TankIn(floor=float(floor), target=float(target), nodes=nodes, min_run_steps=n, t0=float(t0), fall=fall,
                  gain=gain, pel0=pel0, pel1=pel1, heat=heat, end_k=end_k, below_k=BELOW_K, run0=n if running else 0)


def reheat_cost(tank: TankIn, steps: list, delta: float, plan_end: float | None = None) -> float:
    """€ of the heat pump's own reheat over the plan's steps from the tank now (the plan comparison's baseline): a run
    starts when the tank is `delta` below the target and heats it to the target, at each step's price and the run's
    electricity (tank.pel0/pel1). A step where the plan cannot hold a run (tank.gain 0: no known run, or above the
    power limit) delays it. The end: the baseline's shortfall below the target less the plan's (plan_end: the planned
    tank at the horizon end) at tank.end_k, so both are compared at the same tank."""
    y, run, cost = tank.t0, False, 0.0
    for k, st in enumerate(steps[:len(tank.fall)]):
        f, g = tank.fall[k], tank.gain[k]
        if not run and y < tank.target - delta:
            run = True
        if run and g > 0:
            frac = min(1.0, max(0.0, (tank.target - y + f) / g))
            cost += st.price * (tank.pel0[k] + tank.pel1[k] * (y - tank.target)) * frac * st.dt_h
            y += g * frac
            run = frac >= 1.0 and y - f < tank.target - 1e-6
        y -= f
    end = 0.0 if plan_end is None else max(0.0, tank.target - plan_end)
    return cost + tank.end_k * (max(0.0, tank.target - y) - end)
