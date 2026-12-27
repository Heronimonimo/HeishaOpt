"""The values of a plan's states, step by step, kept small (#141): StepValues for one step, Checkpoints for which steps
are kept, Nearby for a small part of the others, PlanValues for the forward pass to read."""
from __future__ import annotations

import itertools
import math

from ..config import CFG
from .backward import BackwardPass
from .interpolation import between
from .plan_types import Step
from .reach import NEAR_STEPS, Area, Corridor, Reach
from .state_space import REAL, State, StateSpace
from .step_physics import StepPhysics
from .step_values import StepValues
from .timers import TimerState

_P = CFG["plan"]
VALUES_MB = _P["values_mb"]            # MB: the values a plan keeps (Checkpoints) ...
KNOWN_MB = _P["known_mb"]              # MB: ... and of steps where Nearby's will most likely do
NEAR_K = _P["near_k"]                  # K: Nearby: so far around the previous plan's path (room, water, tank),
NEAR_KB = _P["near_kb"]                # kB: with more tank nodes as long as a step stays within this
NEAR_EUR = _P["near_eur"]              # €/kWh: a step with a price this far from the previous plan's ends the path


class Checkpoints:
    """One value object per step 0 … n within VALUES_MB (#141: with a hot-water tank they came to 1.8 GB and more, and
    Home Assistant was killed for lack of memory). When they do not all fit, the last ones make room, but for some
    milestones: the forward pass, which starts at step 0, has the others made again from there (the same arithmetic, so
    the same values). The milestones lie further apart the later they are: while the forward pass is at the first ones,
    most of them are still there, and there is less room for the steps in between. make(k, the value of k + 1) → the
    value of k (with .nbytes), or None: it cannot be made from that one. dropped(k, value): called for each one that
    makes room. near: the steps of which it then keeps what the plan will most likely read (Nearby). Beyond KNOWN_MB
    these make room, and of their milestones all but every fourth."""

    def __init__(self, n: int, last, make, dropped, near=()):
        self.n, self.make, self.dropped, self.near = n, make, dropped, set(near)
        milestones = itertools.accumulate(range(math.isqrt(n) // 2 + 1, n))
        self.milestone_rank = {k: math.gcd(i, 4) for i, k in enumerate(milestones, 1) if k < n}
        # 4: every fourth milestone, 2: the ones halfway between those, 1: the others (they make room first)
        self.kept = {n: last}
        self.bytes = last.nbytes

    def fill(self, k: int, passing: bool = False) -> bool:
        """Make every missing step down to k, from the nearest one kept. False: one could not be made. passing: on the
        way down no more than VALUES_MB allows need stay; else at least those from k to the next milestone do."""
        j = min(i for i in self.kept if i >= k)
        value, stay = self.kept[j], min((i for i in self.milestone_rank if i >= k), default=self.n)
        if not passing:                                # the plan has left what is kept elsewhere of these
            self.near -= set(range(k, j))
        for i in range(j - 1, k - 1, -1):
            value = self.make(i, value)
            if value is None:
                return False
            self._keep(i, value, i if passing else stay)
        return True

    def forget_before(self, k: int) -> None:
        for i in [i for i in self.kept if i < k]:
            self.bytes -= self.kept.pop(i).nbytes

    def _keep(self, k: int, value, stay: int) -> None:
        """Keep this one; the steps up to `stay` do not make room."""
        self.kept[k] = value
        self.bytes += value.nbytes
        while (spare := self._spare(stay)) is not None:
            value = self.kept.pop(spare)
            self.bytes -= value.nbytes
            self.dropped(spare, value)

    def _spare(self, stay: int) -> int | None:
        """The step that makes room, None: none has to."""
        kept, mb = [i for i in self.kept if stay < i < self.n], self.bytes / 1e6
        near = [i for i in kept if i in self.near and self.milestone_rank.get(i, 0) < 4]
        if near and mb > KNOWN_MB:
            return min(near, key=lambda i: (self.milestone_rank.get(i, 0), -i))
        if mb <= VALUES_MB:
            return None
        return max((i for i in kept if i not in self.milestone_rank), default=None)


class Nearby:
    """A small part of the values Checkpoints drops: what a plan near the previous plan's path (Step.t_nom and the
    fields after it) can read. The new plan, 15 minutes later, usually goes there too, so most of them need not be made
    again. They are the same values, and at() gives them only where they hold everything the plan can read. known: the
    steps where the plan will most likely be there: up to the first one with another price than the previous plan
    had."""

    def __init__(self, sp: StateSpace, steps: list[Step], reach: Reach, start: State):
        self.sp, self.steps, self.reach, self.kept = sp, steps, reach, {}
        same = itertools.takewhile(lambda st: st.price_nom is not None and abs(st.price - st.price_nom) < NEAR_EUR,
                                   steps)
        self.known = {k for k, st in enumerate(same, 2) if st.x_nom is not None}        # read in the step after it
        self.timers, now = [], {start.timers}          # per step: the timer states before it on that path
        for st in steps:
            self.timers.append(now)
            if st.x_nom is not None:                   # where the path is not possible from the actual start: any act
                now = sp.timers.after(now, [st.act_nom] if st.act_nom else []) or sp.timers.after(now, sp.timers.acts)

    def keep(self, k: int, values: StepValues) -> None:
        path = [st for st in self.steps[max(0, k - 2 - NEAR_STEPS):k - 1 + NEAR_STEPS] if st.x_nom is not None]
        if not path or k in self.kept:
            return
        (room, excess, tank), before = NEAR_K, self.reach.physics(k - 1)
        rooms, excesses = [st.t_nom for st in path], [st.x_nom for st in path]
        bounds = self.reach.after(before, min(rooms) - room, max(rooms) + room, max(0.0, min(excesses) - excess),
                                  max(excesses) + excess)
        area, nodes, times = self.reach.area(*bounds).within(values.area), range(self.sp.NT), self.sp.timers
        # each timer as on the path, in any combination: a Tank run may start a step earlier or later in the heating
        timers = set().union(*self.timers[max(0, k - 1 - NEAR_STEPS):k + NEAR_STEPS])
        timers = {TimerState(*state) for state in itertools.product(*map(set, zip(*timers)))}
        timers |= {TimerState(times.long_on, state.source, 0) for state in timers}          # the forward pass' way out
        bases = sorted(times.base(*state) for state in times.after(timers, times.acts))
        if self.sp.tank is not None:
            tanks = [st.tank_nom for st in path if st.tank_nom is not None]
            if not tanks:
                return
            nodes = self._nodes(self.sp.tank.after(k - 1, min(tanks) - tank)[0],
                                self.sp.tank.after(k - 1, max(tanks) + tank)[1])
            # with a Tank run at another time the tank is elsewhere for hours: as many nodes as fit
            fit = NEAR_KB * 1000 // (len(bases) * self.sp.ND * area.size * REAL().nbytes)
            more = max(0, fit - len(nodes) + 1) // 2
            nodes = range(max(0, nodes.start - more), min(self.sp.NT, nodes.stop + more))
        self.kept[k] = values.around(area, bases, nodes), nodes, timers

    def at(self, k: int, bounds: tuple, state: State) -> StepValues | None:
        """The values at step k, for a plan that can be within these bounds then, from this state in the step before;
        None: they reach further than what is kept."""
        values, nodes, timers = self.kept.get(k, (None, None, None))
        if values is None or state.timers not in timers or not self.reach.inside(k, values.area, *bounds):
            return None
        if self.sp.tank is not None:
            need = self._nodes(*self.sp.tank.after(k - 1, state.tank))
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
    plan starts from, corridor: the rooms it is worked out in; None: work out every state, as when a plan turns out to
    leave the area reach.py gave."""

    def __init__(self, sp: StateSpace, steps: list[Step], mass: list, end, origin: State | None = None,
                 corridor: Corridor | None = None):
        self.n = len(steps)
        corridor = corridor or Corridor.whole(sp, self.n)
        self.work = BackwardPass(sp, steps, mass, origin, corridor)
        self.reach = Reach(sp, self.work.physics, corridor) if origin else None
        self.end = StepValues.at_end(sp, end)
        self.whole = Area(0, sp.NW, 0, sp.G)
        self.areas: dict = self.reach.areas(0, self.n, origin.room, origin.excess) if origin else {}
        self.first_areas = dict(self.areas)
        self.near = Nearby(sp, steps, self.reach, origin) if origin else None
        self._fill_from_end(1)

    def _make(self, k: int, after: StepValues) -> StepValues | None:
        return self.work.step(k, after, self.areas.get(k, self.whole))

    def _fill_from_end(self, k: int) -> None:
        self.steps = Checkpoints(self.n, self.end, self._make, self._dropped, self.near.known if self.near else ())
        if not self.steps.fill(k, passing=True):
            self._work_out_whole(k)

    def _dropped(self, k: int, values: StepValues) -> None:
        if self.near:
            self.near.keep(k, values)

    def _work_out_whole(self, k: int) -> None:
        self.reach, self.areas, self.near = None, {}, None
        self._fill_from_end(k)

    def at(self, k: int, physics: StepPhysics, state: State) -> StepValues:
        """The values at step k, read by the step before it (its physics) from this state."""
        room, excess = state.room, state.excess
        self.steps.forget_before(k)
        bounds = self.reach.after(physics, room, room, excess, excess) if self.reach else None
        if self.near:
            self.near.forget_before(k)
            values = None if k in self.steps.kept else self.near.at(k, bounds, state)
            if values is not None:
                return values
        if self.reach and k not in self.steps.kept:    # made again: only what can be reached from here
            j = min(self.steps.kept)
            for i, area in self.reach.areas(k - 1, j, room, excess).items():
                if k <= i < j:
                    self.areas[i] = area.within(self.first_areas[i])
        if self.reach and not self.reach.inside(k, self.areas[k], *bounds):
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
