"""The plan's backward pass: what every state a plan can get to is worth (the least cost from there to the horizon's
end), worked out from the end to now, a whole step at once in numpy. The rules are those of options.py, which the
forward pass reads one state at a time; tests/plan_reference.py works the values out with those.

What makes it fast (#109: 19 minutes a plan on a Home Assistant Green with a hot-water tank; #141):
* Only what a plan can get to (reach.py): the timer states that can occur and, per step, the rooms and water
  temperatures.
* The physics depend on the heat, the room and the water alone, not on the tank, the drop or the timers: worked out
  once.
* An action's value depends on where it leads, not on the state it leaves: each action is valued once, and every timer
  state takes the least of the actions it allows.
* The best heat hardly differs between the states an action can lead to. A quick look at a few of them gives the range
  of heats worth trying (HeatSearch) instead of all of them.
* The values lie point first (a point: a water node and a room), and are read in batches that fit the processor's
  cache."""
from __future__ import annotations

import functools
from typing import NamedTuple

import numpy as np

from .array_physics import rise_np, soft_penalty_np, water_step_np, water_table_np, whole_and_rest
from .heat_search import HeatSearch, LookUps, Table, TankPlaces
from .options import BIG, HALVINGS, START_TIE_KWH, heat_levels
from .plan_types import Step
from .reach import Area, reachable_timers
from .state_space import GRID_STEP, REAL, State, StateSpace, tank_floor_penalty
from .step_physics import TIE_BREAK, StepPhysics
from .step_values import StepValues


EDGE_ROOM, EDGE_WATER, EDGE_TANK = 1.0, .02, .05


class _Action(NamedTuple):
    """Something the plan can do in a step, and the timer base it leads to."""
    base: int                                          # with no Tank run going on
    source: float                                      # kW from the second heat source
    on: bool = False                                   # the heat pump heats the house ...
    ramp: int = 0                                      # ... in this step of its start-up profile
    run: int | None = None                             # a Tank run: its timer after the step (None: no Tank run)


class _Use(NamedTuple):
    """An action a timer state allows."""
    base: int                                          # the timer state's place in BackwardPass.bases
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


class BackwardPass:
    """step(k, the values after it, area) → the values of step k in that area."""

    def __init__(self, sp: StateSpace, steps: list[Step], mass: list, origin: State | None):
        self.sp, self.steps, self.mass = sp, steps, mass
        self.corridor = None                           # per step its tank nodes (bool)
        self.rooms, self.excesses = np.asarray(sp.grid, REAL), np.asarray(sp.XN, REAL)
        self.drops, self.tanks = np.asarray(sp.DL, REAL), np.asarray(sp.TN, REAL)
        self.points = np.arange(sp.NW * sp.G).reshape(sp.NW, sp.G)
        self.rise = rise_np(sp.p)
        self.water_table = water_table_np(sp.wtab, self.excesses, sp.G) if sp.water else None
        self.physics = functools.lru_cache(maxsize=None)(
            lambda k: StepPhysics(sp.p, sp.s, sp.A, steps[k], mass[k], sp.cop_memo))
        self._list_actions(reachable_timers(sp, origin))

    # ------------------------------------------------------------------------------------------------ the actions
    def _list_actions(self, states: list) -> None:
        """What each of these timer states allows, as options.Here does; the same action from several states once."""
        sp, times = self.sp, self.sp.timers
        both = sp.s.source_room or sp.s.hybrid_parallel
        uses: dict = {}
        self.bases = np.array([sp.timers.base(*state) for state in states])
        for i, (heat_pump, second, run) in enumerate(states):
            locked, start = times.run_locked(run), 0.0 if times.compressor_on(heat_pump, run) else 1.0
            for source in sp.blev:
                second_after = times.source_after(second, source > 0)
                if second_after is None:
                    continue
                for on in (False, True):
                    after = times.heat_pump_after(heat_pump, on)
                    if after is None or (on and source > 0 and not both):
                        continue
                    base = times.base(after, second_after)
                    use = _Use(i, start if on else 0.0, locked)
                    ramp = times.ramp_step(after) if on else times.steady
                    uses.setdefault(_Action(base, source, on, ramp), []).append(use)
                if sp.tank is None or (source > 0 and not both):
                    continue
                # a run costs a start when the compressor was off, and each piece of one a valve switch
                use = _Use(i, start + (1.0 if run == 0 else 0.0), False,
                           "start" if run == 0 else None if locked else "go")
                for after in times.heat_pump_in_run(heat_pump):
                    action = _Action(times.base(after, second_after), source, False, times.steady, times.run_after(run))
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
            tank = _TankNodes(sp, self.tanks, now, self.corridor and self.corridor[k + 1]) if sp.tank is not None else None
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
            if self.corridor:
                values[:, :, ~self.corridor[k]] = BIG
            values[values >= BIG / 1e3] = BIG
        return None if now.left else StepValues.pack(sp, area, values, self.bases)

    def _extra(self, now: _Now, tank: _TankNodes | None, use: _Use):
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
                np.minimum(values[use.base], v, out=values[use.base])

    # ---------------------------------------------------------------------------------- the actions' values
    def _heat_house(self, now: _Now, tank: _TankNodes | None, on: bool, ramp: int, source: float, actions: list):
        """The values of house actions (drop, action, tank, point); None: not possible in this step."""
        physics, st = now.physics, now.physics.st
        if on and physics.qhi <= 0:
            return None
        bases = np.repeat([[a.base] for a in actions], self.sp.NT, axis=1)
        table = Table(self.sp, now.after, bases, tank and tank.falls, self._next_drops(now, on or source > 0),
                      self.corridor and self.corridor[now.k])
        if not on:
            ok, cost, room, excess = self._physics(now, np.zeros((1, len(now.points)), REAL), False, ramp, source)
            cost = cost + st.price * (self.sp.s.off_kw + st.aux_off_kw) * st.dt_h
            return table.spread(table.read_all(self._look_ups(now, table, ok, cost, room, excess)))
        look = self._look_ups(now, table, *self._heats(now, ramp, source))
        return table.spread(HeatSearch(table, look).best())

    def _run_tank(self, now: _Now, tank: _TankNodes, source: float, actions: list):
        """The values of Tank runs: the house as with the heat pump off, the run's electricity, the tank warmer."""
        sp, st = self.sp, now.physics.st
        bases = np.array([a.base + np.where(tank.reached, sp.timers.run_done, a.run) for a in actions])
        table = Table(sp, now.after, bases, tank.gains, self._next_drops(now, source > 0),
                      self.corridor and self.corridor[now.k])
        step = self._physics(now, np.zeros((1, len(now.points)), REAL), False, sp.timers.steady, source)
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
        """_physics() for the heats to try (level, point), rising. Where the water would get too warm at full heat, the
        first level above the highest possible heat is that heat itself."""
        physics = now.physics
        levels = np.array(heat_levels(physics.qlo, physics.qhi), REAL)
        results = self._physics(now, np.repeat(levels[:, None], len(now.points), axis=1), True, ramp, source)
        possible = results[0]
        part = np.flatnonzero(possible[0] & ~possible[-1])
        if part.size:
            low, high = np.full(part.size, levels[0]), np.full(part.size, levels[-1])
            for _ in range(HALVINGS):
                mid = 0.5 * (low + high)
                ok = self._physics(now, mid[None], True, ramp, source, part)[0][0]
                low, high = np.where(ok, mid, low), np.where(ok, high, mid)
            level = np.argmin(possible[:, part], axis=0)
            for all_, one in zip(results, self._physics(now, low[None], True, ramp, source, part)):
                all_[level, part] = one[0]
        return results

    def _physics(self, now: _Now, heats, on: bool, ramp: int, source: float, part=slice(None)):
        """options.Here.stage without the drop, for heats (level, point): (possible, cost and tie-break, next room, next
        water excess). The electricity of a step without the heat pump on the house is left out (the caller adds it)."""
        sp, s, physics, st = self.sp, self.sp.s, now.physics, now.physics.st
        room, excess, dt = now.room[part], now.excess[part], st.dt_h
        heat_share, power_share = sp.timers.shares(ramp) if on else (1.0, 1.0)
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

    def _look_ups(self, now: _Now, table: Table, ok, cost, room, excess) -> LookUps:
        """Where in the table each (level, point) ends, and what it costs up to there (per drop level, with the
        comfort)."""
        sp, physics, st = self.sp, now.physics, now.physics.st
        w0, w1, g0, g1 = now.after.area
        n = g1 - g0
        at = (room - sp.lo) / GRID_STEP
        below = np.where(at <= 0, -at * GRID_STEP * sp.pen_lo, 0.0)
        i, f = whole_and_rest(np.clip(at, 0.0, sp.G - 1.0), sp.G - 2)
        outside = (i < g0) | (i > g1 - 2)
        i = i0 = np.clip(i - g0, 0, n - 2)
        if sp.NW == 1:
            corners, weights = (0, 1), (1 - f, f)
        else:
            nodes = self.excesses[w0:w1]
            outside |= (excess < nodes[0]) & (w0 > 0) | (excess > nodes[-1]) & (w1 < sp.NW)
            w = np.clip(np.searchsorted(nodes, excess, side="right") - 1, 0, len(nodes) - 2)
            g = np.clip((excess - nodes[w]) / (nodes[w + 1] - nodes[w]), 0.0, 1.0)
            i = w * n + i
            corners, weights = (0, 1, n, n + 1), ((1 - f) * (1 - g), f * (1 - g), (1 - f) * g, f * g)
        if self.corridor:                              # the corridor's edge: its value, dearer with the distance
            lo, hi = self.rooms[g0], self.rooms[g1 - 1]
            below = below + EDGE_ROOM * (np.maximum(0, lo - room) + np.maximum(0, room - hi))
            f = np.clip(at - g0 - i if sp.NW == 1 else at - g0 - i0, 0.0, 1.0)
            if sp.NW > 1:
                below = below + EDGE_WATER * (np.maximum(0, nodes[0] - excess) + np.maximum(0, excess - nodes[-1]))
                weights = ((1 - f) * (1 - g), f * (1 - g), (1 - f) * g, f * g)
            else:
                weights = (1 - f, f)
        elif (outside & ok).any():
            now.left.append(True)
        felt = room[..., None] + table.drops
        cost = np.where(ok, cost + below, BIG)[..., None] + sp.s.below_min_penalty * st.dt_h * (
            soft_penalty_np(st.tmin - felt, physics.w_lo) + soft_penalty_np(felt - st.tmax, physics.w_hi))
        weights = np.stack(weights, axis=-1).reshape(-1, len(corners))
        return LookUps(i.ravel(), corners, weights.astype(REAL), cost.reshape(-1, sp.ND).astype(REAL), room.shape[1])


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


class _TankNodes:
    """The hot-water tank in one step, per tank node (options._TankHere for one)."""

    def __init__(self, sp: StateSpace, tanks, now: _Now, alive=None):
        self.alive = alive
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

    def _nodes(self, y) -> TankPlaces:
        nodes, edge = self.tanks, 0.0
        if self.alive is not None:
            inside = np.clip(y, nodes[self.alive][0], nodes[self.alive][-1])
            y, edge = inside, EDGE_TANK * np.abs(y - inside)[:, None]
        j = np.clip(np.searchsorted(nodes, y, side="right") - 1, 0, self.sp.NT - 2)
        f = np.clip((y - nodes[j]) / (nodes[j + 1] - nodes[j]), 0.0, 1.0)
        return TankPlaces(j, f[:, None], (np.maximum(nodes[0] - y, 0.0) * self.sp.pen_lo)[:, None] + edge)

    def held(self, drops, now: _Now):
        """0 where a run within its Minimum run time may stop, else BIG (drop, tank node, point): where it cannot go on,
        the tank is at its target, or the room is below its hard minimum."""
        tank, hmin = self.sp.tank, now.physics.st.hmin
        may_stop = (~self.can_run | (self.tanks >= tank.target - tank.below_k))[None, :, None]
        if hmin is not None:
            may_stop = may_stop | (now.room + drops[:, None] < hmin)[:, None, :]
        return np.where(may_stop, 0.0, BIG).astype(REAL)
