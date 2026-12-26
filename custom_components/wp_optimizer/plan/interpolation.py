"""Reading the plan's values between their nodes: linear in the room, the drop, the water's excess and the tank."""
from __future__ import annotations

import bisect
from typing import NamedTuple

from .state_space import GRID_STEP, StateSpace


class Place(NamedTuple):
    """Where a state lies between the nodes: the same for every timer state."""
    room: int                                          # the grid point below it ...
    part: float                                        # ... and how far on to the next
    corners: tuple                                     # ((node, weight), …) of drop, water and tank together
    beyond: float                                      # €: the penalty for a room or tank below its axis


def between(nodes: list, value: float) -> tuple:
    """((node, weight), (next node, weight)) of a value; beyond an end the end itself."""
    last = len(nodes) - 1
    if value <= nodes[0]:
        return (0, 1.0), (1, 0.0)
    if value >= nodes[-1]:
        return (last - 1, 0.0), (last, 1.0)
    i = bisect.bisect_right(nodes, value) - 1
    part = (value - nodes[i]) / (nodes[i + 1] - nodes[i])
    return (i, 1.0 - part), (i + 1, part)


class Interpolation:
    def __init__(self, sp: StateSpace):
        self.sp = sp

    def place(self, room: float, excess: float, drop: float, tank: float) -> Place:
        sp = self.sp
        at, beyond = (room - sp.lo) / GRID_STEP, 0.0
        if at <= 0:
            i, part, beyond = 0, 0.0, -at * GRID_STEP * sp.pen_lo
        elif at >= sp.G - 1:
            i, part = sp.G - 2, 1.0
        else:
            i = int(at)
            part = at - i
        drops = self._drops(drop) if sp.ND > 1 else ((0, 1.0),)
        waters = between(sp.XN, excess) if sp.NW > 1 else ((0, 1.0),)
        tanks = ((0, 1.0),)
        if sp.NT > 1:
            tanks = between(sp.TN, tank)
            beyond += max(0.0, sp.TN[0] - tank) * sp.pen_lo
        corners = tuple(((d * sp.NW + w) * sp.NT + t, by_drop * by_water * by_tank)
                        for d, by_drop in drops if by_drop
                        for w, by_water in waters if by_water
                        for t, by_tank in tanks if by_tank)
        return Place(i, part, corners, beyond)

    def _drops(self, drop: float) -> tuple:
        """between() for the drop's levels, which lie evenly from 0 down."""
        last = self.sp.ND - 1
        at = min(max(-drop / self.sp.A * last, 0.0), float(last))
        i = min(int(at), last - 1)
        return (i, 1.0 - (at - i)), (i + 1, at - i)

    def read(self, values, base: int, place: Place) -> float:
        """The value at a place for a timer state's number (Timers.base); values: per state index a row over the
        rooms."""
        first, i, part = base * self.sp.NC, place.room, place.part
        total = 0.0
        for node, weight in place.corners:
            row = values[first + node]
            total += weight * (row[i] * (1 - part) + row[i + 1] * part)
        return total + place.beyond
