"""The choices from one state of the plan, with their cost: heat pump off, on at its best heat, the second heat source,
a hot-water run. The forward pass takes the best of them; the backward pass (backward.py) works out the same for all
states at once, and tests/plan_reference.py checks it with this one."""
from __future__ import annotations

import functools
import math
from typing import NamedTuple

from ..config import CFG
from ..models.house_model import water_steady, water_step
from .interpolation import Interpolation
from .state_space import State, StateSpace
from .step_physics import TIE_BREAK, StepPhysics, soft_penalty

_P = CFG["plan"]
# kWh of electricity (at the step's price) per compressor start: prefers fewer starts
START_TIE_KWH = _P["start_tie_kwh"]
SEARCH_TOL = _P["search_tol_kw"]      # kW: the backward pass tries the heat in levels at most this far apart ...
LEVELS_MAX = _P["search_levels_max"]  # ... and at most this many
SEARCH_FINE = _P["search_fine_kw"]    # kW: the forward pass finds the heat this closely
INF = float("inf")
BIG = 1e9                             # an impossible state's value in the arithmetic (INF · 0 would be no number)
GOLDEN = 0.6180339887
CHANGE_SHARE = _P["change_share"]     # what changing the heat costs in the choice: this share of making it ...
CHANGE_H = _P["change_h"]             # h: ... for so long
HALVINGS = 8                          # to find the highest possible heat


class Stage(NamedTuple):
    """What one step does."""
    cost: float                                        # €: electricity and the second heat source
    comfort: float                                     # €: the comfort penalty, the tie-break, less the heat into walls
    room: float                                        # °C after the step
    excess: float                                      # K: the water over that room
    drop: float                                        # K: the drop after the heat stops
    outlet: float | None                               # °C: the heat pump's water, None: off
    cop: float
    power: float                                       # kW of electricity
    source_flow: float | None                          # °C: the second heat source's water
    heat: float                                        # kW the heat pump gives, start-up profile included


class TankUse(NamedTuple):
    """What the tank does in a step."""
    run: bool = False
    power: float = 0.0                                 # kW of electricity
    share: float = 0.0                                 # of the step the run takes


class Option(NamedTuple):
    """A choice in a step."""
    value: float                                       # €: what it costs from here to the horizon's end ...
    now: float                                         # €: ... and of that in this step
    heat: float                                        # kW: the heat pump's, at full power
    source: float                                      # kW: the second heat source's
    after: State
    starts: bool                                       # the compressor
    stage: Stage
    tank: TankUse | None                              # None: no tank in the plan

    @property
    def heat_pump_on(self) -> bool:
        return self.heat > 0 or (self.tank is not None and self.tank.run)


def heat_levels(low: float, high: float) -> list[float]:
    """The heats the backward pass tries in a step: from minimum load to the maximum at most SEARCH_TOL apart (a wide
    range: LEVELS_MAX of them)."""
    if high - low < SEARCH_FINE:
        return [low]
    n = min(LEVELS_MAX, int(math.ceil((high - low) / SEARCH_TOL - 1e-9)) + 1)
    return [low + (high - low) * j / (n - 1) for j in range(n)]


def highest_possible(value, low: float, high: float) -> float:
    """The highest heat with a finite value, from a possible and an impossible one."""
    for _ in range(HALVINGS):
        middle = 0.5 * (low + high)
        low, high = (low, middle) if value(middle) == INF else (middle, high)
    return low


def best_heat(value, low: float, high: float) -> float | None:
    """The heat with the least value (INF: not possible) by a golden section search: the cost is nearly always convex in
    the heat, as the electricity rises faster than the heat. Not always: full heat before a dear step can save a run
    later, so both ends stay in the choice. To SEARCH_FINE. None: none is possible."""
    if high - low < SEARCH_FINE:
        return low if value(low) < INF else None
    if value(high) == INF:
        if value(low) == INF:
            return None
        high = highest_possible(value, low, high)
    if value(low) == INF:
        return high
    a, b = low, high                                   # the least is between these
    c, d = b - GOLDEN * (b - a), a + GOLDEN * (b - a)
    while b - a > SEARCH_FINE:
        if value(c) <= value(d):
            b, d = d, c
            c = b - GOLDEN * (b - a)
        else:
            a, c = c, d
            d = a + GOLDEN * (b - a)
    return min((low, high, c, d), key=value)


class Options:
    """at(…) → the choices from a state; search: how the best heat is found (best_heat's signature)."""

    def __init__(self, sp: StateSpace, search=best_heat):
        self.sp, self.search = sp, search
        self.before: float | None = None               # kW: the heat in the step before (None: the heat pump was off)
        self.between = Interpolation(sp)
        # the heat pump and the second heat source at the same time
        self.both = sp.s.source_room or sp.s.hybrid_parallel

    def at(self, physics: StepPhysics, k: int, state: State, values) -> list[Option]:
        """Every allowed choice at step k (its physics); values: those of step k + 1."""
        return Here(self, physics, k, values, state).options(state)


class Here:
    """One room, water excess, drop and tank in a step: what each choice does from there, worked out once for all timer
    states."""

    def __init__(self, options: Options, physics: StepPhysics, k: int, values, state: State):
        self.sp, self.both, self.search, self.between = options.sp, options.both, options.search, options.between
        self.physics, self.values, self.before = physics, values, options.before
        self.room, self.excess, self.drop = state.room, state.excess, state.drop
        self.tank = _TankHere(self.sp, physics, k, state) if self.sp.tank is not None else None
        self.tank_after = self.tank.fallen if self.tank else 0.0
        self._stages: dict = {}
        self._heats: dict = {}

    def options(self, timers) -> list[Option]:
        """The choices from these timers (heat_pump, source, run)."""
        found = []
        if self.tank is None or self.tank.may_heat_house(timers.run):
            for source in self.sp.blev:
                found += [self._off(timers, source), self._on(timers, source)]
        if self.tank is not None and self.tank.may_run(timers.run):
            found += [self._run(timers, source, after) for source in self.sp.blev
                      for after in self.sp.timers.heat_pump_in_run(timers.heat_pump)]
        return [option for option in found if option is not None]

    # ------------------------------------------------------------------------------------------------ the choices
    def _off(self, timers, source: float) -> Option | None:
        """The house without the heat pump."""
        after = self.sp.timers.heat_pump_after(timers.heat_pump, False)
        source_after = self.sp.timers.source_after(timers.source, source > 0)
        if after is None or source_after is None or (source > 0 and self.sp.s.source_heater):
            return None
        return self._house(0.0, self.sp.timers.steady, source, after, source_after, False)

    def _on(self, timers, source: float) -> Option | None:
        """The house with the heat pump at its best heat, next to a second heat source where both may run (until 0.28 it
        was fixed at its maximum then, which the warmer water made impossible: "both" never came out)."""
        times, physics = self.sp.timers, self.physics
        after = times.heat_pump_after(timers.heat_pump, True)
        starts = not times.compressor_on(timers.heat_pump, timers.run)
        source_after = times.source_after(timers.source, source > 0)
        if after is None or source_after is None or physics.qhi <= 0:
            return None
        if source > 0 and not (self.both and physics.st.source_ok):
            return None
        ramp, base = times.ramp_step(after), times.base(after, source_after)
        if (base, source) not in self._heats:
            value = functools.cache(lambda heat: self._value(heat, ramp, source, base))    # the search asks some twice
            self._heats[base, source] = self._best_heat(value, physics.most(source))
        heat = self._heats[base, source]
        return None if heat is None else self._house(heat, ramp, source, after, source_after, starts)

    def _best_heat(self, value, most: float) -> float | None:
        """The best heat, where a change from the step before costs CHANGE_SHARE of making the changed heat for
        CHANGE_H: small steps back and forth are not worth it, a real difference in price or weather is. Only in the
        choice: not in the plan's cost."""
        physics, before = self.physics, self.before
        if before is None or not CHANGE_SHARE:
            return self.search(value, physics.qlo, most)
        per_kw = CHANGE_SHARE * CHANGE_H * physics.st.make_eur
        steady = functools.cache(lambda heat: value(heat) + per_kw * abs(heat - before))
        best = self.search(steady, physics.qlo, most)
        same = min(most, max(physics.qlo, before))       # the search can miss the corner at no change
        return same if steady(same) < (INF if best is None else steady(best)) else best

    def _house(self, heat: float, ramp: int, source: float, heat_pump: int, source_after: int,
               starts: bool) -> Option | None:
        """The option of a house step with this heat, and the timers after it."""
        value = self._value(heat, ramp, source, self.sp.timers.base(heat_pump, source_after))
        if value == INF:
            return None
        # a start costs a little electricity: a plan that differs only by an extra stop and start keeps running, with a
        # flat price too
        extra = START_TIE_KWH * self.physics.st.price if starts else 0.0
        stage, _ = self._stage(heat, ramp, source)
        after = State(heat_pump, source_after, 0, stage.room, stage.excess, stage.drop, self.tank_after)
        return Option(value + extra, stage.cost + stage.comfort + extra, heat, source, after, starts, stage,
                      TankUse() if self.tank else None)

    def _run(self, timers, source: float, after: int) -> Option | None:
        """A Tank run: the compressor on, no heat of it for the house. after: the heat pump's timer after it."""
        times, tank = self.sp.timers, self.tank
        starts = not times.compressor_on(timers.heat_pump, timers.run)
        source_after = times.source_after(timers.source, source > 0)
        if source_after is None or (source > 0 and (not self.both or self.sp.s.source_heater)):
            return None
        stage = self.stage(0.0, times.steady, source, tank.power)
        if stage is None:
            return None
        run = times.run_done if tank.reached else times.run_after(timers.run)
        place = self.between.place(stage.room, stage.excess, stage.drop, tank.warmed)
        # each piece of a run costs a valve switch like a start, and a start when the compressor was off
        extra = START_TIE_KWH * self.physics.st.price * ((1.0 if starts else 0.0) + (1.0 if timers.run == 0 else 0.0))
        later = self.between.read(self.values, times.base(after, source_after, run), place)
        late = tank.late_cost(timers.run)
        value = stage.cost + stage.comfort + later + extra + late
        return Option(value, stage.cost + stage.comfort + extra + late, 0.0, source,
                      State(after, source_after, run, *stage[2:5], tank.warmed), starts, stage,
                      TankUse(True, tank.power, tank.share))

    # ------------------------------------------------------------------------------------------------ what a heat does
    def _value(self, heat: float, ramp: int, source: float, base: int) -> float:
        """The cost of a house step with this heat and of everything after it; INF: not possible."""
        stage, place = self._stage(heat, ramp, source)
        if stage is None:
            return INF
        return stage.cost + stage.comfort + self.between.read(self.values, base, place)

    def _stage(self, heat: float, ramp: int, source: float):
        """(stage(), its Place) of a house step, once."""
        found = self._stages.get((heat, ramp, source))
        if found is None:
            stage = self.stage(heat, ramp, source)
            place = stage and self.between.place(stage.room, stage.excess, stage.drop, self.tank_after)
            found = self._stages[heat, ramp, source] = stage, place
        return found

    def stage(self, heat: float, ramp: int, source: float, run_power: float | None = None) -> Stage | None:
        """One step with this heat from the heat pump (in a step of its start-up profile) and the second heat source
        (into the water, or straight into the room). run_power: a Tank run's electricity. None: the water would get too
        warm."""
        sp, s, physics, st = self.sp, self.sp.s, self.physics, self.physics.st
        heat_share, power_share = sp.timers.shares(ramp) if heat > 0 else (1.0, 1.0)
        given = heat * heat_share
        to_room = source if s.source_room else 0.0
        into_water = given + (source - to_room)
        rise = sp.rise(into_water)                     # the outlet above the water's mean
        if not sp.water:
            excess, warmth = water_steady(sp.p, into_water), into_water
            outlet = self.room + excess + rise
            cop_water = outlet if outlet >= s.flow_min else s.flow_min
        else:
            excess, warmth = (sp.wtab(self.excess, into_water) if st.dt_h == sp.wt_dt
                              else water_step(sp.p, self.excess, into_water, st.dt_h))
            outlet = self.room + excess + rise
            cop_water = self.room + 0.5 * (self.excess + excess) + rise
        cop_water -= sp.heater_rise if source > 0 else 0.0           # the heat pump's own outlet, before the heater
        hottest = s.boiler_flow_max if into_water - given > 0 and heat <= 0 else s.flow_max
        if into_water > 0 and outlet > hottest + 1e-9:
            return None
        cop = 0.0
        if heat > 0:
            cop = physics.cop_at(heat, cop_water)
            power = heat / cop * power_share + st.aux_on_kw
        elif run_power is not None:
            power = run_power + st.aux_on_kw
        else:
            power = s.off_kw + st.aux_off_kw
        room = physics.a * self.room + physics.b * (warmth + to_room) + physics.c
        drop = (physics.d_on if heat > 0 or source > 0 else physics.d_off)(self.drop) if sp.ND > 1 else 0.0
        felt = room + drop
        discomfort = soft_penalty(st.tmin - felt, physics.w_lo) + soft_penalty(felt - st.tmax, physics.w_hi)
        warmest = max(outlet, s.flow_min)
        return Stage(st.price * power * st.dt_h + physics.src_eur * source * st.dt_h,
                     physics.comfort * (felt - st.target) ** 2 + s.below_min_penalty * discomfort * st.dt_h
                     + TIE_BREAK * (into_water + to_room) * st.dt_h
                     - physics.wall * (room - physics.tm),
                     room, (self.room + excess) - room, drop, warmest if heat > 0 else None, cop, power,
                     warmest if source > 0 and not s.source_room else None, given)


def too_cold_for_run(felt, tmin: float):
    """Whether the room (°C, one or an array) is below its lowest temperature: the steering then holds a Tank run back
    (heatpump/tank_control.py), so the plan heats the house first (#184). Only a run within its Minimum run time goes
    on."""
    return felt < tmin - 1e-3                          # the same with the arrays' rounding


class _TankHere:
    """The tank in a step, from one temperature: what it falls to, and what a run does. A run gains up to the top (the
    target, or the Maximum tank target), where the heat pump ends it."""

    def __init__(self, sp: StateSpace, physics: StepPhysics, k: int, state: State):
        tank, now = sp.tank, state.tank
        over = max(0.0, now - tank.target)
        self.times = sp.timers
        self.cold = too_cold_for_run(state.room + state.drop, physics.st.tmin)
        self.fallen = now - (tank.fall[k] + tank.fall2[k] * over)
        gain = tank.gain[k]
        self.possible = gain > 0 and now < tank.top - tank.below_k
        # a run within its Minimum run time goes on, unless it cannot or the tank is at its target (going on above that
        # is the plan's choice, never forced): ADR-0012 decision 4
        self.may_stop = not self.possible or now >= tank.target - tank.below_k
        # outside the hot-water hours a run starts or goes on only for a tank about to fall below its floor
        self.may_start = tank.start_ok is None or tank.start_ok[k]
        self.may_go_on = tank.start_ok is None or tank.go_ok[k]
        self.low, self.rescue_eur = self.fallen < tank.floor + tank.rescue_k, tank.rescue_eur
        if self.possible:
            self.reached = self.fallen + gain >= tank.top
            self.share = (tank.top - self.fallen) / gain if self.reached else 1.0
            self.warmed = tank.top if self.reached else self.fallen + gain
            self.power = (tank.pel0[k] + tank.pel1[k] * (now - tank.target) + tank.pel2[k] * over) * self.share

    def _in_hours(self, run: int) -> bool:
        return self.may_start if run == 0 else self.may_go_on or self.times.run_locked(run)

    def may_heat_house(self, run: int) -> bool:
        return self.may_stop or not self.times.run_locked(run)

    def may_run(self, run: int) -> bool:
        if self.cold and not self.times.run_locked(run):
            return False
        return self.possible and (self.low or self._in_hours(run))

    def late_cost(self, run: int) -> float:
        """€: a start outside the hours counts extra, so the plan does not let the tank run down for it."""
        return self.rescue_eur if run == 0 and not self.may_start else 0.0
