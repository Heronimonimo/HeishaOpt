"""The least and the most heat a plan may give in each step. The plan looks them up once, at its start: that reads the
unit map many times, so it is done in the plan's own process and not in Home Assistant (plan_process.py)."""
from __future__ import annotations

import math
from dataclasses import replace

from ..config import CFG
from ..models.house_model import Params, flow_for, unit_air, unit_of
from .plan_types import Settings, Step
from .step_physics import heat_at, qmax_step, qmin_step

NO_TARGET_ROOM_C = CFG["plan"]["no_target_room_c"]     # °C: the room of a step without any room target
CAPACITY_ITER = CFG["capacity"]["max_heat_iter"]       # the maximum heat: outlet ↔ heat at the frequency limit


def with_limits(p: Params, s: Settings, st: Step) -> Step:
    """The step with the minimum load (qmin) and the most heat (qmax): the unit's at the frequency limit, at the
    alternative sensor's when that gives more, and no more than its power limit allows."""
    st = replace(st)
    if st.qmax is None and st.hz_lim is not None:
        st.qmax = _heat_at_limit(p, s, st, st.hz_lim)
        if st.hz_lim_off is not None:
            st.qmax_off = _heat_at_limit(p, s, st, st.hz_lim_off)
            if st.qmax_off >= st.qmax:
                st.qmax, st.hz_lim = st.qmax_off, st.hz_lim_off
    st.qmin, st.qmax = qmin_step(p, st), qmax_step(p, s, st)
    if st.p_limit is not None and st.qmax_cond is None:
        st.qmax_cond, st.q_limit = st.qmax, _heat_within_limit(p, s, st)
        st.qmax = st.qmax if st.q_limit is None else st.q_limit
    return st


def _warmest_room(st: Step) -> float:
    """The warmest room the plan may aim for in the step (the band's top): the heating water is warmest there."""
    return next((room for room in (st.tmax, st.target, st.tmin) if room is not None), NO_TARGET_ROOM_C)


def _heat_at_limit(p: Params, s: Settings, st: Step, hz: float) -> float:
    """The unit's heat at the frequency limit hz, with its outlet at what the emitters need for that heat, at most Max
    flow temperature: the frequency limit leads. Until 11 Dec 2026 the outlet was Max flow temperature, so at a cooler
    outlet the heat cap was reached below the limit."""
    unit, air, room = unit_of(p), unit_air(st), _warmest_room(st)
    heat = unit.heat(hz, air, s.flow_max)
    for _ in range(CAPACITY_ITER):
        before, heat = heat, unit.heat(hz, air, min(s.flow_max, max(s.flow_min, flow_for(p, heat, room))))
        if abs(heat - before) < 0.005:
            break
    return heat


def _heat_within_limit(p: Params, s: Settings, st: Step) -> float | None:
    """The most heat whose expected electricity (the plan's own model: heat ÷ COP at the water temperature it needs, the
    step's outdoor air) fits under the step's power limit. None: all of it fits; 0: not even the minimum load does, so
    the heat pump cannot run in this step."""
    def power(heat: float) -> float:
        needed = heat_at(p, s, heat, _warmest_room(st), unit_air(st), st.rh, st.irr, st.wind)
        return math.inf if needed is None else needed[2]     # None: the emitters cannot take that heat
    if power(st.qmax) <= st.p_limit:
        return None
    if power(st.qmin) > st.p_limit:
        return 0.0
    low, high = st.qmin, st.qmax
    for _ in range(25):
        middle = 0.5 * (low + high)
        low, high = (middle, high) if power(middle) <= st.p_limit else (low, middle)
    return low
