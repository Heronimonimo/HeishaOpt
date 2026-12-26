"""The hot-water tank in the plan (ADR-0012 stage 2): the optimiser's tank input (plan_types.TankIn) from the Tank model
(models/tank_model.py), the tank settings and the plan steps. Pure logic, no Home Assistant.

Per plan step: the tank's fall outside a run (the model's standing loss and use for that hour), what a whole run step
adds (the learned run's heat over the tank's heat capacity) and the run's electricity: the learned run's where enough
runs were measured near the step's outdoor temperature (model.learned_at), else the run's heat over the unit map's
COP at the tank's water temperature (the tank + run_water_k), linear between the floor and the target. A step whose
run electricity does not fit under its power limit (*Power limit for the plan* and the schedules: Step.p_limit) holds
no run (ADR-0012 decision 9: a run cannot be capped, so all or nothing).

Tank preloading (ADR-0012 decision 11): with a Maximum tank target above the Normal tank target (`top`) the tank
axis goes on to it and a run may end anywhere up to it; the plan stores heat where that pays. Above the Normal tank
target nothing is learned yet (the runs went to it): the standing loss there is the learned one scaled by the tank's
excess over its surroundings (ambient_c), (tank − ambient) / (target − ambient), and a learned run's electricity
rises by the unit map's slope per K, relative to the map's value at the target. The tank is layered and the water
leaving it is not measured: all of it is in the sensor's K (models/tank_model.py).

Hot-water hours (#87): with *Hot water from* and *Hot water until* set, a run starts and goes on only within them
(run_hours). Outside them the plan holds a run only for a tank that would fall below the Tank floor, for its Minimum run
time, and never lets the tank run down to get one (rescue_eur).

reheat_cost: the heat pump's own reheat over the same steps (a run whenever the tank falls the reheat delta below the
Normal tank target, to the target), for the plan comparison's baseline (ADR-0012 stage 3)."""
from __future__ import annotations

import math

from ..config import CFG
from ..models.house_model import local_hour, unit_air, unit_of
from .plan_types import TankIn
from .tariff import _minutes

_T = CFG["tank"]
NODE_K = _T["plan_node_k"]          # K: the plan's tank nodes between the floor and the target at most this far apart
BELOW_K = _T["run_below_k"]         # K: a run starts or goes on only with the tank this far below the target
WATER_K = _T["run_water_k"]         # K: the water a run heats with above the tank (the unit map's COP there)
# K: outside the hot-water hours a run only for a tank that would fall below the floor + this
RESCUE_K = _T["rescue_k"]
RESCUE_EUR = _T["rescue_eur"]       # €: what such a run counts extra in the plan's choice (not in its cost)
TARGET_MIN_C = float(_T["target_min_c"])   # °C: the lowest Tank target the heat pump takes (SET11)
DELTA_K = float(_T["calm_delta_k"])        # K: the reheat delta when it is not known
AMBIENT_C = _T["ambient_c"]         # °C: the tank's surroundings (the standing loss above the Normal tank target)


def own_start(delta: float | None) -> float:
    """Below this tank temperature the heat pump starts a run by itself, whatever the Tank floor: the lowest Tank target
    it takes less its reheat delta (TOP22; its sign does not matter)."""
    return TARGET_MIN_C - (DELTA_K if delta is None else abs(delta))


def plan_floor(floor: float, delta: float | None) -> float:
    """The Tank floor the plan keeps to: the setting, but not below where the heat pump starts by itself (own_start)."""
    return max(float(floor), min(TARGET_MIN_C, own_start(delta)))


def tank_nodes(floor: float, target: float, top: float | None = None) -> list[float]:
    """The plan's tank axis: floor − 1, the floor … the target (at most NODE_K apart), with Tank preloading on to the
    Maximum tank target `top` (at most NODE_K apart), then the last + 1. The floor, the target and the top are nodes:
    the floor's penalty, the end value and a run's end are exact there."""
    n = max(2, int(math.ceil((target - floor) / NODE_K - 1e-9)) + 1)
    out = [floor - 1.0] + [floor + (target - floor) * i / (n - 1) for i in range(n)]
    if top is not None and top > target + 1e-9:
        m = max(1, int(math.ceil((top - target) / NODE_K - 1e-9)))
        out += [target + (top - target) * i / m for i in range(1, m + 1)]
    return out + [out[-1] + 1.0]


def run_hours(steps: list, start, end, n: int) -> tuple[list, list] | None:
    """(per step whether a run may start in it, whether a run may go on in it) for the hot-water hours from `start`
    until `end` (local "HH:MM" or time; an end before the start crosses midnight), or None: the same time, no limit. A
    run starts only where its Minimum run time (n steps) fits; hours shorter than that: in any step within them."""
    m0, m1 = _minutes(start), _minutes(end)
    if m0 is None or m1 is None or m0 == m1:
        return None
    length = (m1 - m0) % 1440
    inside = [(local_hour(st.ts) * 60 - m0 + 1e-6) % 1440 + st.dt_h * 60 <= length + 1e-3 for st in steps]
    if length < n * steps[0].dt_h * 60 - 1e-6:
        return list(inside), inside
    return [all(inside[k:k + n]) for k in range(len(inside))], inside


def hours_fit(start, end, step_min: float = 15.0) -> bool:
    """A plan step (a quarter hour) fits in the hot-water hours; else no planned run would ever fall in them."""
    m0, m1 = _minutes(start), _minutes(end)
    if m0 is None or m1 is None or m0 == m1:
        return True                                    # no hours: any time
    length = (m1 - m0) % 1440
    return any((q * step_min - m0) % 1440 + step_min <= length for q in range(int(1440 / step_min)))


def outside_run(rows: list, start, end, now: float) -> float | None:
    """When the plan's first run outside the hot-water hours starts (a timestamp), None without one: the plan holds it
    only to keep the tank above the Tank floor. A run that started within the hours, or before now, does not count."""
    m0, m1 = _minutes(start), _minutes(end)
    if m0 is None or m1 is None or m0 == m1:
        return None
    for k, r in enumerate(rows):
        if r.get("tank") and not (k and rows[k - 1].get("tank")) and r["ts"] >= now \
                and (local_hour(r["ts"]) * 60 - m0 + 1e-6) % 1440 >= (m1 - m0) % 1440:
            return r["ts"]
    return None


def tank_input(model, steps: list, p, *, floor: float, target: float, min_run_min: float, t0: float | None,
               running: bool = False, mode: str | None = None, top: float | None = None,
               hours: tuple | None = None, own_max: float | None = None) -> TankIn | None:
    """The optimiser's tank input, or None when the plan cannot hold the tank: no usable model, no tank temperature
    now, a target not above the floor, or no step where a run is known (no learned run and no unit-map value). hours:
    the hot-water hours (from, until), see run_hours. own_max: the hottest tank the heat pump heats to by itself (the
    manifest's tank_max_c; None: not known): the plan counts on no more, whatever the targets."""
    if own_max is not None:
        target, top = min(target, own_max), None if top is None else min(top, own_max)
    if model is None or not model.ready or t0 is None or not steps or target <= floor + 0.5:
        return None
    dt_min = steps[0].dt_h * 60.0
    n = max(1, int(math.ceil(float(min_run_min) / dt_min - 1e-9)))
    top = target if top is None else max(float(target), float(top))
    pre = top > target + 1e-9                          # Tank preloading: the store goes on above the target
    nodes = tank_nodes(floor, target, top)
    try:
        unit = unit_of(p)
    except Exception:  # noqa: BLE001 - no unit map: the learned runs only
        unit = None
    fall, fall2, gain, pel0, pel1, pel2, heat, per_k = [], [], [], [], [], [], [], []
    loss_per_k = model.loss_k / (target - AMBIENT_C) if pre and target > AMBIENT_C + 1.0 else 0.0
    for st in steps:
        fall.append(model.fall_k(local_hour(st.ts), st.dt_h))
        fall2.append(loss_per_k * st.dt_h)
        q = model.run_heat(st.t_out, mode)
        e = model.run_elec(st.t_out, mode) if model.learned_at(st.t_out, mode) else None
        e0 = e1 = None
        e2 = 0.0
        if q is not None and q > 0:
            learned = e is not None and e > 0
            hi = lo = None
            if unit is not None and (pre or not learned):   # the unit map's COP at the tank's water temperature
                try:
                    hi = q / unit.cop(q, unit_air(st), target + WATER_K, st.rh)
                    lo = q / unit.cop(q, unit_air(st), floor + WATER_K, st.rh)
                except Exception:  # noqa: BLE001 - no map value here: no run in this step (unless learned)
                    hi = lo = None
            if learned:
                e0, e1 = e, 0.0                        # the learned run: its measured electricity
                # above the target the map's rise per K, relative to its value there
                if pre and hi is not None and hi > 0:
                    e2 = max(0.0, e * (hi - lo) / (target - floor) / hi)
            elif hi is not None:                       # else the map's, linear between the floor and the target and on
                e0, e1 = hi, (hi - lo) / (target - floor)
        peak = None if e0 is None else max(e0 + e1 * (y - target) + e2 * max(0.0, y - target)
                                           for y in (nodes[0], nodes[-1]))
        ok = peak is not None and peak > 0 and (st.p_limit is None or peak + st.aux_on_kw <= st.p_limit)
        gain.append(model.gain_k(q, st.dt_h) if ok else 0.0)
        pel0.append(e0 if ok else 0.0)
        pel1.append(e1 if ok else 0.0)
        pel2.append(e2 if ok else 0.0)
        heat.append(q if ok else 0.0)
        if ok:
            per_k.append(e0 / q)                        # kWh of electricity per kWh of the tank's heat at the target
    if not per_k:
        return None
    price = sum(st.price for st in steps) / len(steps)
    end_k = model.capacity * sum(per_k) / len(per_k) * price
    ok = run_hours(steps, *hours, n) if hours is not None else None
    return TankIn(floor=float(floor), target=float(target), nodes=nodes, min_run_steps=n, t0=float(t0), fall=fall,
                  gain=gain, pel0=pel0, pel1=pel1, heat=heat, end_k=end_k, below_k=BELOW_K, run0=n if running else 0,
                  top=top, fall2=fall2, pel2=pel2, start_ok=ok[0] if ok else None, go_ok=ok[1] if ok else None,
                  rescue_k=RESCUE_K, rescue_eur=RESCUE_EUR)


def reheat_cost(tank: TankIn, steps: list, delta: float, plan_end: float | None = None) -> float:
    """€ of the heat pump's own reheat over the plan's steps from the tank now (the plan comparison's baseline): a run
    starts when the tank is `delta` below the target and heats it to the target, at each step's price and the run's
    electricity (tank.pel0/pel1). A step where the plan cannot hold a run (tank.gain 0: no known run, or above the
    power limit) delays it. The end: the baseline's shortfall below the target less the plan's (plan_end: the planned
    tank at the horizon end) at tank.end_k, so both are compared at the same tank."""
    y, run, cost = tank.t0, False, 0.0
    for k, st in enumerate(steps[:len(tank.fall)]):
        f, g = tank.fall[k] + tank.fall2[k] * max(0.0, y - tank.target), tank.gain[k]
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
