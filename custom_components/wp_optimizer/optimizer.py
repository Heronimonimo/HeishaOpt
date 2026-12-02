"""Heating schedule optimiser: dynamic programming over a room-temperature grid.

State  : room temperature (grid) × compressor mode (on/off with run-length counter
         for minimum on/off times).
Action : heat output per step: 0 or one of `levels` values between Q_min and Q_max.
Cost   : price · P_el · dt  +  comfort penalty  +  start penalty. Comfort: free inside the soft
         band; between a soft and a hard edge the penalty grows quadratically to its full slope
         (below_min_penalty) at the hard edge, and linearly beyond it (soft, always solvable).
Pure Python; ~1 s for 144 steps.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from . import hp_tables
from .defrost import rate_per_h
from .model import Params, cop, flow_for, hz_at, part_load, qmax, qmin_at, room_step, sun_kw

GRID_STEP = 0.05     # K
TIE_BREAK = 1e-4     # €/kWh heat, makes equal-cost plans unique (prefers less heat)
TERMINAL_HOURS = 6   # end-of-horizon shortfall is weighted as this many hours
CALM_STEPS = 8       # calm plan: average the heat over blocks of up to this many steps (2 h at 15 min) ...
CALM_PRICE = 0.03    # ... while all of them are on and their prices differ less than this (€/kWh) ...
CALM_EUR = 0.005     # ... when that costs at most this much more over the horizon


def _calm(p: Params, steps: list, qs: list[float]) -> list[float]:
    """The heat per step averaged over blocks of equal-ish price. With fixed heat levels the plan
    alternates between neighbouring levels to deliver an average in between (e.g. 2.74/3.19/3.64 kW,
    a new water target every 15 min); a steady in-between output delivers the same heat."""
    out, i = list(qs), 0
    while i < len(qs):
        j = i
        while j < len(qs) and j - i < CALM_STEPS and qs[j] > 0 and \
                max(st.price for st in steps[i:j + 1]) - min(st.price for st in steps[i:j + 1]) < CALM_PRICE:
            j += 1
        if j - i > 1:
            heat = sum(q * st.dt_h for q, st in zip(qs[i:j], steps[i:j])) / sum(st.dt_h for st in steps[i:j])
            for k in range(i, j):
                out[k] = max(heat, min(qs[i:j]))
        i = max(j, i + 1)
    return out


@dataclass
class Settings:
    below_min_penalty: float = 5.0   # €/K·h: the slope at and beyond the hard limits
    terminal_below: float = 0.0      # K below reference allowed at horizon end
    flow_min: float = 22.0
    flow_max: float = 40.0
    min_on_steps: int = 2
    min_off_steps: int = 1
    start_penalty: float = 0.05      # €
    levels: int = 8
    table: dict | None = None        # service-manual capacity table (hp_tables), or None
    capacity_learned: bool = False   # steps carry a learned Q_max: the table does not limit the output
    alt_above_kw: float | None = None  # alternative outdoor sensor on at or above this planned output
    cop_from_table: bool = False     # COP from the table × learned low-load factor instead of the fitted model
    ramp: list | None = None         # [(heat fraction, electricity fraction)] per step after a start
    lowload: bool = True             # low-load mode: Q_min at minimum frequency (soft-start target)
    minload_margin: float = 0.2      # kW above Q_min still counted as minimum load (block averages land there)
    defrost: dict | None = None      # learned defrost model (defrost.fit_defrost), or None


@dataclass
class Step:
    ts: float                        # unix seconds, start of step
    dt_h: float
    price: float                     # €/kWh, all-in
    t_out: float
    wind: float
    irr: float
    tmin: float
    target: float
    tmax: float
    hmin: float | None = None        # hard limits (None: the soft edge itself, no soft zone)
    hmax: float | None = None
    irr_slow: float | None = None    # 3 h smoothed irradiance (None: steady state, = irr)
    qmax: float | None = None        # learned max output allowed in this step (with the alternative sensor if any)
    qmax_off: float | None = None    # learned max output without the alternative sensor
    price_est: bool = False          # price from a forecast, not yet published
    rh: float | None = None          # outdoor relative humidity (%), None: not known (defrost rate without it)


@dataclass
class Plan:
    ok: bool = False
    message: str = ""
    steps: list = field(default_factory=list)
    cost: float = 0.0
    baseline_cost: float = 0.0
    energy_heat: float = 0.0
    energy_el: float = 0.0
    starts: int = 0
    comfort_kh_below: float = 0.0    # K·h below target


def _soft(d: float, w: float) -> float:
    """Penalty shape (in K) at d beyond a soft edge with a soft zone w wide: 0 inside, quadratic
    through the zone (slope 0 → 1), then linear with slope 1. Smooth, so a reading a few hundredths
    past the soft edge costs almost nothing and the correction is spread out instead of a burst."""
    if d <= 0:
        return 0.0
    if w <= 1e-6:
        return d
    return d * d / (2 * w) if d <= w else d - w / 2


def _comfort(s: Settings, st: Step, t: float, q: float) -> float:
    w_lo = max(0.0, st.tmin - st.hmin) if st.hmin is not None else 0.0
    w_hi = max(0.0, st.hmax - st.tmax) if st.hmax is not None else 0.0
    pen = _soft(st.tmin - t, w_lo) + _soft(t - st.tmax, w_hi)
    return s.below_min_penalty * pen * st.dt_h + TIE_BREAK * q * st.dt_h


def qmax_step(p: Params, s: Settings, st: Step) -> float:
    """Highest heat output in this step: learned (carried by the step) when known, else qmax_at."""
    return st.qmax if st.qmax is not None else qmax_at(p, s, st.t_out)


def alt_needed(s: Settings, st: Step, q: float) -> bool | None:
    """Whether the alternative outdoor sensor should be on for this planned output (None: no advice)."""
    if st.qmax_off is None or q <= 0:
        return None if st.qmax_off is None else False
    return q > st.qmax_off + 1e-6 or (s.alt_above_kw is not None and q >= s.alt_above_kw - 1e-6)


def qmax_at(p: Params, s: Settings, t_out: float) -> float:
    """Highest heat output from the capacity table when known, else the linear settings."""
    if s.table:
        return max(0.0, hp_tables.max_capacity_kw(s.table, t_out, s.flow_max))
    return qmax(p, t_out)


def _actions(p: Params, s: Settings, st: Step) -> list[float]:
    """0 (off), Q_min (the low-load mode when enabled) and levels up to Q_max."""
    hi = qmax_step(p, s, st)
    if hi <= 0:
        return [0.0]
    lo = min(qmin_at(p, st.t_out), hi)
    n = max(1, s.levels)
    return [0.0] + ([lo] if n == 1 else [lo + (hi - lo) * i / (n - 1) for i in range(n)])


def _is_low(p: Params, s: Settings, st: Step, q: float) -> bool:
    """At (or, after averaging a calm block, just above) the lowest level: the heat pump runs at minimum frequency."""
    a = _actions(p, s, st)
    return s.lowload and q > 0 and len(a) > 1 and q <= a[1] + s.minload_margin + 1e-9


def _heat(p: Params, s: Settings, q: float, t: float, t_out: float):
    """(flow, cop, p_el) for heat q at room t, or None if the emitters cannot deliver it."""
    if q <= 0:
        return t, 0.0, 0.0
    f = flow_for(p, q, t)
    if f > s.flow_max + 1e-9:
        return None
    f = max(f, s.flow_min)
    c = None
    if s.table:
        if not s.capacity_learned:
            cap = hp_tables.capacity_kw(s.table, t_out, f)
            if cap is None or q > cap + 1e-6:          # beyond the table capacity at this flow
                return None
        if s.cop_from_table:
            c = hp_tables.cop(s.table, t_out, f)
            c = c * part_load(p, q, t_out) if c else None
    if c is None:
        c = cop(p, f, t_out)
    return f, c, q / c


def optimise(p: Params, s: Settings, steps: list[Step], t0: float, on0: bool) -> Plan:
    """on-states carry the number of steps since the start, so the start-up ramp
    (s.ramp[j] = (heat fraction, electricity fraction) in step j after a start) and the
    minimum on time are both exact."""
    if not steps:
        return Plan(message="no steps (prices or weather missing)")
    lo = min(st.tmin if st.hmin is None else st.hmin for st in steps) - 1.5
    hi = max(st.tmax for st in steps) + 1.0
    lo, hi = min(lo, t0 - 0.5), max(hi, t0 + 0.5)
    G = int(math.ceil((hi - lo) / GRID_STEP)) + 1
    grid = [lo + i * GRID_STEP for i in range(G)]
    ramp = list(s.ramp or [])
    R = len(ramp)
    noff, non = max(1, s.min_off_steps), max(1, s.min_on_steps)
    mon = max(non, R + 1)
    M = noff + mon

    def trans(m: int, turn_on: bool):
        if m < noff:                                   # currently off, count m+1
            if turn_on:
                return (noff, True) if m == noff - 1 else (None, False)
            return (min(m + 1, noff - 1), False)
        j = m - noff                                   # on, j steps since start
        if not turn_on:
            return (0, False) if j + 1 >= non else (None, False)
        return (noff + min(j + 1, mon - 1), False)

    def ridx(m2: int) -> int:                          # ramp index of the step being taken
        return min(m2 - noff, R) if m2 >= noff else R

    def factors(r: int):
        return ramp[r] if r < R else (1.0, 1.0)

    def interp(V: list[float], t: float) -> float:
        x = (t - lo) / GRID_STEP
        if x <= 0:
            return V[0] + (0 - x) * GRID_STEP * s.below_min_penalty * TERMINAL_HOURS
        if x >= G - 1:
            return V[-1]
        i = int(x)
        f = x - i
        return V[i] * (1 - f) + V[i + 1] * f

    last = steps[-1]
    ref_end = last.target - s.terminal_below
    V = [[s.below_min_penalty * max(0.0, ref_end - t) * TERMINAL_HOURS for t in grid] for _ in range(M)]
    Vs = [None] * (len(steps) + 1)
    Vs[len(steps)] = V
    INF = float("inf")

    def stage_point(st: Step, q: float, r: int, t: float):
        """(stage cost without start penalty, next temperature, delivered heat, (flow, cop, pel_eff))."""
        h = _heat(p, s, q, t, st.t_out)
        if h is None:
            return None
        hf, ef = factors(r) if q > 0 else (1.0, 1.0)
        qe, pe = q * hf, h[2] * ef
        if s.defrost and q > 0:                        # expected defrosts in this step at this load
            n = rate_per_h(s.defrost, st.t_out, q, st.rh) * st.dt_h
            lost = min(1.0, n * s.defrost["dur_min"] / 60 / st.dt_h)
            qe = qe * (1 - lost) + n * (s.defrost["heat_kwh"] - s.defrost.get("recovery_kwh", 0.0)) / st.dt_h
            pe = pe * (1 - lost) + n * s.defrost["el_kwh"] / st.dt_h
        t2 = room_step(p, t, qe, st.t_out, st.wind, st.irr, st.dt_h, st.irr_slow)
        return st.price * pe * st.dt_h + _comfort(s, st, t2, qe), t2, qe, (h[0], h[1], pe)

    # backward pass
    for k in range(len(steps) - 1, -1, -1):
        st, Vn = steps[k], Vs[k + 1]
        stage = {}                                     # (q, r) -> (costs, next temps)
        for q in _actions(p, s, st):
            for r in (range(R + 1) if q > 0 else [R]):
                costs, nxt = [], []
                for t in grid:
                    sp = stage_point(st, q, r, t)
                    costs.append(INF if sp is None else sp[0])
                    nxt.append(t if sp is None else sp[1])
                stage[(q, r)] = (costs, nxt)
        Vk = []
        for m in range(M):
            row = [INF] * G
            for (q, r), (costs, nxt) in stage.items():
                m2, start = trans(m, q > 0)
                if m2 is None or (q > 0 and ridx(m2) != r):
                    continue
                extra = s.start_penalty if start else 0.0
                V2 = Vn[m2]
                for i in range(G):
                    c = costs[i]
                    if c == INF:
                        continue
                    v = c + extra + interp(V2, nxt[i])
                    if v < row[i]:
                        row[i] = v
            Vk.append(row)
        Vs[k] = Vk

    # forward pass at the actual temperature (one-step lookahead on V): the heat per step
    t, m = t0, (noff + mon - 1) if on0 else (noff - 1)
    qs = []
    for k, st in enumerate(steps):
        best = None
        for q in _actions(p, s, st):
            m2, start = trans(m, q > 0)
            if m2 is None:
                continue
            sp = stage_point(st, q, ridx(m2), t)
            if sp is None:
                continue
            v = sp[0] + (s.start_penalty if start else 0.0) + interp(Vs[k + 1][m2], sp[1])
            if best is None or v < best[0]:
                best = (v, q, m2, sp[1])
        if best is None:
            return Plan(message=f"no feasible action at step {k}")
        qs.append(best[1])
        t, m = best[3], best[2]

    def run(qs: list[float]):
        """(total cost incl. comfort and the end-of-horizon value, rows) of a heat sequence, None if infeasible."""
        t, m, total, rows = t0, (noff + mon - 1) if on0 else (noff - 1), 0.0, []
        for st, q in zip(steps, qs):
            m2, start = trans(m, q > 0)
            sp = None if m2 is None else stage_point(st, q, ridx(m2), t)
            if sp is None:
                return None
            total += sp[0] + (s.start_penalty if start else 0.0)
            rows.append((st, q, m2, start, sp, t))
            t, m = sp[1], m2
        return total + interp(Vs[len(steps)][m], t), rows

    best = run(qs)
    calm = run(_calm(p, steps, qs))
    if calm is not None and calm[0] <= best[0] + CALM_EUR:
        best = calm

    plan = Plan(ok=True, message="ok")
    for st, q, m2, start, (_, t2, qe, (f, c, pel)), t in best[1]:
        el = st.price * pel * st.dt_h
        r = ridx(m2)
        plan.steps.append({
            "ts": st.ts, "t_room": round(t2, 2), "tmin": st.tmin, "target": st.target, "tmax": st.tmax,
            "hmin": st.hmin, "hmax": st.hmax,
            "q": round(qe, 2), "q_set": round(q, 2), "flow": round(f, 1) if q > 0 else None,
            "mode": "off" if q <= 0 else ("low" if _is_low(p, s, st, q) else "normal"),
            "cop": round(qe / pel, 2) if q > 0 and pel > 0 else None, "start_ramp": q > 0 and r < R,
            "p_el": round(pel, 3), "price": round(st.price, 4), "price_est": st.price_est, "cost": round(el, 4), "t_out": round(st.t_out, 1), "irr": round(st.irr), "wind": round(st.wind, 1),
            "hz": round(hz_at(p, q, st.t_out)) if q > 0 else 0,
            "rh": None if st.rh is None else round(st.rh),
            "defrosts_h": round(rate_per_h(s.defrost, st.t_out, q, st.rh), 2) if s.defrost and q > 0 else 0.0,
            "alt_sensor": alt_needed(s, st, q),
            "q_max": round(qmax_step(p, s, st), 2), "q_max_off": None if st.qmax_off is None else round(st.qmax_off, 2),
        })
        plan.cost += el
        plan.energy_heat += qe * st.dt_h
        plan.energy_el += pel * st.dt_h
        plan.starts += 1 if start else 0
        plan.comfort_kh_below += max(0.0, st.target - t2) * st.dt_h

    plan.baseline_cost = baseline(p, s, steps, t0)
    return plan


def baseline(p: Params, s: Settings, steps: list[Step], t0: float) -> float:
    """Cost of a plain thermostat holding the target (same models and prices)."""
    t, cost = t0, 0.0
    for st in steps:
        h = p.heat_loss + p.heat_loss_wind * st.wind
        need = p.thermal_mass * (st.target - t) / st.dt_h - (h * (st.t_out - t) + sun_kw(p, st.irr, st.irr_slow) + p.internal_gain)
        q = min(st.qmax_off if st.qmax_off is not None else qmax_step(p, s, st), max(0.0, need))   # thermostat: no alternative sensor
        qmn = qmin_at(p, st.t_out)
        if 0 < q < qmn:
            q = qmn if t < st.target else 0.0
        r = _heat(p, s, q, t, st.t_out)
        while r is None and q > 0:                     # emitters limit: back off
            q = max(0.0, q - 0.25)
            r = _heat(p, s, q, t, st.t_out)
        cost += st.price * r[2] * st.dt_h
        t = room_step(p, t, q, st.t_out, st.wind, st.irr, st.dt_h, st.irr_slow)
    return cost


def saving_per_k_day(p: Params, s: Settings, t_out: float, target: float, price: float) -> float:
    """What lowering the room 1 K for a day saves (€), at these conditions."""
    q = p.heat_loss * max(0.0, target - t_out)
    f = flow_for(p, max(q, qmin_at(p, t_out)), target)
    f = max(s.flow_min, min(s.flow_max, f))
    c = (hp_tables.cop(s.table, t_out, f) if s.table and s.cop_from_table else None)
    c = c * part_load(p, max(q, qmin_at(p, t_out)), t_out) if c else cop(p, f, t_out)
    return p.heat_loss * 24.0 / c * price
