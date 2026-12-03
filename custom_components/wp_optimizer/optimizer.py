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

from dataclasses import dataclass, field, replace
import math

from . import hp_tables
from .config import CFG, setting_default
from .model import Params, cop, drop_step, flow_for, hz_at, mass_step, qmax, qmin_at, room_step, sun_kw, table_cop

_P = CFG["plan"]
GRID_STEP = _P["grid_step"]          # K
TIE_BREAK = _P["tie_break"]          # €/kWh heat, makes equal-cost plans unique (prefers less heat)
TERMINAL_HOURS = _P["terminal_hours"]  # end-of-horizon shortfall is weighted as this many hours
CALM_STEPS = _P["calm_steps"]        # calm plan: average the heat over blocks of up to this many steps (2 h at 15 min) ...
CALM_PRICE = _P["calm_price"]        # ... while all of them are on and their prices differ less than this (€/kWh) ...
CALM_EUR = _P["calm_eur"]            # ... when that costs at most this much more over the horizon
GRID_BELOW = _P["grid_below_k"]      # K: the grid reaches this far below the lowest (hard) minimum ...
GRID_ABOVE = _P["grid_above_k"]      # ... this far above the highest maximum ...
GRID_START = _P["grid_start_k"]      # ... and at least this far around the start temperature
BASELINE_BACKOFF = _P["baseline_backoff_kw"]  # kW: the thermostat comparison backs off in these steps
OFF_KW = CFG["heat_pump"]["off_kw"]  # kW drawn in heating mode with the compressor off (water pump)
OFF_KW_STOPPED = CFG["heat_pump"]["off_kw_stopped"]  # kW with the heat pump switched off in off steps (pump stopped)
BOILER_LEVELS = CFG["hybrid"]["boiler_levels"]
DROP_LEVELS = CFG["plan"]["drop_levels"]          # levels of the drop after the heat stops (0 … −off_drop) in the plan      # output levels of a modulating boiler between its minimum and maximum


def _calm(steps: list, qs: list[float]) -> list[float]:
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
    # the coordinator fills these from the setting entities: the defaults are theirs (min_on / min_off at 15-min steps)
    below_min_penalty: float = float(setting_default("below_min_penalty"))  # €/K·h: the slope at and beyond the hard limits
    terminal_below: float = float(setting_default("terminal_below"))  # K below reference allowed at horizon end
    flow_min: float = float(setting_default("flow_min"))
    flow_max: float = float(setting_default("flow_max"))
    min_on_steps: int = 2
    min_off_steps: int = 1
    start_penalty: float = float(setting_default("start_penalty"))   # €
    levels: int = int(setting_default("levels"))
    table: dict | None = None        # service-manual capacity table (hp_tables), or None
    capacity_learned: bool = False   # steps carry a learned Q_max: the table does not limit the output
    cop_from_table: bool = False     # COP from the table × learned low-load factor instead of the fitted model
    ramp: list | None = None         # [(heat fraction, electricity fraction)] per step after a start
    lowload: bool = bool(setting_default("lowload"))  # low-load mode: Q_min at minimum frequency (soft-start target)
    minload_margin: float = float(setting_default("minload_margin"))  # kW above Q_min still counted as minimum load (block averages land there)
    off_kw: float = OFF_KW           # kW in an off step: the water pump running, or the unit idle when it is switched off
    # hybrid: a gas boiler as a second heat source (off: the heat pump alone, as before)
    hybrid: bool = False
    hybrid_parallel: bool = False    # both may run at the same time (else one at a time)
    boiler_modulating: bool = True   # the boiler takes a water temperature / output (else on/off at its maximum)
    gas_eur_kwh: float = 0.0         # € per kWh of heat from the boiler: gas price / (kWh per m³ × efficiency)
    gas_kwh_m3: float = 9.77         # kWh per m³ (for the m³ in the plan)
    boiler_eff: float = 0.9
    boiler_min_kw: float = 4.0
    boiler_max_kw: float = 20.0
    boiler_flow_max: float = 60.0    # °C: the highest water temperature the boiler is asked for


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
    rh: float | None = None          # outdoor relative humidity (%), None: not known (COP at the dry temperature)
    t_nom: float | None = None       # nominal room temperature (the previous plan's) for the building mass in the
                                     # backward pass; None: the target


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
    gas_cost: float = 0.0            # € of the boiler's gas (included in cost)
    gas_m3: float = 0.0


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
    """Whether this planned output needs the alternative outdoor sensor (more than the learned output without it;
    None: no learned capacity). For the plan and its display; the steering judges the wanted frequency against
    the frequency limit live (capacity.alt_need)."""
    if st.qmax_off is None or q <= 0:
        return None if st.qmax_off is None else False
    return q > st.qmax_off + 1e-6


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


def _boiler_levels(s: Settings) -> list[float]:
    """0 (off) and the boiler's outputs: a modulating boiler BOILER_LEVELS between its minimum and maximum, an
    on/off boiler its maximum."""
    if not s.hybrid or s.boiler_max_kw <= 0:
        return [0.0]
    hi, lo = s.boiler_max_kw, min(max(0.0, s.boiler_min_kw), s.boiler_max_kw)
    if not s.boiler_modulating or BOILER_LEVELS <= 1 or hi - lo < 1e-6:
        return [0.0, hi]
    return [0.0] + [lo + (hi - lo) * i / (BOILER_LEVELS - 1) for i in range(BOILER_LEVELS)]


def _combos(p: Params, s: Settings, st: Step) -> list[tuple[float, float]]:
    """(heat pump heat, boiler heat) per step: one at a time unless hybrid_parallel; together only with the heat
    pump at its highest level (the boiler tops up what the heat pump cannot give: a lower heat pump level with
    the boiler would cost more and is not searched, which keeps the plan fast)."""
    qs = _actions(p, s, st)
    out = []
    for q in qs:
        for b in _boiler_levels(s):
            if q > 0 and b > 0 and not (s.hybrid_parallel and q == qs[-1]):
                continue
            out.append((q, b))
    return out


def _is_low(p: Params, s: Settings, st: Step, q: float) -> bool:
    """At (or, after averaging a calm block, just above) the lowest level: the heat pump runs at minimum frequency."""
    a = _actions(p, s, st)
    return s.lowload and q > 0 and len(a) > 1 and q <= a[1] + s.minload_margin + 1e-9


def _cop_at(p: Params, s: Settings, q: float, flow: float, t_out: float, rh: float | None = None,
            irr: float | None = None, wind: float | None = None) -> float:
    """COP for heat q at this flow temperature: the service-manual tables (model.table_cop: the series COP at
    the wet-bulb effective outdoor temperature × the low-output gain) with COP source `table`, else the fitted
    model. The plan and the saving per K both use this, so they agree."""
    if s.table and s.cop_from_table:
        c = table_cop(p, s.table, t_out, rh, flow, q, irr, wind)
        if c:
            return c
    return cop(p, flow, t_out)


def _heat(p: Params, s: Settings, q: float, t: float, t_out: float, rh: float | None = None,
          irr: float | None = None, wind: float | None = None, q_total: float | None = None):
    """(flow, cop, p_el) for heat q at room t, or None if the emitters cannot deliver it. The table
    COP is read at the wet-bulb effective outdoor temperature (model.t_eff); capacity at the real one.
    Off: s.off_kw (the water pump running, or the unit idle when the heat pump is switched off).
    q_total: the emitters' heat when a boiler adds to it in parallel (the water temperature they need)."""
    if q <= 0:
        return t, 0.0, s.off_kw
    f = flow_for(p, q if q_total is None else q_total, t)
    if f > s.flow_max + 1e-9:
        return None
    f = max(f, s.flow_min)
    if s.table and not s.capacity_learned:
        cap = hp_tables.capacity_kw(s.table, t_out, f)
        if cap is None or q > cap + 1e-6:              # beyond the table capacity at this flow
            return None
    c = _cop_at(p, s, q, f, t_out, rh, irr, wind)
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


def optimise(p: Params, s: Settings, steps: list[Step], t0: float, on0: bool, m0: float | None = None,
             b_on0: bool = False, d0: float = 0.0) -> Plan:
    """The plan. m0: the building-mass temperature now (None or mass_coupling 0: one node). The backward pass
    reads the mass along a nominal room path (Step.t_nom: the previous plan's); without one (the first plan)
    a first plan from the target path gives it. Tested: from the target path the exact cost with comfort
    and the horizon end came out a third higher than from a plan's own path; a further pass changed < 2 %."""
    if not p.mass_coupling:
        m0 = None
    if m0 is not None and steps and all(st.t_nom is None for st in steps):
        first = _optimise(p, s, steps, t0, on0, m0, b_on0, d0)
        if first.ok:
            steps = [replace(st, t_nom=row["t_room"] - row.get("drop", 0.0)) for st, row in zip(steps, first.steps)]
    return _optimise(p, s, steps, t0, on0, m0, b_on0, d0)


def _optimise(p: Params, s: Settings, steps: list[Step], t0: float, on0: bool, m0: float | None,
              b_on0: bool = False, d0: float = 0.0) -> Plan:
    """on-states carry the number of steps since the start, so the start-up ramp
    (s.ramp[j] = (heat fraction, electricity fraction) in step j after a start) and the
    minimum on time are both exact. Hybrid: a gas boiler as a second heat source with its own on/off state and
    the same minimum on and off times (b_on0: it runs now); per step the plan picks the heat pump, the boiler,
    both (hybrid_parallel) or neither, over the whole horizon."""
    if not steps:
        return Plan(message="no steps (prices or weather missing)")
    lo = min(st.tmin if st.hmin is None else st.hmin for st in steps) - GRID_BELOW
    hi = max(st.tmax for st in steps) + GRID_ABOVE
    lo, hi = min(lo, t0 - GRID_START), max(hi, t0 + GRID_START)
    G = int(math.ceil((hi - lo) / GRID_STEP)) + 1
    grid = [lo + i * GRID_STEP for i in range(G)]
    ramp = list(s.ramp or [])
    R = len(ramp)
    noff, non = max(1, s.min_off_steps), max(1, s.min_on_steps)
    mon = max(non, R + 1)
    M = noff + mon
    MB = (noff + non) if len(_boiler_levels(s)) > 1 else 1   # boiler states (1: no boiler)
    # the drop of the room reading after the heat stops (model.drop_step): a third state, ND levels 0 … −off_drop,
    # the value interpolated between them; the comfort is judged on the reading (room + drop)
    A = max(0.0, p.off_drop)
    ND = max(2, int(DROP_LEVELS)) if A > 0 else 1
    DL = [-A * j / (ND - 1) for j in range(ND)] if ND > 1 else [0.0]
    NS = M * MB * ND

    def trans(m: int, turn_on: bool):
        if m < noff:                                   # currently off, count m+1
            if turn_on:
                return (noff, True) if m == noff - 1 else (None, False)
            return (min(m + 1, noff - 1), False)
        j = m - noff                                   # on, j steps since start
        if not turn_on:
            return (0, False) if j + 1 >= non else (None, False)
        return (noff + min(j + 1, mon - 1), False)

    def btrans(mb: int, turn_on: bool):
        """The boiler's state: the same minimum off (noff) and on (non) steps as the heat pump, no ramp."""
        if MB == 1:
            return None if turn_on else 0
        if mb < noff:
            if turn_on:
                return noff if mb == noff - 1 else None
            return min(mb + 1, noff - 1)
        j = mb - noff
        if not turn_on:
            return 0 if j + 1 >= non else None
        return noff + min(j + 1, non - 1)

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
    V = [[s.below_min_penalty * max(0.0, ref_end - t) * TERMINAL_HOURS for t in grid] for _ in range(NS)]
    Vs = [None] * (len(steps) + 1)
    Vs[len(steps)] = V
    INF = float("inf")

    mnom = mass_nominal(steps, m0)

    def vat(Vl: list, base: int, d: float, t: float) -> float:
        """The value at state base (heat pump × boiler), drop d (interpolated between the levels) and room t."""
        if ND == 1:
            return interp(Vl[base], t)
        x = min(ND - 1.0, max(0.0, -d / A * (ND - 1)))
        j = min(ND - 2, int(x))
        f = x - j
        return interp(Vl[base * ND + j], t) * (1 - f) + interp(Vl[base * ND + j + 1], t) * f

    def stage_point(st: Step, q: float, r: int, t: float, tm: float | None, b: float = 0.0):
        """(stage cost without start penalty, next temperature, heat pump heat delivered, (flow, cop, pel_eff),
        boiler water temperature or None)."""
        hf, ef = factors(r) if q > 0 else (1.0, 1.0)
        qe = q * hf
        h = _heat(p, s, q, t, st.t_out, st.rh, st.irr, st.wind, q_total=(qe + b) if b > 0 else None)
        if h is None:
            return None
        bflow = None
        if b > 0:
            bflow = max(s.flow_min, flow_for(p, qe + b, t))
            if bflow > s.boiler_flow_max + 1e-9:
                return None
        pe = h[2] * ef
        t2 = room_step(p, t, qe + b, st.t_out, st.wind, st.irr, st.dt_h, st.irr_slow, tm)
        cost = st.price * pe * st.dt_h + s.gas_eur_kwh * b * st.dt_h
        return cost, t2, qe, (h[0], h[1], pe), bflow, qe + b

    def dnext(d: float, q: float, b: float, st: Step) -> float:
        return drop_step(d, q <= 0 and b <= 0, p, st.dt_h) if ND > 1 else 0.0

    # backward pass
    for k in range(len(steps) - 1, -1, -1):
        st, Vn = steps[k], Vs[k + 1]
        stage = {}                                     # (q, r, b) -> (energy costs, next temps, heat)
        for q, b in _combos(p, s, st):
            for r in (range(R + 1) if q > 0 else [R]):
                costs, nxt, heat = [], [], 0.0
                for t in grid:
                    sp = stage_point(st, q, r, t, mnom[k], b)
                    costs.append(INF if sp is None else sp[0])
                    nxt.append(t if sp is None else sp[1])
                    if sp is not None:
                        heat = sp[5]
                stage[(q, r, b)] = (costs, nxt, heat)
        Vk = [None] * NS
        for m in range(M):
            for mb in range(MB):
                for j in range(ND):
                    row = [INF] * G
                    for (q, r, b), (costs, nxt, heat) in stage.items():
                        m2, start = trans(m, q > 0)
                        if m2 is None or (q > 0 and ridx(m2) != r):
                            continue
                        mb2 = btrans(mb, b > 0)
                        if mb2 is None:
                            continue
                        d2 = dnext(DL[j], q, b, st)
                        extra = s.start_penalty if start else 0.0
                        base2 = m2 * MB + mb2
                        for i in range(G):
                            c = costs[i]
                            if c == INF:
                                continue
                            v = c + _comfort(s, st, nxt[i] + d2, heat) + extra + vat(Vn, base2, d2, nxt[i])
                            if v < row[i]:
                                row[i] = v
                    Vk[(m * MB + mb) * ND + j] = row
        Vs[k] = Vk

    def b_start() -> int:
        return 0 if MB == 1 else ((noff + non - 1) if b_on0 else (noff - 1))

    # forward pass at the actual temperature (one-step lookahead on V): the heat per step
    d_start = min(0.0, d0) if ND > 1 else 0.0
    t, m, mb, tm, d = t0 - d_start, (noff + mon - 1) if on0 else (noff - 1), b_start(), m0, d_start
    qs = []
    for k, st in enumerate(steps):
        best = None
        for q, b in _combos(p, s, st):
            m2, start = trans(m, q > 0)
            if m2 is None:
                continue
            mb2 = btrans(mb, b > 0)
            if mb2 is None:
                continue
            sp = stage_point(st, q, ridx(m2), t, tm, b)
            if sp is None:
                continue
            d2 = dnext(d, q, b, st)
            v = (sp[0] + _comfort(s, st, sp[1] + d2, sp[5]) + (s.start_penalty if start else 0.0)
                 + vat(Vs[k + 1], m2 * MB + mb2, d2, sp[1]))
            if best is None or v < best[0]:
                best = (v, (q, b), m2, mb2, sp[1], d2)
        if best is None:
            return Plan(message=f"no feasible action at step {k}")
        qs.append(best[1])
        t, m, mb, d = best[4], best[2], best[3], best[5]
        tm = None if tm is None else mass_step(tm, t, st.dt_h)

    def run(qb: list[tuple[float, float]]):
        """(total cost incl. comfort and the end-of-horizon value, rows) of a heat sequence, None if infeasible."""
        t, m, mb, total, rows, tm, d = t0 - d_start, (noff + mon - 1) if on0 else (noff - 1), b_start(), 0.0, [], m0, d_start
        for st, (q, b) in zip(steps, qb):
            m2, start = trans(m, q > 0)
            mb2 = btrans(mb, b > 0)
            sp = None if m2 is None or mb2 is None else stage_point(st, q, ridx(m2), t, tm, b)
            if sp is None:
                return None
            d2 = dnext(d, q, b, st)
            total += sp[0] + _comfort(s, st, sp[1] + d2, sp[5]) + (s.start_penalty if start else 0.0)
            tm2 = None if tm is None else mass_step(tm, sp[1], st.dt_h)
            rows.append((st, q, b, m2, start, sp, tm2, d2))
            t, m, mb, tm, d = sp[1], m2, mb2, tm2, d2
        return total + vat(Vs[len(steps)], m * MB + mb, d, t), rows

    best = run(qs)
    bs = [b for _, b in qs]
    calm = run(list(zip(_calm(steps, [q for q, _ in qs]), bs)))
    if calm is not None and calm[0] <= best[0] + CALM_EUR:
        best = calm

    plan = Plan(ok=True, message="ok")
    for st, q, b, m2, start, (_, t2, qe, (f, c, pel), bflow, _h), tm2, d2 in best[1]:
        el = st.price * pel * st.dt_h
        gas = s.gas_eur_kwh * b * st.dt_h
        m3 = b * st.dt_h / (s.gas_kwh_m3 * s.boiler_eff) if b > 0 and s.gas_kwh_m3 > 0 and s.boiler_eff > 0 else 0.0
        r = ridx(m2)
        row = {
            "ts": st.ts, "t_room": round(t2 + d2, 2), "drop": round(d2, 3), "tmin": st.tmin, "target": st.target, "tmax": st.tmax,
            "hmin": st.hmin, "hmax": st.hmax,
            "q": round(qe, 2), "q_set": round(q, 2), "flow": round(f, 1) if q > 0 else None,
            "mode": "off" if q <= 0 else ("low" if _is_low(p, s, st, q) else "normal"),
            "cop": round(qe / pel, 2) if q > 0 and pel > 0 else None, "start_ramp": q > 0 and r < R,
            "p_el": round(pel, 3), "price": round(st.price, 4), "price_est": st.price_est, "cost": round(el + gas, 4), "t_out": round(st.t_out, 1), "irr": round(st.irr), "wind": round(st.wind, 1),
            "hz": round(hz_at(p, q, st.t_out)) if q > 0 else 0,
            "rh": None if st.rh is None else round(st.rh),
            "t_mass": None if tm2 is None else round(tm2, 2),
            "alt_sensor": alt_needed(s, st, q),
            "q_max": round(qmax_step(p, s, st), 2), "q_max_off": None if st.qmax_off is None else round(st.qmax_off, 2),
        }
        if s.hybrid:
            row.update({"q_boiler": round(b, 2), "boiler_flow": None if bflow is None else round(bflow, 1),
                        "gas_m3": round(m3, 4), "gas_cost": round(gas, 4),
                        "source": "both" if q > 0 and b > 0 else "heat pump" if q > 0 else "boiler" if b > 0 else "off"})
        plan.steps.append(row)
        plan.cost += el + gas
        plan.gas_cost += gas
        plan.gas_m3 += m3
        plan.energy_heat += (qe + b) * st.dt_h
        plan.energy_el += pel * st.dt_h
        plan.starts += 1 if start else 0
        plan.comfort_kh_below += max(0.0, st.target - (t2 + d2)) * st.dt_h

    plan.baseline_cost = baseline(p, s, steps, t0, m0)
    return plan


def baseline(p: Params, s: Settings, steps: list[Step], t0: float, m0: float | None = None) -> float:
    """Cost of a plain thermostat holding the target (same models and prices)."""
    t, cost, tm = t0, 0.0, (m0 if p.mass_coupling else None)
    for st in steps:
        h = p.heat_loss + p.heat_loss_wind * st.wind
        mass = 0.0 if tm is None else p.mass_coupling * (tm - t)
        need = p.thermal_mass * (st.target - t) / st.dt_h - (h * (st.t_out - t) + sun_kw(p, st.irr, st.irr_slow)
                                                             + p.internal_gain + mass)
        q = min(st.qmax_off if st.qmax_off is not None else qmax_step(p, s, st), max(0.0, need))   # thermostat: no alternative sensor
        qmn = qmin_at(p, st.t_out)
        if 0 < q < qmn:
            q = qmn if t < st.target else 0.0
        r = _heat(p, s, q, t, st.t_out, st.rh, st.irr, st.wind)
        while r is None and q > 0:                     # emitters limit: back off
            q = max(0.0, q - BASELINE_BACKOFF)
            r = _heat(p, s, q, t, st.t_out, st.rh, st.irr, st.wind)
        cost += st.price * r[2] * st.dt_h
        t = room_step(p, t, q, st.t_out, st.wind, st.irr, st.dt_h, st.irr_slow, tm)
        tm = None if tm is None else mass_step(tm, t, st.dt_h)
    return cost


def saving_per_k_day(p: Params, s: Settings, t_out: float, target: float, price: float, rh: float | None = None,
                     irr: float | None = None, wind: float | None = None) -> float:
    """What lowering the room 1 K for a day saves (€), at these conditions."""
    q = p.heat_loss * max(0.0, target - t_out)
    f = flow_for(p, max(q, qmin_at(p, t_out)), target)
    f = max(s.flow_min, min(s.flow_max, f))
    c = _cop_at(p, s, max(q, qmin_at(p, t_out)), f, t_out, rh, irr, wind)
    return p.heat_loss * 24.0 / c * price
