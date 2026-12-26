"""One plan step's physics: the heat the heat pump can give, its COP and electricity, the second heat source and the
cost of comfort; StepPhysics holds them for a step, ready for the plan's many look-ups."""
from __future__ import annotations

import bisect
import math

from ..config import CFG
from ..models.house_model import (COP_RANGE, OFF_DROP_RECOVER_H, OFF_DROP_TAU_H, Params, flow_for, hz_at, local_hour,
                                  mass_step, qmin_at, room_step, unit_air, unit_of, water_rise)
from ..models.rounding import rnd
from ..models.unit_view import cw                    # the heating liquid: kW per (l/min · K)
from .plan_types import Settings, Step

_P = CFG["plan"]
TIE_BREAK = _P["tie_break"]          # €/kWh heat, makes equal-cost plans unique (prefers less heat)
COP_Q_POINTS = _P["cop_q_points"]    # the COP per step between this many heats from minimum load to maximum ...
COP_FLOW_LO = _P["cop_flow_lo"]      # ... and flows from this (°C) in 1 K steps to the highest flow (linear between)
# output levels of a modulating boiler between its minimum and maximum
BOILER_LEVELS = CFG["hybrid"]["boiler_levels"]


def soft_penalty(d: float, w: float) -> float:
    """Penalty shape (in K) at d beyond a soft edge with a soft zone w wide: 0 inside, quadratic
    through the zone (slope 0 → 1), then linear with slope 1. Smooth, so a reading a few hundredths
    past the soft edge costs almost nothing and the correction is spread out instead of a burst."""
    if d <= 0:
        return 0.0
    if w <= 1e-6:
        return d
    return d * d / (2 * w) if d <= w else d - w / 2


def soft_widths(st: Step) -> tuple[float, float]:
    """K from the comfort band to the hard limits, below and above it: the penalty grows gently within them."""
    return (0.0 if st.hmin is None else max(0.0, st.tmin - st.hmin),
            0.0 if st.hmax is None else max(0.0, st.hmax - st.tmax))


def comfort_cost(s: Settings, st: Step, t: float, q: float) -> float:
    """€: a step's comfort penalty at room t and the tie-break on its heat q, as Options and the backward pass count."""
    w_lo, w_hi = soft_widths(st)
    pen = soft_penalty(st.tmin - t, w_lo) + soft_penalty(t - st.tmax, w_hi)
    return s.below_min_penalty * pen * st.dt_h + TIE_BREAK * q * st.dt_h


def qmax_step(p: Params, s: Settings, st: Step) -> float:
    """Highest heat output in this step: learned (carried by the step) when known, else qmax_at."""
    return st.qmax if st.qmax is not None else qmax_at(p, s, unit_air(st), st.rh, st.t_reading)


def alt_needed(s: Settings, st: Step, q: float) -> bool | None:
    """Whether this planned output needs the alternative outdoor sensor (more than the learned output without it;
    None: no learned capacity). For the plan and its display; the steering judges the wanted frequency against
    the frequency limit live (capacity.alt_need)."""
    if st.qmax_off is None or q <= 0:
        return None if st.qmax_off is None else False
    return q > st.qmax_off + 1e-6


def qmax_at(p: Params, s: Settings, t_out: float, rh: float | None = None, reading: float | None = None) -> float:
    """Highest heat output: the unit map's heat at the air t_out (a step's: the air at the unit) at the frequency
    limit for the heat pump's own outdoor reading (None: t_out), at the warmest water allowed."""
    return max(qmin_at(p, t_out, None, rh, reading), _unit(p, s).qmax(t_out, s.flow_max, reading, rh))


def max_rows(p: Params, s: Settings, st: Step) -> dict:
    """The step's maximum under the conditions alone (weather, capacity, emitters) and under *Power limit for the
    plan*, as heat, electricity and frequency (for the graphs), at the warmest room the plan may aim for."""
    q_cond = st.qmax_cond if st.qmax_cond is not None else qmax_step(p, s, st)
    room = st.tmax if st.tmax is not None else st.target

    def pel(q):
        if q <= 0:
            return 0.0
        r = heat_at(p, s, q, room, unit_air(st), st.rh, st.irr, st.wind)
        return None if r is None else rnd(r[2], "power_kw")
    # the maximum frequency: the unit's limit at the reading it will see (with the alternative sensor its lower
    # reading: a higher step) when the capacity comes from the limit; else the frequency for that heat
    hz_max = 0
    if q_cond > 0:
        hz_max = round(st.hz_lim if st.hz_lim is not None else hz_at(p, q_cond, unit_air(st), None, st.rh))
    return {"q_max_cond": rnd(q_cond, "power_kw"), "hz_max": hz_max,
            "hz_max_off": None if st.hz_lim_off is None else (round(st.hz_lim_off) if q_cond > 0 else 0),
            "p_el_max": pel(q_cond), "p_el_limit": None if st.q_limit is None else pel(st.q_limit)}


def heat_ends(p: Params, s: Settings, st: Step) -> list[float]:
    """0 (off), the minimum load and the maximum: the ends of the continuous heat range (for the hybrid
    combinations and the display; the plan searches the heat in between)."""
    hi = qmax_step(p, s, st)
    if hi <= 0:
        return [0.0]
    lo = min(qmin_at(p, unit_air(st), None, st.rh, st.t_reading), hi)
    return [0.0, lo] if hi - lo < 1e-6 else [0.0, lo, hi]


def boiler_levels(s: Settings) -> list[float]:
    """0 (off) and the boiler's outputs: a modulating boiler BOILER_LEVELS between its minimum and maximum, an
    on/off boiler its maximum."""
    if not s.hybrid or not s.source_available or s.boiler_max_kw <= 0:
        return [0.0]
    hi, lo = s.boiler_max_kw, min(max(0.0, s.boiler_min_kw), s.boiler_max_kw)
    if not s.boiler_modulating or BOILER_LEVELS <= 1 or hi - lo < 1e-6:
        return [0.0, hi]
    return [0.0] + [lo + (hi - lo) * i / (BOILER_LEVELS - 1) for i in range(BOILER_LEVELS)]


def src_cop_at(s: Settings, t_out: float) -> float:
    """COP of an electric second heat source at this outdoor temperature: linear through −7 and +7 °C, at least 1."""
    return max(1.0, s.src_copm7 + (s.src_cop7 - s.src_copm7) * (t_out + 7.0) / 14.0)


def src_eur_kwh(s: Settings, st: Step) -> float:
    """€ per kWh of heat from the second heat source in this step: electricity (the step's price ÷ COP) or a fuel."""
    return st.price / src_cop_at(s, st.t_out) if s.source_elec else s.gas_eur_kwh


def is_low(p: Params, s: Settings, st: Step, q: float) -> bool:
    """At (or just above) the minimum load: the heat pump runs at minimum frequency."""
    a = heat_ends(p, s, st)
    return s.lowload and q > 0 and len(a) > 1 and q <= a[1] + s.minload_margin + 1e-9


def _unit(p: Params, s: Settings):
    """The heat pump's numbers: Params.unit (the coordinator sets it: the Model's unit map)."""
    return unit_of(p)


def pump_choice(p: Params, s: Settings, q: float, flow: float, t_out: float, rh: float | None = None,
                irr: float | None = None, wind: float | None = None) -> tuple[float, float] | None:
    """(l/min, electricity kW incl. the pump) for heat q at this outlet: the pump flow of s.pump_flows with the least
    heat pump + pump electricity. The radiators need the water's mean (flow − outlet_rise); at a higher pump flow the
    outlet sits closer to it (half the smaller ΔT), so the compressor works a little less hard, and the pump uses
    more. The unit map gives the first, the calibrated pump curve the second. None without pump flows."""
    u = _unit(p, s)
    if not s.pump_flows or q <= 0 or not hasattr(u, "pump_kw"):
        return None
    mean = flow - water_rise(p, q)
    out_at = lambda lpm: mean + q / (cw() * max(0.5, lpm)) / 2.0
    # the best flow changes slowly with the conditions: chosen once per rounded condition (heat 0.1 kW, water and
    # outdoor 0.5 K, humidity 5 %) and kept for the plan (Settings is made per plan); the electricity is then
    # looked up exactly at that flow (the map's electricity includes the pump's: unit.pump_kw_at)
    key = (round(q, 1), round(mean * 2.0), round(t_out * 2.0), None if rh is None else round(rh / 5.0))
    lpm = s.pump_memo.get(key)
    if lpm is None:
        best = None
        for f_lpm, _pk in s.pump_flows:
            e = u.by_heat(q, t_out, out_at(f_lpm), rh, irr, wind, lpm=f_lpm)[1]
            if e is not None and e > 0 and (best is None or e < best[1]):
                best = (f_lpm, e)
        if best is None:
            return None
        s.pump_memo[key] = lpm = best[0]
    e = u.by_heat(q, t_out, out_at(lpm), rh, irr, wind, lpm=lpm)[1]
    return (lpm, e) if e is not None and e > 0 else None


def cop_at(p: Params, s: Settings, q: float, flow: float, t_out: float, rh: float | None = None,
            irr: float | None = None, wind: float | None = None) -> float:
    """COP for heat q at this flow temperature from the heat pump's numbers in use (Params.unit: the unit map), at
    the plan's pump flow (pump_choice) when the pump is steered. The plan and the saving per K both use this."""
    pc = pump_choice(p, s, q, flow, t_out, rh, irr, wind)
    if pc is not None:
        return max(COP_RANGE[0], min(COP_RANGE[1], max(q, 0.05) / pc[1]))
    return _unit(p, s).cop(q, t_out, flow, rh, irr, wind)


def heat_at(p: Params, s: Settings, q: float, t: float, t_out: float, rh: float | None = None,
          irr: float | None = None, wind: float | None = None, q_total: float | None = None):
    """(flow, cop, p_el) for heat q at room t, or None if the emitters cannot deliver it.
    Off: s.off_kw (the water pump running, or the unit idle when the heat pump is switched off).
    q_total: the emitters' heat when a boiler adds to it in parallel (the water temperature they need)."""
    if q <= 0:
        return t, 0.0, s.off_kw
    f = flow_for(p, q if q_total is None else q_total, t)
    if f > s.flow_max + 1e-9:
        return None
    f = max(f, s.flow_min)
    c = cop_at(p, s, q, f, t_out, rh, irr, wind)
    return f, c, q / c


def mass_nominal(steps: list[Step], m0: float | None) -> list[float | None]:
    """Building-mass temperature at the start of each step along the nominal room path (t_nom, else the
    target), from m0 (None: no mass node). The backward pass needs one value per step: the mass moves with
    a 12 h time constant, so the room path's details barely change it; the forward pass is exact."""
    out, m = [], m0
    for st in steps:
        out.append(m)
        if m is not None:
            m = mass_step(m, st.t_nom if st.t_nom is not None else st.target, st.dt_h)
    return out


class StepPhysics:
    """Per step: the room step's coefficients (room_step is linear in the room and the heat), the COP over heat
    and flow (bilinear between points of the table / model), the heat limits."""
    def __init__(self, p: Params, s: Settings, A: float, st: Step, tm: float | None, cop_memo: dict | None = None):
        hr = local_hour(st.ts + st.dt_h * 1800)       # the internal gains' daily profile, mid-step
        qo = st.q_other                               # the Other heat sources' heat: straight into the room
        g0 = room_step(p, 0.0, qo, st.t_out, st.wind, st.irr, st.dt_h, st.irr_slow, tm, hr)
        self.a = room_step(p, 1.0, qo, st.t_out, st.wind, st.irr, st.dt_h, st.irr_slow, tm, hr) - g0
        self.b = room_step(p, 0.0, 1.0 + qo, st.t_out, st.wind, st.irr, st.dt_h, st.irr_slow, tm, hr) - g0
        self.c = g0
        self.st = st
        self.src_eur = src_eur_kwh(s, st) if s.hybrid else 0.0   # € per kWh of second-source heat
        k_off = 1.0 - math.exp(-st.dt_h / OFF_DROP_TAU_H)
        k_on = 1.0 - math.exp(-st.dt_h / OFF_DROP_RECOVER_H)
        self.d_off = lambda d: d + (-A - d) * k_off
        self.d_on = lambda d: d - d * k_on
        hi_q = qmax_step(p, s, st)
        self.qhi = max(0.0, hi_q)
        self.qlo = min(qmin_at(p, unit_air(st), None, st.rh, st.t_reading), self.qhi)
        self.qs = [self.qlo + (self.qhi - self.qlo) * k / (COP_Q_POINTS - 1) for k in range(COP_Q_POINTS)] \
            if self.qhi > self.qlo + 1e-6 else [self.qlo, self.qlo + 1e-3]
        self.f0 = COP_FLOW_LO
        self.fs = [self.f0 + k for k in range(int(s.flow_max - COP_FLOW_LO) + 3)]
        # the COP table depends only on these (p and s fixed for one plan): computed once per plan for the backward
        # pass, the forward pass and optimise()'s first plan
        key = (self.qlo, self.qhi, unit_air(st), st.rh, st.irr, st.wind)
        cop = None if cop_memo is None else cop_memo.get(key)
        if cop is None:
            cop = [[cop_at(p, s, q, f, unit_air(st), st.rh, st.irr, st.wind) for f in self.fs] for q in self.qs]
            if cop_memo is not None:
                cop_memo[key] = cop
        self.cop = cop
        self._q0, self._qspan, self._nq = self.qs[0], self.qs[-1] - self.qs[0], len(self.qs)
        self._nf = len(self.fs)
        self.w_lo, self.w_hi = soft_widths(st)

    def cop_at(self, q: float, f: float) -> float:
        nq = self._nq
        y = (q - self._q0) / self._qspan * (nq - 1)
        y = 0.0 if y < 0 else (nq - 1.0 if y > nq - 1 else y)
        iq = int(y)
        if iq > nq - 2:
            iq = nq - 2
        fq = y - iq
        z = f - self.f0
        nf = self._nf
        z = 0.0 if z < 0 else (nf - 1.0 if z > nf - 1 else z)
        jf = int(z)
        if jf > nf - 2:
            jf = nf - 2
        ff = z - jf
        c0, c1 = self.cop[iq], self.cop[iq + 1]
        return ((c0[jf] * (1 - ff) + c0[jf + 1] * ff) * (1 - fq) + (c1[jf] * (1 - ff) + c1[jf + 1] * ff) * fq)


def rise_function(p: Params):
    """house_model.water_rise for one plan, its table's heats bound once (the same arithmetic, without the key
    function bisect would call on every comparison)."""
    t, res = p.loop_dt, p.water_resistance
    if not t:
        return (lambda q: res * q if q > 0 else 0.0) if res else (lambda q: 0.0)
    keys = [r[0] for r in t]
    (qa, da), (qz, dz) = t[0], t[-1]
    bl = bisect.bisect_left

    def rise(q: float) -> float:
        if q <= 0:
            return 0.0
        if q <= qa:
            return (0.5 * da * q / qa if qa > 0 else 0.5 * da) + res * q
        if q >= qz:
            return 0.5 * dz * q / qz + res * q
        i = bl(keys, q)
        (q0, d0), (q1, d1) = t[i - 1], t[i]
        return 0.5 * (d0 + (d1 - d0) * (q - q0) / (q1 - q0)) + res * q
    return rise
