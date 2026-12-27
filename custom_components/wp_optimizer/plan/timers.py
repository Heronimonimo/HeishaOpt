"""The plan's minimum times: a number per heat pump, second heat source and Tank run that says how long each has been on
or off, as far as it matters, and how that goes on in a step."""
from __future__ import annotations

import itertools
from typing import NamedTuple

from .plan_types import Settings, TankIn


class TimerState(NamedTuple):
    """One situation of the minimum times (Timers has the numbers' meaning)."""
    heat_pump: int
    source: int
    run: int


class Act(NamedTuple):
    """What a plan does in a step, as far as the minimum times go."""
    on: bool                                           # the heat pump heats the house
    source: bool                                       # the second heat source is on
    run: bool                                          # a Tank run


class Timers:
    """heat pump: its heating of the house (#142: hot water does not count for the minimum on and off times). 0 … off
    − 1 off for so many steps (the last: long enough), off … off + on − 1 on for so many (the last: long enough, and
    past the start-up profile). A Tank run between two heating steps leaves it where it is (heat_pump_in_run). Second
    heat source: the same with its own minimum times; without one only 0. Tank run: 0 none, 1 … RUN − 2 one that may
    not pause yet, RUN − 1 one that may; a Minimum run time of one step needs none."""

    def __init__(self, s: Settings, second_source: bool, tank: TankIn | None, water: bool):
        profile = list(s.ramp or [])
        self.steady = len(profile)                     # the ramp step of a heat pump past its start-up
        # with the water node the COP follows from the water's temperature: the electricity then falls as the heat does
        self._shares = [(heat, heat if water else power) for heat, power in profile] + [(1.0, 1.0)]
        self.off, self.min_on = max(1, s.min_off_steps), max(1, s.min_on_steps)
        self.on = max(self.min_on, self.steady + 1)
        self.heat_pumps = self.off + self.on
        # the source's own times ...
        self.source_off = max(1, s.src_min_off_steps) if s.src_min_off_steps else self.off
        self.source_on = max(1, s.src_min_on_steps) if s.src_min_on_steps else self.min_on    # ... else the heat pump's
        self.sources = self.source_off + self.source_on if second_source else 1
        run = max(1, int(tank.min_run_steps)) if tank is not None else 1
        self.runs = run + 1 if run > 1 else 1
        self.count = self.heat_pumps * self.sources * self.runs
        self.acts = [Act(on, source, tank_run) for on in (False, True) for source in (False, True)
                     for tank_run in (False, True) if not tank_run or (tank is not None and not on)]

    def base(self, heat_pump: int, source: int, run: int = 0) -> int:
        """The number of a timer state."""
        return (heat_pump * self.sources + source) * self.runs + run

    def after(self, states: set[TimerState], acts: list[Act]) -> set[TimerState]:
        """The timer states a step can lead to from any of these with any of these acts."""
        out: set = set()
        for (heat_pump, source, run), act in itertools.product(states, acts):
            heat_pumps = self.heat_pump_in_run(heat_pump) if act.run else [self.heat_pump_after(heat_pump, act.on)]
            runs = {self.run_after(run), self.run_done} if act.run else {0}
            out |= {TimerState(*state) for state in
                    itertools.product(heat_pumps, [self.source_after(source, act.source)], runs) if None not in state}
        return out

    def heat_pump_after(self, heat_pump: int, on: bool) -> int | None:
        """The heat pump's timer after a step in which it heats the house or is off, None: not allowed yet."""
        long_off = self.off - 1
        if heat_pump <= long_off:
            if on:
                return self.off if heat_pump == long_off else None
            return min(heat_pump + 1, long_off)
        steps_on = heat_pump - self.off + 1
        if not on:
            return 0 if steps_on >= self.min_on else None
        return self.off + min(steps_on, self.on - 1)

    def heat_pump_in_run(self, heat_pump: int) -> list[int]:
        """What the heat pump's timer can be after a step of a Tank run. Not heating: the time off goes on. Heating: the
        run only interrupts it, or, past the minimum on time, the heating ended when the run began and the time off
        counts from there. The plan takes the one that suits what follows."""
        long_off = self.off - 1
        if heat_pump <= long_off:
            return [min(heat_pump + 1, long_off)]
        return [heat_pump, 0] if heat_pump - self.off + 1 >= self.min_on else [heat_pump]

    def compressor_on(self, heat_pump: int, run: int) -> bool:
        """Whether the compressor ran in the step before, for the house or a Tank run. (With a Minimum run time of one
        step a Tank run leaves no trace in the timers: it then counts as off.)"""
        return heat_pump >= self.off or run > 0

    def source_after(self, source: int, on: bool) -> int | None:
        """The second heat source's timer after a step on or off, None: not allowed yet."""
        if self.sources == 1:
            return None if on else 0
        long_off = self.source_off - 1
        if source <= long_off:
            if on:
                return self.source_off if source == long_off else None
            return min(source + 1, long_off)
        steps_on = source - self.source_off + 1
        if not on:
            return 0 if steps_on >= self.source_on else None
        return self.source_off + min(steps_on, self.source_on - 1)

    def run_after(self, run: int) -> int:
        """The Tank run's timer after a step more of it."""
        return min(run + 1, self.runs - 1)

    @property
    def run_done(self) -> int:
        """The Tank run's timer after the step in which the tank got to its top."""
        return self.runs - 1

    def held_on(self, state: TimerState) -> bool:
        """Whether the heat pump is within its minimum on time or a Tank run's."""
        return self.off <= state.heat_pump < self.off + self.min_on - 1 or self.run_locked(state.run)

    def way_out(self, state: TimerState) -> TimerState:
        """The timers a heat pump held on goes on with where nothing is allowed: even at minimum load the water would
        pass its maximum. The heat pump then stops by itself, so the plan may stop there too."""
        return TimerState(self.long_on, state.source, 0)

    def held_ramp(self, state: TimerState) -> int:
        """The step of the start-up profile a heat pump held on would do next."""
        return self.ramp_step(self.heat_pump_after(state.heat_pump, True) or self.long_on)

    def run_locked(self, run: int) -> bool:
        """Whether a Tank run is within its Minimum run time."""
        return 0 < run < self.runs - 1

    def ramp_step(self, heat_pump: int) -> int:
        """The step of the start-up profile a heat pump with this timer has just done."""
        return min(heat_pump - self.off, self.steady) if heat_pump >= self.off else self.steady

    def shares(self, ramp_step: int) -> tuple[float, float]:
        """The share of the heat and of the electricity in a step of the start-up profile."""
        return self._shares[ramp_step]

    @property
    def long_on(self) -> int:
        """A heat pump on for long enough."""
        return self.heat_pumps - 1
