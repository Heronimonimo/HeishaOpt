"""The least and the most heat a plan may give in each step. The plan looks them up once, at its start: that reads the
fitted model many times, so it is done in the plan's own process and not in Home Assistant (plan_process.py), for all
steps at once."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..config import CFG
from ..models.house_model import Params, flow_for, sun_kw, unit_air, unit_of
from .plan_types import Settings, Step
from .step_physics import conditions, cop_at, heater_rise, power_at_warmest, qmax_step, qmin_steps, warmest_room

CAPACITY_ITER = CFG["capacity"]["max_heat_iter"]       # the maximum heat: outlet ↔ heat at the frequency limit
LIMIT_HALVINGS = 25                                    # the search for the heat a power limit allows


def with_limits(p: Params, s: Settings, steps: list[Step]) -> list[Step]:
    """The steps with the minimum load (qmin) and the most heat (qmax): the unit's at the frequency limit, at the
    alternative sensor's when that gives more, and no more than the power limit allows."""
    steps = [replace(st, qmin=q) for st, q in zip(steps, qmin_steps(p, steps).tolist())]
    by_frequency = [st for st in steps if st.qmax is None and st.hz_lim is not None]
    if by_frequency:
        most = _heat_at_limit(p, s, by_frequency, [st.hz_lim for st in by_frequency])
        without = _heat_at_limit(p, s, by_frequency, [st.hz_lim_off or 0.0 for st in by_frequency])
        for st, heat, off in zip(by_frequency, most, without):
            st.qmax = heat
            if st.hz_lim_off is not None:
                st.qmax_off = off
                if off >= heat:
                    st.qmax, st.hz_lim = off, st.hz_lim_off
        if s.source_heater:
            beside = _heat_at_limit(p, s, by_frequency, [st.hz_lim for st in by_frequency], s.boiler_max_kw)
            for st, heat in zip(by_frequency, beside):
                st.qmax_heater = heat
    for st in steps:
        st.qmax = qmax_step(p, s, st)
    by_power = [st for st in steps if st.p_limit is not None and st.qmax_cond is None]
    for st, heat in zip(by_power, _heat_within_limit(p, s, by_power) if by_power else ()):
        st.qmax_cond, st.q_limit = st.qmax, heat
        st.qmax = st.qmax if heat is None else heat
    if s.source_heater and by_power:                       # the heat pump first: it gives more heat per kWh
        heat = np.array([st.qmax for st in by_power])
        for st, power in zip(by_power, power_at_warmest(p, s, by_power, heat).tolist()):
            st.source_ok = power + s.boiler_max_kw <= st.p_limit
    return steps


def with_heat_value(p: Params, s: Settings, steps: list[Step]) -> list[Step]:
    """The steps with what a kWh of heat kept in the house is worth: the average cost of making it for a house that
    stays at its target, over all steps. A step that needs no heat counts as 0: stored heat then saves nothing. And
    what a kWh costs to make (make_eur): the same average with every step counted."""
    need = np.array([(p.heat_loss + p.heat_loss_wind * st.wind) * (st.target - st.t_out) - p.internal_heat_gain
                     - sun_kw(p, st.irr, st.irr_slow) - st.q_other for st in steps])
    heat = np.maximum(need, [st.qmin for st in steps])
    flow = np.clip([flow_for(p, q, st.target) for q, st in zip(heat.tolist(), steps)], s.flow_min, s.flow_max)
    cop = cop_at(p, s, heat, flow, *conditions(steps)).tolist()        # in one look: one per step took 20 % of the plan
    worth = sum(st.price / c for st, c, q in zip(steps, cop, need) if q > 0) / len(steps)
    make = sum(abs(st.price) / c for st, c in zip(steps, cop)) / len(steps)    # negative prices: comfort still counts
    if s.source_heater:
        worth = max(worth, _heater_price(s, steps, need))
    return [replace(st, heat_eur=max(0.0, worth), make_eur=make) for st in steps]


def _heater_price(s: Settings, steps: list[Step], need: np.ndarray) -> float:
    """€/kWh: what the last kWh costs with the heat pump too small for the house at its target over all steps: the
    backup heater's, in the dearest of the cheapest steps that make up for it. Heat kept in the house then saves that,
    not the heat pump's. 0: the heat pump is enough."""
    hours = np.array([st.dt_h for st in steps])
    short = float(((need - [st.qmax for st in steps]) * hours).sum())
    if short <= 0:
        return 0.0
    made, price = 0.0, 0.0
    for price, step_h in sorted((st.price, st.dt_h) for st in steps if st.source_ok):
        made += s.boiler_max_kw * step_h
        if made >= short:
            break
    return price


def _heat_at_limit(p: Params, s: Settings, steps: list[Step], hz: list[float], heater: float = 0.0) -> list[float]:
    """Per step the unit's heat at the frequency limit hz, with its outlet at what the emitters need for that heat, at
    most Max flow temperature: the frequency limit leads. Until 11 Dec 2026 the outlet was Max flow temperature, so at a
    cooler outlet the heat cap was reached below the limit. heater: kW of the backup heater next to it, behind the heat
    pump's outlet."""
    rise = heater_rise(p, s) if heater else 0.0
    unit, hz, air = unit_of(p), np.array(hz), np.array([unit_air(st) for st in steps])
    rooms = [warmest_room(st) for st in steps]
    heat, going = unit.heat(hz, air, s.flow_max), np.full(len(steps), True)
    for _ in range(CAPACITY_ITER):
        flow = [min(s.flow_max, max(s.flow_min, flow_for(p, q + heater, room))) - rise
                for q, room in zip(heat.tolist(), rooms)]
        before, heat = heat, np.where(going, unit.heat(hz, air, np.array(flow)), heat)
        going &= np.abs(heat - before) >= 0.005        # a step that has settled stays
        if not going.any():
            break
    return heat.tolist()


def _heat_within_limit(p: Params, s: Settings, steps: list[Step]) -> list[float | None]:
    """Per step the most heat whose electricity (power_at_warmest) fits under the step's power limit. None: all of it
    fits; 0: not even the minimum load does, so the heat pump cannot run in this step."""
    limit, low, high = (np.array([getattr(st, name) for st in steps]) for name in ("p_limit", "qmin", "qmax"))

    def fits(heat):
        return power_at_warmest(p, s, steps, heat) <= limit              # NaN (more than the emitters take): no
    whole, off = fits(high), ~fits(low)
    for _ in range(LIMIT_HALVINGS):
        middle = 0.5 * (low + high)
        ok = fits(middle)
        low, high = np.where(ok, middle, low), np.where(ok, high, middle)
    return [None if a else 0.0 if b else q for a, b, q in zip(whole, off, low.tolist())]
