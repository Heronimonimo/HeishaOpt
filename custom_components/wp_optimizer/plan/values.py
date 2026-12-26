"""The values of a plan's states, step by step, kept small (#141): StepValues for one step, Checkpoints for which steps
are kept, Nearby for a small part of the others, PlanValues for the forward pass to read."""
from __future__ import annotations

import math

from ..config import CFG
from .backward import BackwardPass
from .interpolation import between
from .plan_types import Step
from .reach import Area, Reach
from .state_space import State, StateSpace
from .step_physics import StepPhysics
from .step_values import StepValues

_P = CFG["plan"]
VALUES_MB = _P["values_mb"]            # MB: the values a plan keeps (Checkpoints)
NEAR_STEPS = _P["near_steps"]          # Nearby: the previous plan's path from so many steps before to after,
NEAR_K = _P["near_k"]                  # K: and so far around it (room, water, tank)


class Checkpoints:
    """One value object per step 0 … n within VALUES_MB (#141: with a hot-water tank they came to 1.8 GB and more, and
    Home Assistant was killed for lack of memory). When they do not all fit, the last ones make room, but for every
    L-th: the forward pass, which starts at step 0, has them made again from there (the same arithmetic, so the same
    values). make(k, the value of k + 1) → the value of k (with .nbytes), or None: it cannot be made from that one.
    dropped(k, value): called for each one that makes room."""

    def __init__(self, n: int, last, make, dropped):
        self.n, self.make, self.dropped = n, make, dropped
        self.every = math.isqrt(n) + 1
        self.kept = {n: last}
        self.bytes = last.nbytes

    def fill(self, k: int, passing: bool = False) -> bool:
        """Make every missing step down to k, from the nearest one kept. False: one could not be made. passing: on the
        way down no more than VALUES_MB allows need stay; else at least those from k to the next L-th do."""
        j = min(i for i in self.kept if i >= k)
        value = self.kept[j]
        for i in range(j - 1, k - 1, -1):
            value = self.make(i, value)
            if value is None:
                return False
            self._keep(i, value, i if passing else i + self.every)
        return True

    def forget_before(self, k: int) -> None:
        for i in [i for i in self.kept if i < k]:
            self.bytes -= self.kept.pop(i).nbytes

    def _keep(self, k: int, value, stay: int) -> None:
        """Keep this one; the steps up to `stay` do not make room."""
        self.kept[k] = value
        self.bytes += value.nbytes
        while self.bytes > VALUES_MB * 1e6:
            spare = max((i for i in self.kept if (self.n - i) % self.every), default=None)   # never every L-th
            if spare is None or spare <= stay:
                break
            value = self.kept.pop(spare)
            self.bytes -= value.nbytes
            self.dropped(spare, value)


class Nearby:
    """A small part of the values Checkpoints drops: what a plan near the previous plan's path (Step.t_nom, x_nom,
    tank_nom) can read. The new plan, 15 minutes later, usually goes there too, so most of them need not be made again.
    They are the same values, and at() gives them only where they hold everything the plan can read."""

    def __init__(self, sp: StateSpace, steps: list[Step], reach: Reach):
        self.sp, self.steps, self.reach, self.kept = sp, steps, reach, {}

    def keep(self, k: int, values: StepValues) -> None:
        path = [st for st in self.steps[max(0, k - 2 - NEAR_STEPS):k - 1 + NEAR_STEPS] if st.x_nom is not None]
        if not path or k in self.kept:
            return
        (room, excess, tank), before = NEAR_K, self.reach.physics(k - 1)
        rooms, excesses = [st.t_nom for st in path], [st.x_nom for st in path]
        bounds = self.reach.after(before, min(rooms) - room, max(rooms) + room, max(0.0, min(excesses) - excess),
                                  max(excesses) + excess)
        area, nodes = self.reach.area(*bounds).within(values.area), range(self.sp.NT)
        if self.sp.tank is not None:
            tanks = [st.tank_nom for st in path if st.tank_nom is not None]
            if not tanks:
                return
            nodes = self._nodes(self.sp.tank.after(k - 1, min(tanks) - tank)[0],
                                self.sp.tank.after(k - 1, max(tanks) + tank)[1])
        self.kept[k] = values.around(area, nodes), nodes

    def at(self, k: int, bounds: tuple, tank: float) -> StepValues | None:
        """The values at step k, for a plan that can be within these bounds then, from this tank in the step before;
        None: they reach further than what is kept."""
        values, nodes = self.kept.get(k, (None, None))
        if values is None or not self.reach.inside(values.area, *bounds):
            return None
        if self.sp.tank is not None:
            need = self._nodes(*self.sp.tank.after(k - 1, tank))
            if need.start < nodes.start or need.stop > nodes.stop:
                return None
        return values

    def forget_before(self, k: int) -> None:
        for i in [i for i in self.kept if i < k]:
            del self.kept[i]

    def _nodes(self, low: float, high: float) -> range:
        """The tank nodes around these temperatures."""
        first, last = between(self.sp.TN, low)[0][0], between(self.sp.TN, high)[1][0]
        return range(first, last + 1)


class PlanValues:
    """The values of a plan's states, for its forward pass: at(k, …) from step 1 on, in order. origin: the state the
    plan starts from; None: work out every state, as when a plan turns out to leave the area reach.py gave."""

    def __init__(self, sp: StateSpace, steps: list[Step], mass: list, end, origin: State | None = None):
        self.n = len(steps)
        self.work = BackwardPass(sp, steps, mass, origin)
        self.reach = Reach(sp, self.work.physics) if origin else None
        self.end = StepValues.at_end(sp, end)
        self.whole = Area(0, sp.NW, 0, sp.G)
        self.times_whole = 0                           # how often an area proved too small
        self.areas: dict = self.reach.areas(0, self.n, origin.room, origin.excess) if origin else {}
        self.first_areas = dict(self.areas)
        self.near = Nearby(sp, steps, self.reach) if origin else None
        self._fill_from_end(1)

    def _make(self, k: int, after: StepValues) -> StepValues | None:
        return self.work.step(k, after, self.areas.get(k, self.whole))

    def _fill_from_end(self, k: int) -> None:
        self.steps = Checkpoints(self.n, self.end, self._make, self._dropped)
        if not self.steps.fill(k, passing=True):
            self._work_out_whole(k)

    def _dropped(self, k: int, values: StepValues) -> None:
        if self.near:
            self.near.keep(k, values)

    def _work_out_whole(self, k: int) -> None:
        self.times_whole += 1
        self.reach, self.areas, self.near = None, {}, None
        self._fill_from_end(k)

    def at(self, k: int, physics: StepPhysics, state: State) -> StepValues:
        """The values at step k, read by the step before it (its physics) from this state."""
        room, excess = state.room, state.excess
        self.steps.forget_before(k)
        bounds = self.reach.after(physics, room, room, excess, excess) if self.reach else None
        if self.near:
            self.near.forget_before(k)
            values = None if k in self.steps.kept else self.near.at(k, bounds, state.tank)
            if values is not None:
                return values
        if self.reach and k not in self.steps.kept:    # made again: only what can be reached from here
            j = min(self.steps.kept)
            for i, area in self.reach.areas(k - 1, j, room, excess).items():
                if k <= i < j:
                    self.areas[i] = area.within(self.first_areas[i])
        if self.reach and not self.reach.inside(self.areas[k], *bounds):
            self._work_out_whole(k)
        if not self.steps.fill(k):
            self._work_out_whole(k)
        return self.steps.kept[k]

    def __len__(self) -> int:
        return self.n + 1

    def __getitem__(self, k: int):
        """All values at step k (state index, room), for the tests."""
        if not 0 <= k <= self.n:
            raise IndexError(k)
        if not self.steps.fill(k):
            self._work_out_whole(k)
        return self.steps.kept[k].full()
