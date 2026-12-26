"""The plan's backward pass: what every state a plan can get to is worth (the least cost from there to the horizon's end),
worked out from the end to now, a whole step at once in numpy. The reference is options.reference_values: the same rules in
plain Python, one state at a time.

What makes it fast (#109: 19 minutes a plan on a Home Assistant Green with a hot-water tank; #141):
* Only what a plan can get to (reach.py): the timer states that can occur and, per step, the rooms and water temperatures.
* The physics depend on the heat, the room and the water alone, not on the tank, the drop or the timers: worked out once.
* An action's value depends on where it leads, not on the state it leaves: each action is valued once, and every timer state
  takes the least of the actions it allows.
* The best heat hardly differs between the states an action can lead to. A quick look at a few of them gives the range of
  heats worth trying (_HeatSearch) instead of all of them.
* The values lie point first (a point: a water node and a room), and are read in batches that fit the processor's cache."""
from __future__ import annotations

import functools
import math
from typing import NamedTuple

import numpy as np

from ..config import CFG
from .array_physics import rise_np, soft_penalty_np, water_step_np, water_table_np, whole_and_rest
from .options import BIG, INF, START_TIE_KWH, heat_levels
from .plan_types import Step
from .reach import Area, Reach, Start, reachable_timers
from .state_space import GRID_STEP, REAL, StateSpace, tank_floor_penalty, timers
from .step_physics import TIE_BREAK, StepPhysics

VALUES_MB = CFG["plan"]["values_mb"]   # MB: the values a plan keeps (Checkpoints)
BATCH = 32768                          # numbers read at a time: 128 kB, within the cache of small processors too


class StepValues:
    """The values of all states at one step, kept small: only an area of the grid, and equal rows once. A row holds one
    (timer base, drop, tank node) over the area's points. Outside the area, and for an impossible state: BIG."""

    def __init__(self, sp: StateSpace, area: Area, place, rows):
        self.sp, self.area, self.place, self.rows = sp, area, place, rows
        self.nbytes = rows.nbytes
        self._lists: dict = {}

    @classmethod
    def pack(cls, sp: StateSpace, area: Area, values, bases) -> StepValues:
        """From values (timer base, drop, tank node, point) of these timer bases; the others are impossible."""
        size = sp.ND * sp.NT
        rows = values.reshape(-1, area.size)
        seen: dict = {}
        found = np.array([seen.setdefault(row.tobytes(), len(seen)) for row in rows], np.intp)
        first = np.unique(found, return_index=True)[1]
        place = np.full((sp.NB, size), len(seen), np.intp)
        place[bases] = found.reshape(-1, size)
        return cls(sp, area, place.ravel(), np.vstack([rows[first], np.full((1, area.size), BIG, REAL)]))

    @classmethod
    def at_end(cls, sp: StateSpace, values) -> StepValues:
        """From the values at the horizon's end (state index, room)."""
        v = np.asarray(values, REAL).reshape(sp.NB, sp.ND, sp.NW, sp.NT, sp.G).transpose(0, 1, 3, 2, 4)
        return cls.pack(sp, Area(0, sp.NW, 0, sp.G), np.minimum(np.ascontiguousarray(v), BIG), np.arange(sp.NB))

    def __getitem__(self, state: int) -> list:
        """The values of a state index over the rooms, as the forward pass reads them (lists: faster per value)."""
        row = self._lists.get(state)
        if row is None:
            sp, area = self.sp, self.area
            rest, it = divmod(state, sp.NT)
            rest, w = divmod(rest, sp.NW)
            row = [BIG] * sp.G
            if area.w0 <= w < area.w1:
                n = area.g1 - area.g0
                a = (w - area.w0) * n
                row[area.g0:area.g1] = self.rows[self.place[rest * sp.NT + it], a:a + n].tolist()
            self._lists[state] = row
        return row

    def full(self):
        """All values (state index, room), an impossible state INF: for the tests."""
        sp, (w0, w1, g0, g1) = self.sp, self.area
        v = np.full((sp.NB, sp.ND, sp.NT, sp.NW, sp.G), INF, REAL)
        v[:, :, :, w0:w1, g0:g1] = self.rows[self.place].reshape(sp.NB, sp.ND, sp.NT, w1 - w0, g1 - g0)
        v[v >= BIG] = INF
        return v.transpose(0, 1, 3, 2, 4).reshape(-1, sp.G)


class Checkpoints:
    """One value object per step 0 … n within VALUES_MB (#141: with a hot-water tank they came to 1.8 GB and more, and Home
    Assistant was killed for lack of memory). When they do not all fit, the last ones make room, but for every L-th: the
    forward pass, which starts at step 0, has them made again from there (the same arithmetic, so the same values).
    make(k, the value of k + 1) → the value of k (with .nbytes), or None: it cannot be made from that one."""

    def __init__(self, n: int, last, make):
        self.n, self.make = n, make
        self.every = math.isqrt(n) + 1
        self.kept = {n: last}
        self.bytes = last.nbytes

    def fill(self, k: int) -> bool:
        """Make every missing step down to k, from the nearest one kept. False: one could not be made."""
        j = min(i for i in self.kept if i >= k)
        value = self.kept[j]
        for i in range(j - 1, k - 1, -1):
            value = self.make(i, value)
            if value is None:
                return False
            self._keep(i, value)
        return True

    def forget_before(self, k: int) -> None:
        for i in [i for i in self.kept if i < k]:
            self.bytes -= self.kept.pop(i).nbytes

    def _keep(self, k: int, value) -> None:
        self.kept[k] = value
        self.bytes += value.nbytes
        while self.bytes > VALUES_MB * 1e6:
            spare = max((i for i in self.kept if (self.n - i) % self.every), default=None)   # never every L-th
            if spare is None or spare <= k + self.every:       # what a stretch between two of them needs stays
                break
            self.bytes -= self.kept.pop(spare).nbytes


class PlanValues:
    """The values of a plan's states, for its forward pass: at(k, …) from step 1 on, in order. origin: the state the plan
    starts from; None: work out every state, as when a plan turns out to leave the area reach.py gave."""

    def __init__(self, sp: StateSpace, steps: list[Step], mass: list, end, origin: Start | None = None):
        self.n = len(steps)
        self.work = _BackwardPass(sp, steps, mass, origin)
        self.reach = Reach(sp, self.work.physics) if origin else None
        self.end = StepValues.at_end(sp, end)
        self.whole = Area(0, sp.NW, 0, sp.G)
        self.times_whole = 0                           # how often an area proved too small
        self.areas: dict = self.reach.areas(0, self.n, origin.room, origin.excess) if origin else {}
        self.first_areas = dict(self.areas)
        self._fill_from_end(1)

    def _make(self, k: int, after: StepValues) -> StepValues | None:
        return self.work.step(k, after, self.areas.get(k, self.whole))

    def _fill_from_end(self, k: int) -> None:
        self.steps = Checkpoints(self.n, self.end, self._make)
        if not self.steps.fill(k):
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
        if self.reach and not self.reach.inside(self.areas[k], *self.reach.after(physics, room, room, excess, excess)):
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


class _Action(NamedTuple):
    """Something the plan can do in a step, and the timer base it leads to."""
    base: int                                          # with no Tank run going on
    source: float                                      # kW from the second heat source
    on: bool = False                                   # the heat pump heats the house ...
    ramp: int = 0                                      # ... in this step of its start-up profile
    run: int | None = None                             # a Tank run: its timer after the step (None: no Tank run)


class _Use(NamedTuple):
    """An action a timer state allows."""
    state: int                                         # the place in _BackwardPass.bases
    starts: float                                      # what it costs, in starts
    lock: bool = False                                 # allowed only where a Tank run may stop
    late: str | None = None                            # outside the hot-water hours: a run's "start" or its "go" on


class _Now(NamedTuple):
    """The step being worked out."""
    k: int
    physics: StepPhysics
    cop: np.ndarray
    room: np.ndarray                                   # per point
    excess: np.ndarray
    points: np.ndarray                                 # the points' places in the whole grid
    after: StepValues
    left: list                                         # [True] once a point can end outside the area of `after`


class _BackwardPass:
    """step(k, the values after it, area) → the values of step k in that area."""

    def __init__(self, sp: StateSpace, steps: list[Step], mass: list, origin: Start | None):
        self.sp, self.steps, self.mass = sp, steps, mass
        self.rooms, self.excesses = np.asarray(sp.grid, REAL), np.asarray(sp.XN, REAL)
        self.drops, self.tanks = np.asarray(sp.DL, REAL), np.asarray(sp.TN, REAL)
        self.points = np.arange(sp.NW * sp.G).reshape(sp.NW, sp.G)
        self.rise = rise_np(sp.p)
        self.water_table = water_table_np(sp.wtab, self.excesses, sp.G) if sp.water else None
        factors = timers(sp)[3]
        self.ramp = [factors(r) for r in range(sp.R + 1)]
        self.physics = functools.lru_cache(maxsize=None)(
            lambda k: StepPhysics(sp.p, sp.s, sp.A, steps[k], mass[k], sp.cop_memo))
        self._list_actions(reachable_timers(sp, origin))

    # ------------------------------------------------------------------------------------------------ the actions
    def _list_actions(self, states: list) -> None:
        """What each of these timer states allows, as options() does; the same action from several states once."""
        sp = self.sp
        go_on, source_on, ramp_step, _ = timers(sp)
        both = sp.s.source_room or sp.s.hybrid_parallel
        uses: dict = {}
        self.bases = np.array([sp.timer_base(*state) for state in states])
        for i, (m, mb, run) in enumerate(states):
            locked = 0 < run < sp.TR - 1
            for source in sp.blev:
                mb2 = source_on(mb, source > 0)
                if mb2 is None:
                    continue
                for on in (False, True):
                    m2, start = go_on(m, on)
                    if m2 is None or (on and source > 0 and not both):
                        continue
                    base = sp.timer_base(m2, mb2, 0)
                    use = _Use(i, 1.0 if start else 0.0, locked)
                    uses.setdefault(_Action(base, source, on, ramp_step(m2) if on else sp.R), []).append(use)
                m2, start = go_on(m, True)
                if sp.tank is not None and m2 is not None and (source <= 0 or both):
                    # a run costs a start when the compressor was off, and each piece of one a valve switch
                    use = _Use(i, (1.0 if start else 0.0) + (1.0 if run == 0 else 0.0), False,
                               "start" if run == 0 else None if locked else "go")
                    action = _Action(sp.timer_base(m2, mb2, 0), source, False, sp.R, min(run + 1, sp.TR - 1))
                    uses.setdefault(action, []).append(use)
        # house actions that differ in where they lead only share their physics: one group; so do Tank runs
        self.house, self.runs = {}, {}
        for action, used in uses.items():
            if action.run is None:
                self.house.setdefault((action.on, action.ramp, action.source), []).append((action, used))
            else:
                self.runs.setdefault(action.source, []).append((action, used))

    # ------------------------------------------------------------------------------------------------ one step
    def step(self, k: int, after: StepValues, area: Area) -> StepValues | None:
        """The values at step k in this area; None: a plan could leave the area of the values after it."""
        sp, physics = self.sp, self.physics(k)
        points = self.points[area.w0:area.w1, area.g0:area.g1].ravel()
        now = _Now(k, physics, np.asarray(physics.cop, REAL), self.rooms[points % sp.G], self.excesses[points // sp.G],
                   points, after, [])
        values = np.full((len(self.bases), sp.ND, sp.NT, len(points)), BIG, REAL)
        with np.errstate(all="ignore"):
            tank = _TankStep(sp, self.tanks, now) if sp.tank is not None else None
            extra = functools.lru_cache(maxsize=None)(lambda use: self._extra(now, tank, use))
            for (on, ramp, source), group in self.house.items():
                found = self._heat_house(now, tank, on, ramp, source, [action for action, _ in group])
                if found is not None:
                    self._take_least(values, group, found, extra)
            if tank is not None and tank.can_run.any():
                for source, group in self.runs.items():
                    self._take_least(values, group, self._run_tank(now, tank, source, [a for a, _ in group]), extra)
            if tank is not None:
                values += np.asarray(tank_floor_penalty(sp, physics.st), REAL)[:, None]
            values[values >= BIG / 1e3] = BIG
        return None if now.left else StepValues.pack(sp, area, values, self.bases)

    def _extra(self, now: _Now, tank: _TankStep | None, use: _Use):
        """What an action costs a state on top of its own value (drop, tank node, point): (starts, lock, late)."""
        starts, lock, late = use
        cost = START_TIE_KWH * now.physics.st.price * starts
        if lock:
            cost = cost + tank.held(self.drops, now)
        if late in (tank.late if tank else ()):
            cost = cost + tank.late[late]
        return cost

    @staticmethod
    def _take_least(values, group: list, found, extra) -> None:
        """Give each state the least of its value so far and the group's actions; found: (drop, action, tank, point)."""
        room = np.empty_like(values[0])
        for a, (_, used) in enumerate(group):
            for use in used:
                cost = extra(use[1:])
                v = found[:, a] if isinstance(cost, float) and cost == 0.0 else np.add(found[:, a], cost, out=room)
                np.minimum(values[use.state], v, out=values[use.state])

    # ------------------------------------------------------------------------------------------------ the actions' values
    def _heat_house(self, now: _Now, tank: _TankStep | None, on: bool, ramp: int, source: float, actions: list):
        """The values of house actions (drop, action, tank, point); None: not possible in this step."""
        physics, st = now.physics, now.physics.st
        if on and physics.qhi <= 0:
            return None
        bases = np.repeat([[a.base] for a in actions], self.sp.NT, axis=1)
        table = _Table(self.sp, now.after, bases, tank and tank.falls, self._next_drops(now, on or source > 0))
        if not on:
            ok, cost, room, excess = self._physics(now, np.zeros((1, len(now.points)), REAL), False, ramp, source)
            cost = cost + st.price * (self.sp.s.off_kw + st.aux_off_kw) * st.dt_h
            return table.spread(table.read_all(self._look_ups(now, table, ok, cost, room, excess)))
        look = self._look_ups(now, table, *self._heats(now, ramp, source))
        return table.spread(_HeatSearch(table, look).best())

    def _run_tank(self, now: _Now, tank: _TankStep, source: float, actions: list):
        """The values of Tank runs: the house as with the heat pump off, the run's electricity, the tank warmer."""
        sp, st = self.sp, now.physics.st
        bases = np.array([np.where(tank.reached, a.base, a.base + a.run) for a in actions])
        table = _Table(sp, now.after, bases, tank.gains, self._next_drops(now, source > 0))
        step = self._physics(now, np.zeros((1, len(now.points)), REAL), False, sp.R, source)
        found = table.spread(table.read_all(self._look_ups(now, table, *step)))
        cost = st.price * (tank.run_kw + st.aux_on_kw) * st.dt_h
        found += np.where(tank.can_run, cost, BIG)[:, None].astype(REAL)
        return found

    def _next_drops(self, now: _Now, heated: bool):
        """Per drop level the drop after the step."""
        if self.sp.ND == 1:
            return np.zeros(1, REAL)
        return (now.physics.d_on if heated else now.physics.d_off)(self.drops)

    def _heats(self, now: _Now, ramp: int, source: float):
        """_physics() for the heats to try (level, point), rising. Where the water would get too warm at full heat, the first
        level above the highest possible heat is that heat itself."""
        physics = now.physics
        levels = np.array(heat_levels(physics.qlo, physics.qhi), REAL)
        results = self._physics(now, np.repeat(levels[:, None], len(now.points), axis=1), True, ramp, source)
        possible = results[0]
        part = np.flatnonzero(possible[0] & ~possible[-1])
        if part.size:
            low, high = np.full(part.size, levels[0]), np.full(part.size, levels[-1])
            for _ in range(8):
                mid = 0.5 * (low + high)
                ok = self._physics(now, mid[None], True, ramp, source, part)[0][0]
                low, high = np.where(ok, mid, low), np.where(ok, high, mid)
            level = np.argmin(possible[:, part], axis=0)
            for all_, one in zip(results, self._physics(now, low[None], True, ramp, source, part)):
                all_[level, part] = one[0]
        return results

    def _physics(self, now: _Now, heats, on: bool, ramp: int, source: float, part=slice(None)):
        """options().stage without the drop, for heats (level, point): (possible, cost and tie-break, next room, next water
        excess). The electricity of a step without the heat pump on the house is left out (the caller adds it)."""
        sp, s, physics, st = self.sp, self.sp.s, now.physics, now.physics.st
        room, excess, dt = now.room[part], now.excess[part], st.dt_h
        heat_share, power_share = self.ramp[ramp] if on else (1.0, 1.0)
        to_room = source if s.source_room else 0.0
        heat_in = heats * heat_share + (source - to_room)
        rise = self.rise(heat_in)
        if not sp.water:
            excess2 = np.where(heat_in > 0, (np.maximum(0.0, heat_in) / sp.emitter_u) ** sp.emitter_ninv, 0.0)
            warmth = heat_in
            outlet = room + excess2 + rise
            cop_water = np.where(outlet >= s.flow_min, outlet, s.flow_min)
        else:
            excess2, warmth = self.water_table(heat_in, now.points[part]) if dt == sp.wt_dt else \
                water_step_np(sp.p, excess, heat_in, dt)
            outlet = room + excess2 + rise
            cop_water = room + 0.5 * (excess + excess2) + rise
        hottest = s.boiler_flow_max if source - to_room > 0 and not on else s.flow_max
        power = heats / _cop(physics, now.cop, heats, cop_water) * power_share + st.aux_on_kw if on else 0.0
        room2 = physics.a * room + physics.b * (warmth + to_room) + physics.c
        cost = st.price * power * dt + physics.src_eur * source * dt + TIE_BREAK * (heat_in + to_room) * dt
        return ~((heat_in > 0) & (outlet > hottest + 1e-9)), cost, room2, (room + excess2) - room2

    def _look_ups(self, now: _Now, table: _Table, ok, cost, room, excess) -> _LookUps:
        """Where in the table each (level, point) ends, and what it costs up to there (per drop level, with the comfort)."""
        sp, physics, st = self.sp, now.physics, now.physics.st
        w0, w1, g0, g1 = now.after.area
        n = g1 - g0
        at = (room - sp.lo) / GRID_STEP
        below = np.where(at <= 0, -at * GRID_STEP * sp.pen_lo, 0.0)
        i, f = whole_and_rest(np.clip(at, 0.0, sp.G - 1.0), sp.G - 2)
        outside = (i < g0) | (i > g1 - 2)
        i = np.clip(i - g0, 0, n - 2)
        if sp.NW == 1:
            corners, weights = (0, 1), (1 - f, f)
        else:
            nodes = self.excesses[w0:w1]
            outside |= (excess < nodes[0]) & (w0 > 0) | (excess > nodes[-1]) & (w1 < sp.NW)
            w = np.clip(np.searchsorted(nodes, excess, side="right") - 1, 0, len(nodes) - 2)
            g = np.clip((excess - nodes[w]) / (nodes[w + 1] - nodes[w]), 0.0, 1.0)
            i = w * n + i
            corners, weights = (0, 1, n, n + 1), ((1 - f) * (1 - g), f * (1 - g), (1 - f) * g, f * g)
        if (outside & ok).any():
            now.left.append(True)
        felt = room[..., None] + table.drops
        cost = np.where(ok, cost + below, BIG)[..., None] + sp.s.below_min_penalty * st.dt_h * (
            soft_penalty_np(st.tmin - felt, physics.w_lo) + soft_penalty_np(felt - st.tmax, physics.w_hi))
        weights = np.stack(weights, axis=-1).reshape(-1, len(corners))
        return _LookUps(i.ravel(), corners, weights.astype(REAL), cost.reshape(-1, sp.ND).astype(REAL), room.shape[1])


def _cop(physics: StepPhysics, table, heat, water):
    """StepPhysics.cop_at over arrays."""
    nq, nf = table.shape
    y = np.clip((heat - physics.qs[0]) / (physics.qs[-1] - physics.qs[0]) * (nq - 1), 0.0, nq - 1.0)
    z = np.clip(water - physics.f0, 0.0, nf - 1.0)
    i, fy = whole_and_rest(y, nq - 2)
    j, fz = whole_and_rest(z, nf - 2)
    values, at = table.ravel(), i * nf + j
    low = values[at] * (1 - fz) + values[at + 1] * fz
    high = values[at + nf] * (1 - fz) + values[at + nf + 1] * fz
    return low * (1 - fy) + high * fy


class _TankStep:
    """The hot-water tank in one step, per tank node (options(): the tank)."""

    def __init__(self, sp: StateSpace, tanks, now: _Now):
        tank, k = sp.tank, now.k
        self.sp, self.tanks = sp, tanks
        over = np.maximum(0.0, tanks - tank.target)
        fallen = tanks - (tank.fall[k] + tank.fall2[k] * over)
        gain = tank.gain[k]
        self.can_run = (tanks < tank.top - tank.below_k) if gain > 0 else np.zeros(sp.NT, bool)
        self.falls = self._nodes(fallen)
        if self.can_run.any():
            self.reached = fallen + gain >= tank.top           # the run ends in this step
            share = np.where(self.reached, (tank.top - fallen) / gain, 1.0)
            self.gains = self._nodes(np.where(self.reached, tank.top, fallen + gain))
            self.run_kw = (tank.pel0[k] + tank.pel1[k] * (tanks - tank.target) + tank.pel2[k] * over) * share
        # outside the hot-water hours a run starts or goes on only for a tank about to fall below its floor
        self.late: dict = {}
        if tank.start_ok is not None:
            low = fallen < tank.floor + tank.rescue_k
            if not tank.start_ok[k]:
                self.late["start"] = np.where(low, tank.rescue_eur, BIG)[:, None].astype(REAL)
            if not tank.go_ok[k]:
                self.late["go"] = np.where(low, 0.0, BIG)[:, None].astype(REAL)

    def _nodes(self, y):
        """Per tank node its interpolation at the temperatures y: (node, fraction, penalty below the axis)."""
        nodes = self.tanks
        j = np.clip(np.searchsorted(nodes, y, side="right") - 1, 0, self.sp.NT - 2)
        f = np.clip((y - nodes[j]) / (nodes[j + 1] - nodes[j]), 0.0, 1.0)
        return j, f[:, None], (np.maximum(nodes[0] - y, 0.0) * self.sp.pen_lo)[:, None]

    def held(self, drops, now: _Now):
        """0 where a run within its Minimum run time may stop, else BIG (drop, tank node, point): where it cannot go on,
        the tank is at its target, or the room is below its hard minimum."""
        tank, hmin = self.sp.tank, now.physics.st.hmin
        may_stop = (~self.can_run | (self.tanks >= tank.target - tank.below_k))[None, :, None]
        if hmin is not None:
            may_stop = may_stop | (now.room + drops[:, None] < hmin)[:, None, :]
        return np.where(may_stop, 0.0, BIG).astype(REAL)


class _LookUps(NamedTuple):
    """Where each (level · points + point) ends in a _Table, and its cost up to there."""
    at: np.ndarray                                     # the lowest corner's row
    corners: tuple                                     # the corners' rows from there ...
    weights: np.ndarray                                # ... and their weights (…, corner)
    cost: np.ndarray                                   # (…, drop)
    points: int


class _Table:
    """The values after the step where a group of actions leads: a row per point after the step, a column per (drop, action,
    tank node) before it, with the drop's and the tank's own change in the step already in it. Equal columns are kept, and
    read, once: many timer states are worth the same."""

    def __init__(self, sp: StateSpace, after: StepValues, bases, tank, drops):
        """bases: per (action, tank node) the timer base; tank: _TankStep._nodes(); drops: per drop level the next one."""
        self.drops = drops
        node, share, below = tank if tank is not None else (np.zeros(1, np.intp), None, None)
        first = (bases[None] * sp.ND + np.arange(sp.ND)[:, None, None]) * sp.NT + node       # (drop, action, tank node)
        if share is None:
            (at,), which = _distinct(after.place[first])
            rows = after.rows[at]
        else:
            nodes = np.broadcast_to(np.arange(sp.NT), first.shape)
            (at, low, high), which = _distinct(nodes, after.place[first], after.place[first + 1])
            rows = after.rows[low] * (1 - share[at]) + after.rows[high] * share[at] + below[at]
        self.drop_ends = [0, len(rows)]
        if sp.ND > 1:
            y = np.clip(-drops / sp.A * (sp.ND - 1), 0.0, sp.ND - 1.0)
            j = np.minimum(y.astype(np.intp), sp.ND - 2)
            f = (y - j)[:, None]
            levels = np.broadcast_to(np.arange(sp.ND)[:, None, None], which.shape)
            (at, low, high), which = _distinct(levels, which[j], which[j + 1])
            rows = rows[low] * (1 - f[at]) + rows[high] * f[at]
            self.drop_ends = np.searchsorted(at, np.arange(sp.ND + 1)).tolist()
        self.which = which                             # (drop, action, tank node): its column
        self.values = rows.T.astype(REAL, order="C")
        self.columns = self.values.shape[1]
        self.batch = max(1, BATCH // self.columns)
        self.buffers = np.empty((2, self.batch, self.columns), REAL)

    def read(self, look: _LookUps, places):
        """The values (at most a batch) at these places of look; valid until the next read."""
        out, term = self.buffers[:, :len(places)]
        at, weights, cost = look.at[places], look.weights[places], look.cost[places]
        for c, corner in enumerate(look.corners):
            to = term if c else out
            self.values.take(at + corner, axis=0, out=to, mode="clip")
            to *= weights[:, c:c + 1]
            if c:
                out += term
        for drop, (a, b) in enumerate(zip(self.drop_ends, self.drop_ends[1:])):
            out[:, a:b] += cost[:, drop:drop + 1]
        return out

    def read_all(self, look: _LookUps):
        """The values of every point at the first level (point, column)."""
        found = np.empty((look.points, self.columns), REAL)
        for a in range(0, look.points, self.batch):
            places = np.arange(a, min(look.points, a + self.batch))
            found[a:a + len(places)] = self.read(look, places)
        return found

    def spread(self, found):
        """From (point, column) to (drop, action, tank node, point)."""
        return found.T[self.which]


def _distinct(*keys):
    """(the distinct combinations of these whole numbers, sorted; per element its combination)."""
    size = [int(key.max()) + 1 for key in keys]
    code = np.ravel_multi_index(keys, size)
    found, which = np.unique(code, return_inverse=True)
    return np.unravel_index(found, size), which.reshape(code.shape)


class _HeatSearch:
    """Per point and column the least value over the heats, without reading them all. Over the heats a value falls and rises,
    mostly with one valley, at about the same heat for all columns. A sample of the columns, read at every STRIDE-th heat,
    gives each point's best heat and its other valleys. All columns are read at the best, then at the others and both ends,
    and on from each heat that made a column better."""
    STRIDE = 3
    FEW = 12                                           # columns in the sample; a table with no more is read at every heat

    def __init__(self, table: _Table, look: _LookUps):
        self.table, self.look = table, look
        self.levels = len(look.at) // look.points

    def best(self):
        """(point, column)."""
        n = self.look.points
        self.found = np.full((n, self.table.columns), BIG, REAL)
        self.done = np.zeros((self.levels, n), bool)
        if self.levels <= self.STRIDE + 1 or self.table.columns <= self.FEW:
            self._read(np.ones((self.levels, n), bool))
        else:
            for places in self._valleys():
                self._read(places)
        return self.found

    def _read(self, todo) -> None:
        """Read these (level, point), and on from each that made a column better."""
        todo &= ~self.done
        while todo.any():
            for level in range(self.levels):
                points = np.flatnonzero(todo[level])
                if points.size:
                    self.done[level, points] = True
                    todo[level] = False
                    better = points[self._try(level, points)]
                    for beside in (level - 1, level + 1):
                        if 0 <= beside < self.levels and better.size:
                            todo[beside, better] = ~self.done[beside, better]

    def _try(self, level: int, points):
        """Read these points at a level and keep the lesser values; whether any column of a point got better."""
        better = np.empty(len(points), bool)
        for a in range(0, len(points), self.table.batch):
            some = points[a:a + self.table.batch]
            new = self.table.read(self.look, level * self.look.points + some)
            old = self.found[some]
            better[a:a + len(some)] = (new < old).any(axis=1)
            self.found[some] = np.minimum(old, new, out=old)
        return better

    def _valleys(self):
        """(level, point), twice: the sample's best heat, and all its valleys and both ends."""
        table, look, n = self.table, self.look, self.look.points
        columns = np.linspace(0, table.columns - 1, self.FEW).astype(np.intp)       # over all drops, timers and tank nodes
        drop = np.searchsorted(table.drop_ends, columns, side="right") - 1
        few = table.values[:, columns]
        levels = np.arange(0, self.levels, self.STRIDE)
        places = (levels[:, None] * n + np.arange(n)).ravel()
        at, weights = look.at[places], look.weights[places]
        v = look.cost[places][:, drop]
        for c, corner in enumerate(look.corners):
            v += few[at + corner] * weights[:, c:c + 1]
        v = v.reshape(len(levels), n, -1)
        low = np.ones(v.shape, bool)
        low[1:] &= v[1:] < v[:-1]
        low[:-1] &= v[:-1] <= v[1:]
        best, valleys = np.zeros((self.levels, n), bool), np.zeros((self.levels, n), bool)
        best[levels[np.median(v.argmin(axis=0), axis=1).astype(np.intp)], np.arange(n)] = True
        valleys[levels] = low.any(axis=2)
        valleys[1:-1] |= valleys[:-2] | valleys[2:]                # the lowest place may lie between two that were read
        valleys[[0, -1]] = True
        return best, valleys
