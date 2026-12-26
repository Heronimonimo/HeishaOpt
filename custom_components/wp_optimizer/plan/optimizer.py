"""The heating plan: dynamic programming over the room temperature and everything else the plan tells apart (state_space.py).
The backward pass (backward.py) works out the value of every state a plan can get to, from the horizon's end to now; the
forward pass then follows the best choice (options.py) from the actual state. The cost: electricity (and the second heat
source's fuel), the comfort penalty (free inside the soft band; between a soft and a hard edge it grows quadratically to its
full slope, below_min_penalty, and linearly beyond) and a small one per start."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..config import CFG
from ..models.house_model import (Params, flow_for, hz_at, local_hour, mass_step, qmin_at, room_step, sun_kw,
                                  unit_air)
from ..models.rounding import rnd
from .backward import PlanValues
from .options import SEARCH_TOL, make_options, value_at
from .plan_types import Plan, Settings, Step, TankIn
from .reach import Start, start_state
from .state_space import StateSpace, tank_floor_penalty, timers
from .step_physics import (StepPhysics, alt_needed, cop_at, heat_at, is_low, mass_nominal, max_rows, pump_choice,
                           qmax_step, src_cop_at, src_eur_kwh)

_P = CFG["plan"]
STEP_MB = _P["step_mb"]              # MB: the most the values of one step may take (_optimise)
BASELINE_BACKOFF = _P["baseline_backoff_kw"]  # kW: the thermostat comparison backs off in these steps
TOO_MANY = "no plan: the minimum times are too long together, choose shorter ones (heat pump, hot water or second heat source)"


def optimise(p: Params, s: Settings, steps: list[Step], t0: float, on0: bool, m0: float | None = None,
             b_on0: bool = False, d0: float = 0.0, x0: float | None = None, hold_first: bool = False,
             tank: TankIn | None = None, run0: int | None = None) -> Plan:
    """The plan. run0: the whole plan steps the heat pump has been on (on0) or off before the first step, for its
    min on / min off time (#83: a plan that took a run of 15 minutes as done with its min on time of 60 showed off
    while the steering held it on); None: long enough. m0: the building-mass temperature now (None or mass_coupling 0: one node). The backward pass
    reads the mass along a nominal room path (Step.t_nom: the previous plan's); without one (the first plan)
    a first plan from the target path gives it. Tested: from the target path the exact cost with comfort
    and the horizon end came out a third higher than from a plan's own path; a further pass changed < 2 %.
    tank: the hot-water tank (TankIn; None: no tank in the plan, the plan as without one)."""
    if not p.mass_coupling:
        m0 = None
    if tank is not None and len(tank.fall) < len(steps):
        tank = None
    cop_memo: dict = {}                                # the COP tables, shared by both passes of both plans
    if m0 is not None and steps and all(st.t_nom is None for st in steps):
        first = _optimise(p, s, steps, t0, on0, m0, b_on0, d0, x0, hold_first, cop_memo, tank, run0)
        if first.ok:
            steps = [replace(st, t_nom=row["t_room"] - row.get("drop", 0.0)) for st, row in zip(steps, first.steps)]
    return _optimise(p, s, steps, t0, on0, m0, b_on0, d0, x0, hold_first, cop_memo, tank, run0)


def _forward(sp: StateSpace, steps: list[Step], values, options, start: Start, on0: bool, m0: float | None, d0: float,
             hold_first: bool):
    """The forward pass from the actual state: per step the best action. A list of
    (step, q, b, m2, start, t2, qe, flow, cop, pel, bflow, t_mass, drop, water excess, tank), or a message; tank:
    None without a tank, else (a Tank run, the tank after the step, run timer, the run's kW, its share of the step)."""
    p, noff, mon, tk = sp.p, sp.noff, sp.mon, sp.tank
    y = tk.t0 if tk is not None else 0.0
    m, mb, rt, t, x = start
    tm, d = m0, min(0.0, d0) if sp.ND > 1 else 0.0
    rows_out = []
    for k, st in enumerate(steps):
        pr = StepPhysics(p, sp.s, sp.A, st, tm, sp.cop_memo)
        Vn = values.at(k + 1, pr, t, x)
        opts = options(pr, k, m, mb, t, x, d, Vn, SEARCH_TOL / 4, {}, y, rt)
        if k == 0 and hold_first:
            # a plan made during a step that has begun keeps the heat pump on or off in it: a start or stop only on
            # the step's boundary (3 Dec 22:49: a first plan after a restart started a step half over: 4 min run)
            held = [o for o in opts if (o[1] > 0 or bool(o[7] and o[7][0])) == on0]
            opts = held or opts
        if not opts:
            # nothing allowed: within the minimum on time (or a Tank run's minimum) the water would pass its maximum even
            # at minimum load, with small emitters. The heat pump then stops by itself, so the plan may stop there too.
            # (The backward pass values the water only up to its highest node, so it cannot always steer clear of it.)
            opts = options(pr, k, noff + mon - 1, mb, t, x, d, Vn, SEARCH_TOL / 4, {}, y, 0)
        if not opts:
            return f"no feasible action at step {k}"
        v, q, b, m2, mb2, start, spk, tko = min(opts, key=lambda o: o[0])
        cost, com, t2, x2, d2, (f, c, pel), bflow, qe = spk
        tm2 = None if tm is None else mass_step(tm, t2, st.dt_h)
        rows_out.append((st, q, b, m2, start, t2, qe, f, c, pel, bflow, tm2, d2, x2, tko))
        t, x, m, mb, tm, d = t2, x2, m2, mb2, tm2, d2
        if tko is not None:
            y, rt = tko[1], tko[2]
    return rows_out


def _plan_from(p: Params, s: Settings, sp: StateSpace, rows_out: list) -> Plan:
    """The Plan from the forward pass: one row per plan step and the totals."""
    _, _, ridx, _ = timers(sp)
    R = sp.R

    plan = Plan(ok=True, message="ok")
    tk, was_run = sp.tank, False
    for k, (st, q, b, m2, start, t2, qe, f, c, pel, bflow, tm2, d2, x2, tko) in enumerate(rows_out):
        el = st.price * pel * st.dt_h
        gas = src_eur_kwh(s, st) * b * st.dt_h if s.hybrid else 0.0     # the second heat source's cost (fuel or electricity)
        m3 = (b * st.dt_h / (s.gas_kwh_m3 * s.boiler_eff) if b > 0 and not s.source_elec and s.gas_kwh_m3 > 0
              and s.boiler_eff > 0 else 0.0)                               # fuel units (m³, kg)
        src_el = b * st.dt_h / src_cop_at(s, st.t_out) if b > 0 and s.source_elec else 0.0   # kWh electricity
        r = ridx(m2)
        row = {
            "ts": st.ts, "t_room": rnd(t2 + d2, "temperature"), "drop": rnd(d2, "temperature"), "tmin": st.tmin, "target": st.target, "tmax": st.tmax,
            "hmin": st.hmin, "hmax": st.hmax,
            "q": rnd(qe, "power_kw"), "q_set": rnd(q, "power_kw"), "flow": rnd(f, "temperature") if q > 0 and f is not None else None,
            "water": rnd(t2 + x2 + p.water_resistance * qe, "temperature"),
            "mode": "off" if q <= 0 else ("low" if is_low(p, s, st, q) else "normal"),
            "cop": rnd(qe / pel, "cop") if q > 0 and pel > 0 else None, "start_ramp": q > 0 and r < R,
            "p_el": rnd(pel, "power_kw"), "price": rnd(st.price, "price"), "price_est": st.price_est, "cost": rnd(el + gas, "money"), "t_out": rnd(st.t_out, "temperature"),
            "t_air_unit": None if st.t_air_unit is None else rnd(st.t_air_unit, "temperature"),
            "t_reading": None if st.t_reading is None else rnd(st.t_reading, "temperature"),
            "t_reading_alt": None if st.t_reading_alt is None else rnd(st.t_reading_alt, "temperature"), "irr": round(st.irr), "wind": rnd(st.wind, "wind"),
            "hz": round(hz_at(p, q, unit_air(st), f, st.rh)) if q > 0 else 0,
            "rh": None if st.rh is None else round(st.rh),
            "t_mass": None if tm2 is None else rnd(tm2, "temperature"),
            "alt_sensor": alt_needed(s, st, q),
            "pump_lpm_plan": rnd((pump_choice(p, s, q, f, unit_air(st), st.rh, st.irr, st.wind) or (None,))[0], "flow_lpm")
                             if q > 0 and f is not None else None,
            "q_max": rnd(qmax_step(p, s, st), "power_kw"), "q_max_off": None if st.qmax_off is None else rnd(st.qmax_off, "power_kw"),
            "q_limit": None if st.q_limit is None else rnd(st.q_limit, "power_kw"),
            "p_limit": None if st.p_limit is None else rnd(st.p_limit, "power_kw"),
            "limit_by": list(st.limit_by) or None,
            "q_other": rnd(st.q_other, "power_kw") if st.q_other else 0.0,
            "hz_limit": None if st.q_limit is None else (round(hz_at(p, st.q_limit, unit_air(st), f, st.rh)) if st.q_limit > 0 else 0),
            **max_rows(p, s, st),
        }
        if s.hybrid:
            row.update({"q_boiler": rnd(b, "power_kw"), "boiler_flow": None if bflow is None else rnd(bflow, "temperature"),
                        "gas_m3": rnd(m3, "gas_m3"), "gas_cost": rnd(gas, "money"), "source_el_kwh": rnd(src_el, "energy_kwh"),
                        "source": "both" if q > 0 and b > 0 else "heat pump" if q > 0 else "boiler" if b > 0 else "off"})
        if tko is not None:                            # the tank (ADR-0012): a planned Tank run, the tank after the step
            run, y2, _, pel_t, frac = tko
            row.update({"tank": run, "tank_temp": rnd(y2, "temperature"), "tank_pel": rnd(pel_t, "power_kw"),
                        "tank_q": rnd(tk.heat[k] * frac if run else 0.0, "power_kw")})
            if run:
                plan.tank_cost += st.price * pel_t * st.dt_h
                plan.tank_el_kwh += pel_t * st.dt_h
                plan.tank_heat_kwh += tk.heat[k] * frac * st.dt_h
                plan.tank_runs += 0 if was_run else 1
            was_run = run
        plan.steps.append(row)
        plan.cost += el + gas
        plan.gas_cost += gas
        plan.gas_m3 += m3
        plan.src_el_kwh += src_el
        plan.energy_heat += (qe + b) * st.dt_h
        plan.energy_el += pel * st.dt_h
        plan.starts += 1 if start else 0
        plan.comfort_kh_below += max(0.0, st.target - (t2 + d2)) * st.dt_h
    if tk is not None:                                 # each run's end (the tank after its last step), on its steps:
        rows, k = plan.steps, 0                        # the Tank target the steering gives it (Tank preloading)
        while k < len(rows):
            if not rows[k].get("tank"):
                k += 1
                continue
            j = k
            while j + 1 < len(rows) and rows[j + 1].get("tank"):
                j += 1
            for i in range(k, j + 1):
                rows[i]["tank_end"] = rows[j]["tank_temp"]
            k = j + 1
    return plan


def _optimise(p: Params, s: Settings, steps: list[Step], t0: float, on0: bool, m0: float | None,
              b_on0: bool = False, d0: float = 0.0, x0: float | None = None, hold_first: bool = False,
              cop_memo: dict | None = None, tank: TankIn | None = None, run0: int | None = None) -> Plan:
    """Dynamic programming over the room temperature (grid), the on/off timers (minimum on and off time, the
    start-up ramp: s.ramp[j] = (heat fraction, electricity fraction) in step j after a start), the boiler's timers
    (hybrid), the drop after the heat stops and the heating water (model.water_step: its excess over the room on
    WATER_NODES). The heat pump's heat is continuous between its minimum load and its maximum: the
    backward pass tries it in levels at most SEARCH_TOL apart (heat_levels), the forward pass then searches the best heat
    (golden section; the cost is convex in it: the electricity rises faster than the heat, the comfort penalty is
    convex), so the planned heat is not tied to levels and needs no averaging afterwards. The value between grid points,
    drop levels and water nodes is interpolated linearly. x0: the water excess now (None: steady for the heat now).
    tank: the hot-water tank (TankIn): its temperature one more state, a Tank run one more action (ADR-0012)."""
    if not steps:
        return Plan(message="no steps (prices or weather missing)")
    sp = StateSpace(p, s, steps, t0, tank)
    # the timers' states multiply (heat pump × second heat source × Tank run): long minimum times together make a plan that
    # takes too much memory and time (#141). No plan then, rather than a coarser one (owner, 25 Dec 2026)
    if sp.step_mb() > STEP_MB:
        return Plan(message=TOO_MANY)
    sp.prepare(steps, cop_memo)
    options = make_options(sp, value_at(sp))
    ref_end = steps[-1].target - s.terminal_below
    room_end = [sp.pen_lo * max(0.0, ref_end - t) for t in sp.grid]
    if tank is None:
        V_end = np.tile(np.array(room_end), (sp.NS, 1))
    else:
        # the tank at the horizon end: its shortfall below the target at the cost to reheat it (else the plan would
        # leave it empty), below the floor the floor's penalty as in a step
        fl = tank_floor_penalty(sp, steps[-1])
        te = [tank.end_k * max(0.0, tank.target - y) + fl[it] for it, y in enumerate(sp.TN)]
        V_end = np.tile(np.array(room_end) + np.array(te)[:, None], (sp.NS // sp.NT, 1))
    start = start_state(sp, steps[0], t0 - (min(0.0, d0) if sp.ND > 1 else 0.0), x0, on0, b_on0, run0)
    values = PlanValues(sp, steps, mass_nominal(steps, m0), V_end, start)
    rows_out = _forward(sp, steps, values, options, start, on0, m0, d0, hold_first)
    if isinstance(rows_out, str):
        return Plan(message=rows_out)
    plan = _plan_from(p, s, sp, rows_out)
    plan.baseline_cost = baseline(p, s, steps, t0, m0)
    return plan


def baseline(p: Params, s: Settings, steps: list[Step], t0: float, m0: float | None = None) -> float:
    """Cost of a plain thermostat holding the target (same models and prices)."""
    t, cost, tm = t0, 0.0, (m0 if p.mass_coupling else None)
    for st in steps:
        h = p.heat_loss + p.heat_loss_wind * st.wind
        mass = 0.0 if tm is None else p.mass_coupling * (tm - t)
        need = p.thermal_mass * (st.target - t) / st.dt_h - (h * (st.t_out - t) + sun_kw(p, st.irr, st.irr_slow)
                                                             + p.internal_heat_gain + mass + st.q_other)
        q = min(st.qmax_off if st.qmax_off is not None else qmax_step(p, s, st), max(0.0, need))   # thermostat: no alternative sensor
        qmn = qmin_at(p, unit_air(st), None, st.rh, st.t_reading)
        if 0 < q < qmn:
            q = qmn if t < st.target else 0.0
        r = heat_at(p, s, q, t, unit_air(st), st.rh, st.irr, st.wind)
        while r is None and q > 0:                     # emitters limit: back off
            q = max(0.0, q - BASELINE_BACKOFF)
            r = heat_at(p, s, q, t, unit_air(st), st.rh, st.irr, st.wind)
        cost += st.price * r[2] * st.dt_h
        t = room_step(p, t, q + st.q_other, st.t_out, st.wind, st.irr, st.dt_h, st.irr_slow, tm,
                      local_hour(st.ts + st.dt_h * 1800))
        tm = None if tm is None else mass_step(tm, t, st.dt_h)
    return cost


def saving_per_k_day(p: Params, s: Settings, t_out: float, target: float, price: float, rh: float | None = None,
                     irr: float | None = None, wind: float | None = None, air: float | None = None) -> float:
    """What lowering the room 1 K for a day saves (€), at these conditions (air: the air at the outdoor unit, the
    unit map's; None: t_out)."""
    q = p.heat_loss * max(0.0, target - t_out)
    air = t_out if air is None else air
    q = max(q, qmin_at(p, air, None, rh, air))
    f = max(s.flow_min, min(s.flow_max, flow_for(p, q, target)))
    c = cop_at(p, s, q, f, air, rh, irr, wind)
    return p.heat_loss * 24.0 / c * price


