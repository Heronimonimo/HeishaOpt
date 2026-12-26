"""The values of a plan's states, step by step, kept small (#141): StepValues for one step, Checkpoints for which steps
are kept, PlanValues for the forward pass to read."""
from __future__ import annotations

import math


from ..config import CFG
from .backward import BackwardPass
from .plan_types import Step
from .reach import Area, Reach
from .state_space import State, StateSpace
from .step_physics import StepPhysics
from .step_values import StepValues

VALUES_MB = CFG["plan"]["values_mb"]   # MB: the values a plan keeps (Checkpoints)


class Checkpoints:
    """One value object per step 0 … n within VALUES_MB (#141: with a hot-water tank they came to 1.8 GB and more, and
    Home Assistant was killed for lack of memory). When they do not all fit, the last ones make room, but for every
    L-th: the forward pass, which starts at step 0, has them made again from there (the same arithmetic, so the same
    values). make(k, the value of k + 1) → the value of k (with .nbytes), or None: it cannot be made from that one."""

    def __init__(self, n: int, last, make):
        self.n, self.make = n, make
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
            self.bytes -= self.kept.pop(spare).nbytes


class PlanValues:
    """The values of a plan's states, for its forward pass: at(k, …) from step 1 on, in order. origin: the state the
    plan starts from; None: work out every state, as when a plan turns out to leave the area reach.py gave."""

    def __init__(self, sp: StateSpace, steps: list[Step], mass: list, end, origin: State | None = None,
                 path: list | None = None):
        self.path = path
        self.n = len(steps)
        self.work = BackwardPass(sp, steps, mass, origin)
        self.reach = Reach(sp, self.work.physics) if origin else None
        self.end = StepValues.at_end(sp, end)
        self.whole = Area(0, sp.NW, 0, sp.G)
        self.times_whole = 0                           # how often an area proved too small
        self.areas: dict = self.reach.areas(0, self.n, origin.room, origin.excess) if origin else {}
        if path:
            self._corridor(sp, path)
        self.first_areas = dict(self.areas)
        self._fill_from_end(1)

    SMEAR, ROOM_K, WATER_K, TANK_K = 4, .15, 1.0, 1.0

    def _corridor(self, sp, path) -> None:
        import numpy as np
        self.work.corridor = {}
        tanks = np.array(sp.TN)
        for k in range(self.n + 1):
            near = path[max(0, k - self.SMEAR):k + self.SMEAR + 1]
            r, x, y = ([s[i] for s in near] for i in (3, 4, 6))
            self.areas[k] = self.reach.area(min(r) - self.ROOM_K, max(r) + self.ROOM_K, min(x) - self.WATER_K,
                                            max(x) + self.WATER_K).within(self.areas[k])
            a = max(int(np.searchsorted(tanks, min(y) - self.TANK_K, "right")) - 1, 0)
            b = int(np.searchsorted(tanks, max(y) + self.TANK_K, "left"))
            on = np.zeros(sp.NT, bool)
            on[a:b + 1] = True
            self.work.corridor[k] = on

    def _make(self, k: int, after: StepValues) -> StepValues | None:
        return self.work.step(k, after, self.areas.get(k, self.whole))

    def _fill_from_end(self, k: int) -> None:
        self.steps = Checkpoints(self.n, self.end, self._make)
        if not self.steps.fill(k, passing=True):
            self._work_out_whole(k)

    def _work_out_whole(self, k: int) -> None:
        self.times_whole += 1
        self.reach, self.areas = None, {}
        self._fill_from_end(k)

    def at(self, k: int, physics: StepPhysics, room: float, excess: float) -> StepValues:
        """The values at step k, read by the step before it (its physics) from this room and water excess."""
        self.steps.forget_before(k)
        if self.reach and k not in self.steps.kept:    # made again: only what can be reached from here
            j = min(self.steps.kept)
            for i, area in self.reach.areas(k - 1, j, room, excess).items():
                if k <= i < j:
                    self.areas[i] = area.within(self.first_areas[i])
        if self.reach and not self.path and not self.reach.inside(self.areas[k], *self.reach.after(physics, room, room, excess, excess)):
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
