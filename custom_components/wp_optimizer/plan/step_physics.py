"""One plan step's physics: the heat the heat pump can give, its COP and electricity, the second heat source and the
cost of comfort; StepPhysics holds them for a step, ready for the plan's many look-ups."""
from __future__ import annotations

import bisect
import math

import numpy as np

from ..config import CFG
from ..models.house_model import (OFF_DROP_RECOVER_H, OFF_DROP_TAU_H, QMIN_FLOOR_KW, Params, flow_for, hz_at,
                                  local_hour, mass_step, qmin_at, room_step, unit_air, unit_of, water_rise)
from ..models.physics import cop_line
from ..models.rounding import rnd
from ..models.unit_view import RH_DEFAULT, cop_of, cw   # cw: the heating liquid, kW per (l/min · K)
from .plan_types import Settings, Step

_P = CFG["plan"]
TIE_BREAK = _P["tie_break"]          # €/kWh heat, makes equal-cost plans unique (prefers less heat)
COP_STEPS = _P["cop_steps"]            # ... for this many steps in one lookup
COP_Q_POINTS = _P["cop_q_points"]    # the COP per step between this many heats from minimum load to maximum ...
COP_FLOW_LO = _P["cop_flow_lo"]      # ... and flows from this (°C) in 1 K steps to the highest flow (linear between)
# output levels of a modulating boiler between its minimum and maximum
BOILER_LEVELS = CFG["hybrid"]["boiler_levels"]
NO_TARGET_ROOM_C = _P["no_target_room_c"]           # °C: the room of a step without any room target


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


def conditions(steps: list[Step]) -> tuple[np.ndarray, np.ndarray]:
    """The air at the outdoor unit and its humidity in every step: for one look in the fitted model for all of them."""
    return (np.array([unit_air(st) for st in steps]),
            np.array([RH_DEFAULT if st.rh is None else st.rh for st in steps]))


def qmin_steps(p: Params, steps: list[Step]) -> np.ndarray:
    """The minimum load's heat in every step (qmin_at)."""
    air, rh = conditions(steps)
    readings = [unit_air(st) if st.t_reading is None else st.t_reading for st in steps]
    return np.maximum(QMIN_FLOOR_KW, unit_of(p).qmin(air, None, readings, rh))


def qmin_step(p: Params, st: Step) -> float:
    """The minimum load's heat in this step: carried by the step when known, else qmin_at."""
    return st.qmin if st.qmin is not None else qmin_at(p, unit_air(st), None, st.rh, st.t_reading)


def qmax_step(p: Params, s: Settings, st: Step) -> float:
    """Highest heat output in this step: learned (carried by the step) when known, else qmax_at."""
    return st.qmax if st.qmax is not None else qmax_at(p, s, unit_air(st), st.rh, st.t_reading)


def alt_needed(st: Step, q: float) -> bool | None:
    """Whether this planned output needs the alternative outdoor sensor (more than the learned output without it;
    None: no learned capacity). For the plan and its display; the steering judges the wanted frequency against
    the frequency limit live (capacity.alt_need)."""
    if st.qmax_off is None or q <= 0:
        return None if st.qmax_off is None else False
    return q > st.qmax_off + 1e-6


def qmax_at(p: Params, s: Settings, t_out: float, rh: float | None = None, reading: float | None = None) -> float:
    """Highest heat output: the fitted model's heat at the air t_out (a step's: the air at the unit) at the frequency
    limit for the heat pump's own outdoor reading (None: t_out), at the warmest water allowed."""
    return max(qmin_at(p, t_out, None, rh, reading), unit_of(p).qmax(t_out, s.flow_max, reading, rh))


def warmest_room(st: Step) -> float:
    """The warmest room the plan may aim for in the step (the band's top): the heating water is warmest there."""
    return next((room for room in (st.tmax, st.target, st.tmin) if room is not None), NO_TARGET_ROOM_C)


def power_at_warmest(p: Params, s: Settings, steps: list[Step], heat: np.ndarray) -> np.ndarray:
    """kW of electricity for a heat per step at the warmest room the plan may aim for (the band's top: the water, so
    the electricity, is highest there), as heat_at has it for one; NaN where the emitters cannot deliver that heat."""
    flow = np.array([flow_for(p, q, warmest_room(st)) for q, st in zip(heat.tolist(), steps)])
    power = heat / cop_at(p, s, heat, np.maximum(flow, s.flow_min), *conditions(steps))
    return np.where(flow > s.flow_max + 1e-9, np.nan, power)


def max_rows(p: Params, s: Settings, steps: list[Step]) -> list[dict]:
    """Every step's maximum under the conditions alone (weather, capacity, emitters) and under *Power limit for the
    plan*, as heat, electricity and frequency (for the graphs), at the warmest room the plan may aim for."""
    most = np.array([qmax_step(p, s, st) if st.qmax_cond is None else st.qmax_cond for st in steps])
    limit = np.array([st.q_limit or 0.0 for st in steps])
    air, rh = conditions(steps)
    frequency = hz_at(p, most, air, None, rh).tolist()
    at_most, at_limit = (power_at_warmest(p, s, steps, heat).tolist() for heat in (most, limit))
    rows = []
    for st, q, hz, power, limited in zip(steps, most.tolist(), frequency, at_most, at_limit):
        # the maximum frequency: the unit's limit at the reading it will see (with the alternative sensor its lower
        # reading: a higher step) when the capacity comes from the limit; else the frequency for that heat
        hz = hz if st.hz_lim is None else st.hz_lim
        rows.append({"q_max_cond": rnd(q, "power_kw"), "hz_max": round(hz) if q > 0 else 0,
                     "hz_max_off": None if st.hz_lim_off is None else round(st.hz_lim_off) if q > 0 else 0,
                     "p_el_max": None if math.isnan(power) else rnd(power, "power_kw"),
                     "p_el_limit": None if st.q_limit is None or math.isnan(limited) else rnd(limited, "power_kw")})
    return rows


def heat_ends(p: Params, s: Settings, st: Step) -> list[float]:
    """0 (off), the minimum load and the maximum: the ends of the continuous heat range (for the hybrid
    combinations and the display; the plan searches the heat in between)."""
    hi = qmax_step(p, s, st)
    if hi <= 0:
        return [0.0]
    lo = min(qmin_step(p, st), hi)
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
    return cop_line(t_out, s.src_cop7, s.src_copm7)


def heater_rise(p: Params, s: Settings) -> float:
    """K the backup heater warms the water behind the heat pump's own outlet, at the unit's usual pump flow."""
    lpm = getattr(unit_of(p), "lpm", None)
    return s.boiler_max_kw / (cw() * lpm) if s.source_heater and lpm else 0.0


def src_eur_kwh(s: Settings, st: Step) -> float:
    """€ per kWh of heat from the second heat source in this step: electricity (the step's price ÷ COP) or a fuel."""
    return st.price / src_cop_at(s, st.t_out) if s.source_elec else s.gas_eur_kwh


def is_low(p: Params, s: Settings, st: Step, q: float) -> bool:
    """At (or just above) the minimum load: the heat pump runs at minimum frequency."""
    a = heat_ends(p, s, st)
    return q > 0 and len(a) > 1 and q <= a[1] + s.minload_margin + 1e-9


def pump_choice(p: Params, s: Settings, q, flow, t_out: float, rh: float | None = None) -> tuple | None:
    """(l/min, electricity kW incl. the pump) for heat q at this outlet (numbers, or arrays that broadcast together):
    the pump flow of s.pump_flows with the least heat pump + pump electricity. The radiators need the water's mean
    (flow − outlet_rise); at a higher pump flow the outlet sits closer to it (half the smaller ΔT), so the compressor
    works a little less hard, and the pump uses more. The fitted model gives both (the calibrated pump curve through
    unit.pump_kw). None without pump flows, or a number's electricity."""
    u = unit_of(p)
    if not s.pump_flows or not hasattr(u, "pump_kw"):
        return None
    lpm = np.array(s.pump_flows).reshape(-1, *[1] * np.broadcast(q, flow).ndim)
    mean = flow - np.reshape([water_rise(p, heat) for heat in np.ravel(q)], np.shape(q))
    power = u.by_heat(q, t_out, mean + q / (cw() * np.maximum(0.5, lpm)) / 2.0, rh, lpm)[1]
    best = lpm.ravel()[np.nan_to_num(power, nan=np.inf).argmin(axis=0)]
    power = np.fmin.reduce(power, axis=0)
    if power.ndim:
        return best, power
    return (float(best), float(power)) if power > 0 else None


def cop_at(p: Params, s: Settings, q, flow, t_out: float, rh: float | None = None):
    """COP for heat q at this flow temperature (numbers, or arrays that broadcast together) from the heat pump's
    numbers in use (Params.unit: the fitted model), at the plan's pump flow (pump_choice) when the pump is steered. The
    plan and the saving per K both use this."""
    pc = pump_choice(p, s, q, flow, t_out, rh)
    return unit_of(p).cop(q, t_out, flow, rh) if pc is None else cop_of(q, pc[1])


def heat_at(p: Params, s: Settings, q: float, t: float, t_out: float, rh: float | None = None, *,
            q_total: float | None = None):
    """(flow, cop, p_el) for heat q at room t, or None if the emitters cannot deliver it.
    Off: s.off_kw (the water pump running, or the unit idle when the heat pump is switched off).
    q_total: the emitters' heat when a boiler adds to it in parallel (the water temperature they need)."""
    if q <= 0:
        return t, 0.0, s.off_kw
    f = flow_for(p, q if q_total is None else q_total, t)
    if f > s.flow_max + 1e-9:
        return None
    f = max(f, s.flow_min)
    c = cop_at(p, s, q, f, t_out, rh)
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


def cop_tables(p: Params, s: Settings, steps: list[Step], memo: dict) -> None:
    """Every step's COP table (StepPhysics) into memo, COP_STEPS steps in one lookup: one per step costs the heat pump's
    formula several times as much, all of them together more memory."""
    found = {}
    for st in steps:
        found.setdefault(_cop_key(p, s, st), st)
    found = {key: st for key, st in found.items() if key not in memo and len(_cop_heats(*key[:2])) == COP_Q_POINTS}
    keys, flows = list(found), np.array(_cop_flows(s))
    for i in range(0, len(keys), COP_STEPS):
        some = keys[i:i + COP_STEPS]
        heats = np.array([_cop_heats(*key[:2]) for key in some])
        air, rh = (x[:, None, None] for x in conditions([found[key] for key in some]))
        memo.update(zip(some, cop_at(p, s, heats[:, :, None], flows, air, rh).tolist()))


def _cop_key(p: Params, s: Settings, st: Step) -> tuple:
    """What a step's COP table depends on (p and s are fixed for one plan)."""
    high = max(0.0, qmax_step(p, s, st))
    return min(qmin_step(p, st), high), high, unit_air(st), st.rh


def _cop_heats(low: float, high: float) -> list[float]:
    if high <= low + 1e-6:
        return [low, low + 1e-3]
    return [low + (high - low) * k / (COP_Q_POINTS - 1) for k in range(COP_Q_POINTS)]


def _cop_flows(s: Settings) -> list[float]:
    return [COP_FLOW_LO + k for k in range(int(s.flow_max - COP_FLOW_LO) + 3)]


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
        key = _cop_key(p, s, st)
        self.qlo, self.qhi = key[:2]
        # ... and next to the backup heater
        self.qhi_heater = self.qhi if st.qmax_heater is None else min(self.qhi, max(self.qlo, st.qmax_heater))
        self.qs, self.fs, self.f0 = _cop_heats(self.qlo, self.qhi), _cop_flows(s), COP_FLOW_LO
        # the COP table: computed once per plan for the backward pass, the forward pass and optimise()'s first plan
        # (cop_tables: for all steps together)
        cop = None if cop_memo is None else cop_memo.get(key)
        if cop is None:
            cop = cop_at(p, s, np.array(self.qs)[:, None], np.array(self.fs), unit_air(st), st.rh).tolist()
            if cop_memo is not None:
                cop_memo[key] = cop
        self.cop = cop
        self._q0, self._qspan, self._nq = self.qs[0], self.qs[-1] - self.qs[0], len(self.qs)
        self._nf = len(self.fs)
        self.w_lo, self.w_hi = soft_widths(st)
        # € per K² off the target: as if that much more of the heat the house loses had to be made
        self.comfort = s.comfort_weight * p.heat_loss * st.make_eur * st.dt_h if st.counts else 0.0
        # the heat that goes into the building mass in the step, at its worth: € per K the room is above it. The plan
        # reads the mass along a fixed path, so without this heat out of it looked free and heat into it lost
        self.wall, self.tm = (0.0, 0.0) if tm is None else (st.heat_eur * p.mass_coupling * st.dt_h, tm)

    def most(self, source: float) -> float:
        """The heat pump's highest heat, next to this heat of the second source."""
        return self.qhi_heater if source > 0 else self.qhi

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
    t, res, shift = p.loop_dt, p.water_resistance, p.water_shift
    if not t:
        return (lambda q: shift + res * q if q > 0 else 0.0) if res or shift else (lambda q: 0.0)
    keys = [r[0] for r in t]
    (qa, da), (qz, dz) = t[0], t[-1]
    bl = bisect.bisect_left

    def rise(q: float) -> float:
        if q <= 0:
            return 0.0
        if q <= qa:
            return (0.5 * da * q / qa if qa > 0 else 0.5 * da) + shift + res * q
        if q >= qz:
            return 0.5 * dz * q / qz + shift + res * q
        i = bl(keys, q)
        (q0, d0), (q1, d1) = t[i - 1], t[i]
        return 0.5 * (d0 + (d1 - d0) * (q - q0) / (q1 - q0)) + shift + res * q
    return rise
