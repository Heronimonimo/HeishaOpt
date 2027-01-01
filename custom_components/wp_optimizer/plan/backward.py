"""The plan's backward pass: what every state a plan can get to is worth (the least cost from there to the horizon's
end), worked out from the end to now, a whole step at once in numpy. The rules are those of options.py, which the
forward pass reads one state at a time; tests/plan_reference.py works the values out with those.

What makes it fast (#109: 19 minutes a plan on a Home Assistant Green with a hot-water tank; #141):
* Only what matters for a plan (reach.py): the timer states that can occur and, per step, the rooms near its path and
  the water temperatures it can get to.
* The physics depend on the heat, the room and the water alone, not on the tank, the drop or the timers: worked out
  once.
* An action's value depends on where it leads, not on the state it leaves: each action is valued once, and every timer
  state takes the least of the actions it allows.
* In most rooms the best heat is minimum load, or full heat, for every state an action can lead to. A few heats and
  states show where; only in the others the heats between are tried (HeatSearch).
* The values lie point first (a point: a water node and a room), and are read in batches that fit the processor's
  cache."""
from __future__ import annotations

import functools
import math
from typing import NamedTuple

import numpy as np

from .array_physics import rise_np, soft_penalty_np, water_step_np, water_table_np, whole_and_rest
from .heat_search import HeatSearch, LookUps, Table, TankPlaces, per_action
from .options import BIG, HALVINGS, START_TIE_KWH, heat_levels, too_cold_for_run
from .plan_types import Step
from .reach import Area, Corridor, reachable_timers
from .state_space import GRID_STEP, REAL, State, StateSpace, tank_floor_penalty
from .step_physics import TIE_BREAK, StepPhysics
from .step_values import StepValues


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

    def __init__(self, sp: StateSpace, steps: list[Step], mass: list, origin: State | None, corridor: Corridor):
        self.sp, self.steps, self.mass, self.corridor = sp, steps, mass, corridor
        self.rooms, self.excesses = np.asarray(sp.grid, REAL), np.asarray(sp.XN, REAL)
        self.drops, self.tanks = np.asarray(sp.DL, REAL), np.asarray(sp.TN, REAL)
        self.points = np.arange(sp.NW * sp.G).reshape(sp.NW, sp.G)
        self.rise = rise_np(sp.p)
        self.water_table = water_table_np(sp.wtab, self.excesses, sp.G) if sp.water else None
        self.physics = functools.lru_cache(maxsize=None)(
            lambda k: StepPhysics(sp.p, sp.s, sp.A, steps[k], mass[k], sp.cop_memo))
        self._list_actions(reachable_timers(sp, origin))
        # one step's values, the same memory for every step: fresh memory costs up to a tenth of a step's time
        self.space = np.empty(len(self.bases) * sp.NC * sp.G, REAL)

    # ------------------------------------------------------------------------------------------------ the actions
    def _list_actions(self, states: list) -> None:
        """What each of these timer states allows, as options.Here does; the same action from several states once."""
        sp, times = self.sp, self.sp.timers
        both = sp.s.source_room or sp.s.hybrid_parallel
        uses: dict = {}
        self.bases = np.array([sp.timers.base(*state) for state in states])
        place = {state: i for i, state in enumerate(states)}
        # a heat pump held on: its step of the start-up profile, and the state it goes on from when it stops by itself
        self.ways_out = [(i, times.held_ramp(state), place[times.way_out(state)])
                         for state, i in place.items() if times.held_on(state)]
        for i, (heat_pump, second, run) in enumerate(states):
            locked, start = times.run_locked(run), 0.0 if times.compressor_on(heat_pump, run) else 1.0
            for source in sp.blev:
                second_after = times.source_after(second, source > 0)
                if second_after is None:
                    continue
                for on in (False, True):
                    after = times.heat_pump_after(heat_pump, on)
                    if after is None or (source > 0 and not (both if on else not sp.s.source_heater)):
                        continue
                    base = times.base(after, second_after)
                    use = _Use(i, start if on else 0.0, locked)
                    ramp = times.ramp_step(after) if on else times.steady
                    uses.setdefault(_Action(base, source, on, ramp), []).append(use)
                if sp.tank is None or (source > 0 and (not both or sp.s.source_heater)):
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
        shape = len(self.bases), sp.ND, sp.NT, len(points)
        values = self.space[:math.prod(shape)].reshape(shape)
        values.fill(BIG)
        with np.errstate(all="ignore"):
            tank = _TankNodes(sp, self.tanks, now) if sp.tank is not None else None
            extra = functools.lru_cache(maxsize=None)(lambda use: self._extra(now, tank, use))
            for (on, ramp, source), group in self.house.items():
                if source > 0 and not physics.st.source_ok:
                    continue
                found = self._heat_house(now, tank, on, ramp, source, [action for action, _ in group])
                if found is not None:
                    self._take_least(values, group, found, extra)
            if tank is not None and tank.can_run.any():
                for source, group in self.runs.items():
                    self._take_least(values, group, self._run_tank(now, tank, source, [a for a, _ in group]), extra)
            if tank is not None:
                values += np.asarray(tank_floor_penalty(sp, physics.st), REAL)[:, None]
            values[values >= BIG / 1e3] = BIG
            for state, ramp, out in self.ways_out if physics.qhi > 0 else ():
                stops = self._too_warm(now, ramp) & (values[state] == BIG)
                np.copyto(values[state], values[out], where=stops)
        # beyond the corridor the values go on in a straight line: none from a possible room to an impossible one, and
        # none that makes the colder rooms cheaper
        rooms = values.reshape(-1, area.w1 - area.w0, area.g1 - area.g0)
        if area.g0 > 0:
            np.maximum(rooms[..., 0], rooms[..., 1], out=rooms[..., 0])
        if area.g1 < sp.G:
            rooms[..., -1][rooms[..., -2] == BIG] = BIG
        return None if now.left else StepValues.pack(sp, area, values, self.bases)

    def _too_warm(self, now: _Now, ramp: int):
        """Where the water passes its maximum even at minimum load: the heat pump stops by itself there. (Not where a
        power limit leaves no heat: a run must not be planned to end in it before its minimum on time.)"""
        return ~self._water(now, np.full(len(now.points), now.physics.qlo, REAL), True, ramp, 0.0)[0]

    def _extra(self, now: _Now, tank: _TankNodes | None, use: _Use):
        """What an action costs a state on top of its own value (drop, tank node, point): (starts, lock, late)."""
        starts, lock, late = use
        cost = START_TIE_KWH * now.physics.st.price * starts
        if lock:
            cost = cost + tank.held()
        if late in (tank.late if tank else ()):
            cost = cost + tank.late[late]
        if late and tank.cold is not None:
            cost = cost + tank.cold
        return cost

    @staticmethod
    def _take_least(values, group: list, found, extra) -> None:
        """Give each state the least of its value so far and the group's; found: per action (drop, tank, point)."""
        room = np.empty_like(values[0])
        for value, (_, used) in zip(found, group):     # found first: then it ends as well, and frees its arrays
            for use in used:
                cost = extra(use[1:])
                v = value if isinstance(cost, float) and cost == 0.0 else np.add(value, cost, out=room)
                np.minimum(values[use.base], v, out=values[use.base])

    # ---------------------------------------------------------------------------------- the actions' values
    def _heat_house(self, now: _Now, tank: _TankNodes | None, on: bool, ramp: int, source: float, actions: list):
        """The values of house actions (drop, action, tank, point); None: not possible in this step."""
        physics, st = now.physics, now.physics.st
        if on and physics.qhi <= 0:
            return None
        bases = np.repeat([[a.base] for a in actions], self.sp.NT, axis=1)
        table = Table(self.sp, now.after, bases, tank and tank.falls, self._next_drops(now, on or source > 0))
        if not on:
            ok, cost, room, excess = self._physics(now, np.zeros(len(now.points), REAL), False, ramp, source)
            cost = cost + st.price * (self.sp.s.off_kw + st.aux_off_kw) * st.dt_h
            return per_action(table, table.read(self._look_ups(now, table, ok, cost, room, excess)))
        heats, top = self._heats(now, ramp, source)

        def look(heat, point):
            return self._look_ups(now, table, *self._physics(now, heats[heat, point], True, ramp, source, point))
        return per_action(table, HeatSearch(table, look, top, len(heats)).best())

    def _run_tank(self, now: _Now, tank: _TankNodes, source: float, actions: list):
        """The values of Tank runs: the house as with the heat pump off, the run's electricity, the tank warmer."""
        sp, st = self.sp, now.physics.st
        bases = np.array([a.base + np.where(tank.reached, sp.timers.run_done, a.run) for a in actions])
        table = Table(sp, now.after, bases, tank.gains, self._next_drops(now, source > 0))
        step = self._physics(now, np.zeros(len(now.points), REAL), False, sp.timers.steady, source)
        cost = np.where(tank.can_run, st.price * (tank.run_kw + st.aux_on_kw) * st.dt_h, BIG)[:, None].astype(REAL)
        return per_action(table, table.read(self._look_ups(now, table, *step)), cost)

    def _next_drops(self, now: _Now, heated: bool):
        """Per drop level the drop after the step."""
        if self.sp.ND == 1:
            return np.zeros(1, REAL)
        return (now.physics.d_on if heated else now.physics.d_off)(self.drops)

    def _heats(self, now: _Now, ramp: int, source: float):
        """The heats to try (heat, point), rising, and per point the number of its highest one. Where the water would
        get too warm at full heat, the first one above the highest possible heat is that heat itself."""
        physics, n = now.physics, len(now.points)
        levels = np.array(heat_levels(physics.qlo, physics.most(source)), REAL)
        heats, top = np.repeat(levels[:, None], n, axis=1), np.full(n, len(levels) - 1)

        def possible(heats, part=slice(None)):
            return self._water(now, heats, True, ramp, source, part)[0]
        part = np.flatnonzero(~possible(heats[-1]))
        count = possible(heats[:, part], part).sum(axis=0) if part.size else part
        part, count = part[count > 0], count[count > 0]                # the others are not possible at all
        if part.size:
            # as options.highest_possible finds it by halving: the pieces of the range from the last possible level on
            low, piece = levels[0], (levels[-1] - levels[0]) / 2 ** HALVINGS
            known, more = np.floor((levels[count - 1] - low) / piece), math.ceil((levels[1] - low) / piece) + 1
            tries = (low + piece * (known + np.arange(more + 1)[:, None])).astype(REAL)
            highest = tries[possible(tries, part).sum(axis=0) - 1, np.arange(len(part))]
            heats[count, part] = highest
            top[part] = count - (highest <= levels[count - 1])
        return heats, top

    def _physics(self, now: _Now, heats, on: bool, ramp: int, source: float, part=slice(None)):
        """options.Here.stage without the drop, for heats (point) or (heat, point): (possible, cost and tie-break, next
        room, next water excess). The electricity of a step without the heat pump on the house is left out (the caller
        adds it)."""
        sp, s, physics, st = self.sp, self.sp.s, now.physics, now.physics.st
        ok, room, heat_in, excess2, warmth, cop_water = self._water(now, heats, on, ramp, source, part)
        to_room = source if s.source_room else 0.0
        power_share = sp.timers.shares(ramp)[1] if on else 1.0
        power = heats / _cop(physics, now.cop, heats, cop_water) * power_share + st.aux_on_kw if on else 0.0
        room2 = physics.a * room + physics.b * (warmth + to_room) + physics.c
        cost = (st.price * power * st.dt_h + physics.src_eur * source * st.dt_h
                + TIE_BREAK * (heat_in + to_room) * st.dt_h)
        return ok, cost, room2, (room + excess2) - room2

    def _water(self, now: _Now, heats, on: bool, ramp: int, source: float, part=slice(None)):
        """What the heating water does with these heats: (whether it stays cool enough, the room, the heat into it, its
        next excess, the heat it gives the room, its temperature for the COP)."""
        sp, s = self.sp, self.sp.s
        room, excess, dt = now.room[part], now.excess[part], now.physics.st.dt_h
        to_room = source if s.source_room else 0.0
        heat_in = heats * (sp.timers.shares(ramp)[0] if on else 1.0) + (source - to_room)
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
        if source > 0 and sp.heater_rise:
            cop_water = cop_water - sp.heater_rise         # the heat pump's own outlet, before the heater
        hottest = s.boiler_flow_max if source - to_room > 0 and not on else s.flow_max
        return ~((heat_in > 0) & (outlet > hottest + 1e-9)), room, heat_in, excess2, warmth, cop_water

    def _look_ups(self, now: _Now, table: Table, ok, cost, room, excess) -> LookUps:
        """Where in the table each place ends, and what it costs up to there (per drop level, with the comfort)."""
        sp, physics, st = self.sp, now.physics, now.physics.st
        w0, w1, g0, g1 = now.after.area
        n = g1 - g0
        at = (room - sp.lo) / GRID_STEP
        below = np.where(at <= 0, -at * GRID_STEP * sp.pen_lo, 0.0)
        at = np.clip(at, 0.0, sp.G - 1.0) - g0
        i, f = whole_and_rest(at, n - 2)               # beyond the corridor f < 0 or > 1: on in a straight line
        _, _, low, high = self.corridor.area(now.k + 1)
        outside = (at < 0) & (g0 > low) | (at > n - 1) & (g1 < high)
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
        felt = room + table.drops[:, None]
        in_walls = physics.wall * (room - physics.tm)
        off = physics.comfort * (felt - st.target) ** 2
        cost = np.where(ok, cost + below - in_walls, BIG) + off + sp.s.below_min_penalty * st.dt_h * (
            soft_penalty_np(st.tmin - felt, physics.w_lo) + soft_penalty_np(felt - st.tmax, physics.w_hi))
        return LookUps(i, corners, np.array(weights, REAL), cost.astype(REAL))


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
        # a room below its lowest temperature: no run there (drop, 1, point), but for one within its Minimum run time
        cold = too_cold_for_run(now.room + np.asarray(sp.DL, REAL)[:, None], now.physics.st.tmin)
        self.cold = np.where(cold, BIG, 0.0)[:, None, :].astype(REAL) if cold.any() else None

    def _nodes(self, y) -> TankPlaces:
        nodes = self.tanks
        j = np.clip(np.searchsorted(nodes, y, side="right") - 1, 0, self.sp.NT - 2)
        f = np.clip((y - nodes[j]) / (nodes[j + 1] - nodes[j]), 0.0, 1.0)
        return TankPlaces(j, f[:, None], (np.maximum(nodes[0] - y, 0.0) * self.sp.pen_lo)[:, None])

    def held(self):
        """0 where a run within its Minimum run time may stop, else BIG (drop, tank node, point): where it cannot go on
        or the tank is at its target."""
        may_stop = (~self.can_run | (self.tanks >= self.sp.tank.target - self.sp.tank.below_k))[None, :, None]
        return np.where(may_stop, 0.0, BIG).astype(REAL)
