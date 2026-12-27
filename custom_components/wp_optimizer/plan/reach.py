"""Which states are worth working out for a plan: the timer states that can occur, the rooms near its path (Corridor),
and per step an area of rooms and water temperatures it can get to (Reach). The areas are bounds from the least and the
most heat a step can have, not a search; whoever uses them checks them (PlanValues.at, BackwardPass.step)."""
from __future__ import annotations

import bisect
import itertools
from typing import NamedTuple

from ..config import CFG
from ..models.house_model import qmin_at, unit_air, water_steady, water_step
from .plan_types import Step
from .state_space import GRID_STEP, State, StateSpace
from .timers import TimerState

NEAR_STEPS = CFG["plan"]["near_steps"]            # Corridor: the path from so many steps before to after ...
CORRIDOR_K = CFG["plan"]["corridor_k"]            # K: ... and so far around it
EDGE_K = CFG["plan"]["corridor_edge_k"]           # K: a path that comes nearer to its edge needs a wider one


class Area(NamedTuple):
    """A part of the grid: the water nodes w0 … w1 − 1 and the rooms g0 … g1 − 1."""
    w0: int
    w1: int
    g0: int
    g1: int

    @property
    def size(self) -> int:
        return (self.w1 - self.w0) * (self.g1 - self.g0)

    def within(self, other: Area) -> Area:
        """The part shared with other; other itself where that is too narrow to interpolate in."""
        w0, w1 = max(self.w0, other.w0), min(self.w1, other.w1)
        g0, g1 = max(self.g0, other.g0), min(self.g1, other.g1)
        wide = w1 - w0 >= min(2, other.w1 - other.w0) and g1 - g0 >= 2
        return Area(w0, w1, g0, g1) if wide else other


def start_state(sp: StateSpace, step: Step, room: float, excess: float | None, drop: float, on: bool, source_on: bool,
                steps_done: int | None, heating: bool | None = None) -> State:
    """The state now. room: as measured, the drop included. excess None: steady for minimum load, or a little warm
    water after a stop. heating: whether the house's heating is on for the minimum times, also while a hot-water run
    interrupts it (None: as the compressor, on); steps_done: how long it has been on or off (None: long enough; 0: it
    starts or stops with the first step)."""
    tank, times = sp.tank, sp.timers
    drop = min(0.0, drop) if sp.ND > 1 else 0.0
    if excess is None or not sp.water:
        least = qmin_at(sp.p, unit_air(step), None, step.rh, step.t_reading)
        excess = water_steady(sp.p, least) if on else 2.0
    long_off = times.off - 1
    heating = on if heating is None else heating
    if steps_done is None:
        heat_pump = times.long_on if heating else long_off
    elif heating:
        heat_pump = min(long_off + steps_done, times.long_on)      # 0: still off, long enough to start
    else:
        heat_pump = min(steps_done - 1, long_off) if steps_done > 0 else times.long_on
    source = 0 if times.sources == 1 else times.sources - 1 if source_on else times.source_off - 1
    run = min(tank.run0, times.runs - 1) if tank is not None else 0
    return State(heat_pump, source, run, room - drop, excess, drop, tank.t0 if tank is not None else 0.0)


def reachable_timers(sp: StateSpace, start: State | None) -> list[TimerState]:
    """The timer states a plan from start can get to; None: all of them."""
    times = sp.timers
    if start is None:
        return [TimerState(*state) for state in
                itertools.product(range(times.heat_pumps), range(times.sources), range(times.runs))]
    # the forward pass' way out when nothing is allowed: on for long enough, no Tank run
    todo = [start.timers] + [TimerState(times.long_on, source, 0) for source in range(times.sources)]
    seen = set()
    while todo:
        state = todo.pop()
        if state in seen:
            continue
        seen.add(state)
        for source in {times.source_after(state.source, False), times.source_after(state.source, True)} - {None}:
            for on in (False, True):
                heat_pump = times.heat_pump_after(state.heat_pump, on)
                if heat_pump is not None:
                    todo.append(TimerState(heat_pump, source, 0))
            if sp.tank is not None:
                todo += [TimerState(heat_pump, source, run) for heat_pump in times.heat_pump_in_run(state.heat_pump)
                         for run in (times.run_after(state.run), times.run_done)]
    return sorted(seen)


class Corridor:
    """The rooms a plan is worked out in: at step k the rooms low[k] … high[k] − 1 of the grid, around those expected
    then and a little before and after. Beyond them the values go on in a straight line. That is mostly less than they
    are, as they bend upwards over the room, so a better plan outside shows: its path comes near the edge, and then the
    plan is worked out again in a wider corridor."""

    def __init__(self, sp: StateSpace, lows: list, highs: list):
        """lows, highs: the coldest and the warmest room expected at the steps 0 … n, °C."""
        self.sp, self.lows, self.highs = sp, lows, highs
        near = [slice(max(0, k - NEAR_STEPS), k + NEAR_STEPS + 1) for k in range(len(lows))]
        self.low = [min(max(int(self._place(min(lows[some]) - CORRIDOR_K)), 0), sp.G - 2) for some in near]
        self.high = [max(min(int(self._place(max(highs[some]) + CORRIDOR_K)) + 2, sp.G), 2) for some in near]

    @classmethod
    def first(cls, sp: StateSpace, steps: list[Step], room: float) -> Corridor:
        """For a plan from this room: along the previous plan's path (Step.t_nom), else between the hard limits."""
        path = [room]
        for st in steps:
            path.append(path[-1] if st.t_nom is None else st.t_nom)
        if any(st.t_nom is not None for st in steps):
            return cls(sp, path, path)
        return cls(sp, [room] + [min(room, st.tmin if st.hmin is None else st.hmin) for st in steps],
                   [room] + [max(room, st.tmax if st.hmax is None else st.hmax) for st in steps])

    @classmethod
    def whole(cls, sp: StateSpace, n: int) -> Corridor:
        """Every room of the grid."""
        return cls(sp, sp.grid[:1] * (n + 1), sp.grid[-1:] * (n + 1))

    def wider(self, path: list) -> Corridor | None:
        """One along this path too; None: the path kept away from the edges."""
        far, places = EDGE_K / GRID_STEP, [self._place(room) for room in path]
        if all((low == 0 or at >= low + far) and (high == self.sp.G or at <= high - 1 - far)
               for at, low, high in zip(places, self.low, self.high)):
            return None
        return Corridor(self.sp, list(map(min, self.lows, path)), list(map(max, self.highs, path)))

    def area(self, k: int) -> Area:
        return Area(0, self.sp.NW, self.low[k], self.high[k])

    def _place(self, room: float) -> float:
        return (room - self.sp.lo) / GRID_STEP


class Reach:
    """The rooms of the corridor and the water excesses a plan can get to; physics(k): the StepPhysics of step k."""

    def __init__(self, sp: StateSpace, physics, corridor: Corridor):
        self.sp, self.physics, self.corridor = sp, physics, corridor
        self.hottest = max(sp.s.flow_max, sp.s.boiler_flow_max if len(sp.blev) > 1 else 0.0)

    def after(self, physics, room_a: float, room_b: float, excess_a: float, excess_b: float) -> tuple:
        """The bounds (room from, to, excess from, to) after a step from a room and an excess within these bounds."""
        sp, dt = self.sp, physics.st.dt_h
        source = max(sp.blev)
        to_room = source if sp.s.source_room else 0.0
        most = physics.qhi + source - to_room
        low, high, cooled, warmth_low, warmth_high = 0.0, 0.0, 0.0, 0.0, most
        if sp.water:
            step = sp.wtab if dt == sp.wt_dt else lambda x, q: water_step(sp.p, x, q, dt)
            (low, warmth_low), (high, warmth_high) = step(excess_a, 0.0), step(excess_b, most)
            cooled = step(excess_b, 0.0)[0]
        changes = [physics.a * room + physics.b * warmth + physics.c - room
                   for room in (room_a, room_b) for warmth in (warmth_low, warmth_high + to_room)]
        room_1, room_2 = room_a + changes[0], room_b + changes[3]
        high = max(cooled, min(high, self.hottest - room_a))       # heating stops at the highest flow temperature
        change = max(abs(d) for d in changes)                        # the excess is over the room after the step
        return room_1, room_2, low - change, high + change

    def area(self, room_a: float, room_b: float, excess_a: float, excess_b: float) -> Area:
        """The nodes around these bounds."""
        sp = self.sp
        g0 = min(max(int((room_a - sp.lo) / GRID_STEP) - 1, 0), sp.G - 2)
        g1 = max(min(int((room_b - sp.lo) / GRID_STEP) + 3, sp.G), g0 + 2)
        if sp.NW == 1:
            return Area(0, 1, g0, g1)
        w0 = min(max(bisect.bisect_right(sp.XN, excess_a) - 1, 0), sp.NW - 2)
        w1 = max(min(bisect.bisect_left(sp.XN, excess_b) + 1, sp.NW), w0 + 2)
        return Area(w0, w1, g0, g1)

    def areas(self, k: int, n: int, room: float, excess: float) -> dict[int, Area]:
        """The area of every step k … n for a plan at this room and water excess at step k."""
        grid, nodes = self.sp.grid, self.sp.XN
        out = {k: self.area(room, room, excess, excess)}
        for i in range(k, n):
            w0, w1, g0, g1 = out[i]
            reached = self.area(*self.after(self.physics(i), grid[g0], grid[g1 - 1], nodes[w0], nodes[w1 - 1]))
            out[i + 1] = reached.within(self.corridor.area(i + 1))
        return out

    def inside(self, k: int, area: Area, room_a: float, room_b: float, excess_a: float, excess_b: float) -> bool:
        """Whether these bounds lie within the area at step k; its edge at the corridor's own edge does not count."""
        sp, (_, _, low, high) = self.sp, self.corridor.area(k)
        return ((area.g0 == low or room_a >= sp.grid[area.g0]) and (area.g1 == high or room_b <= sp.grid[area.g1 - 1])
                and (area.w0 == 0 or excess_a >= sp.XN[area.w0])
                and (area.w1 == sp.NW or excess_b <= sp.XN[area.w1 - 1]))
