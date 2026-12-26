"""Which states a plan can get to from where it starts, so that the backward pass works out only those: the timer states that
can occur, and per step an area of rooms and water temperatures. The areas are bounds from the least and the most heat a step
can have, not a search; whoever uses them checks them (PlanValues.at, _BackwardPass.step)."""
from __future__ import annotations

import bisect
from typing import NamedTuple

from ..models.house_model import qmin_at, unit_air, water_steady, water_step
from .plan_types import Step
from .state_space import GRID_STEP, StateSpace, timers


class Start(NamedTuple):
    """The state a plan starts from."""
    heat_pump: int                                     # the timers' states
    source: int
    run: int
    room: float
    excess: float                                      # K: the water over the room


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


def start_state(sp: StateSpace, step: Step, room: float, excess: float | None, on: bool, source_on: bool,
                run0: int | None) -> Start:
    """The state now. excess None: steady for minimum load, or a little warm water after a stop; run0: the steps the heat
    pump has been on or off (None: long enough; 0: it starts or stops with the first step)."""
    tank = sp.tank
    if excess is None or not sp.water:
        least = qmin_at(sp.p, unit_air(step), None, step.rh, step.t_reading)
        excess = water_steady(sp.p, least) if on else 2.0
    longest_off, longest_on = sp.noff - 1, sp.noff + sp.mon - 1
    if run0 is None:
        heat_pump = longest_on if on else longest_off
    elif on:
        heat_pump = min(sp.noff + run0 - 1, longest_on)            # 0: still off, long enough to start
    else:
        heat_pump = min(run0 - 1, longest_off) if run0 > 0 else longest_on
    source = 0 if sp.MB == 1 else sp.bnoff + sp.bnon - 1 if source_on else sp.bnoff - 1
    run = min(tank.run0, sp.TR - 1) if tank is not None and tank.run0 > 0 and sp.TR > 1 else 0
    return Start(heat_pump, source, run, room, excess)


def reachable_timers(sp: StateSpace, start: Start | None) -> list[tuple]:
    """The timer states (heat pump, second heat source, Tank run) a plan from start can get to; None: all of them."""
    if start is None:
        return [(m, mb, run) for m in range(sp.M) for mb in range(sp.MB) for run in range(sp.TR)]
    go_on, source_on, _, _ = timers(sp)
    # the forward pass' way out when nothing is allowed: on for long enough, no Tank run
    todo, seen = [start[:3]] + [(sp.noff + sp.mon - 1, mb, 0) for mb in range(sp.MB)], set()
    while todo:
        state = todo.pop()
        if state in seen:
            continue
        seen.add(state)
        m, mb, run = state
        for mb2 in {source_on(mb, False), source_on(mb, True)} - {None}:
            for on in (False, True):
                m2, _ = go_on(m, on)
                if m2 is not None:
                    todo.append((m2, mb2, 0))
                    if on and sp.tank is not None:
                        todo.append((m2, mb2, min(run + 1, sp.TR - 1)))
    return sorted(seen)


class Reach:
    """The rooms and water excesses a plan can get to; physics(k): the StepPhysics of step k."""

    def __init__(self, sp: StateSpace, physics):
        self.sp, self.physics = sp, physics
        self.hottest = max(sp.s.flow_max, sp.s.boiler_flow_max if len(sp.blev) > 1 else 0.0)

    def after(self, physics, room_a: float, room_b: float, excess_a: float, excess_b: float) -> tuple:
        """The bounds (room from, to, excess from, to) after a step from a room and an excess within these bounds."""
        sp, dt = self.sp, physics.st.dt_h
        source = max(sp.blev)
        to_room = source if sp.s.source_room else 0.0
        most = physics.qhi + source - to_room
        low, high, warmth_low, warmth_high = 0.0, 0.0, 0.0, most
        if sp.water:
            step = sp.wtab if dt == sp.wt_dt else lambda x, q: water_step(sp.p, x, q, dt)
            (low, warmth_low), (high, warmth_high) = step(excess_a, 0.0), step(excess_b, most)
        changes = [physics.a * room + physics.b * warmth + physics.c - room
                   for room in (room_a, room_b) for warmth in (warmth_low, warmth_high + to_room)]
        room_1, room_2 = room_a + changes[0], room_b + changes[3]
        high = max(excess_b, min(high, self.hottest - room_a))     # heating stops at the highest flow temperature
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
            out[i + 1] = self.area(*self.after(self.physics(i), grid[g0], grid[g1 - 1], nodes[w0], nodes[w1 - 1]))
        return out

    def inside(self, area: Area, room_a: float, room_b: float, excess_a: float, excess_b: float) -> bool:
        """Whether these bounds lie within the area; its edge at the grid's own edge does not count."""
        sp = self.sp
        return ((area.g0 == 0 or room_a >= sp.grid[area.g0]) and (area.g1 == sp.G or room_b <= sp.grid[area.g1 - 1])
                and (area.w0 == 0 or excess_a >= sp.XN[area.w0])
                and (area.w1 == sp.NW or excess_b <= sp.XN[area.w1 - 1]))
