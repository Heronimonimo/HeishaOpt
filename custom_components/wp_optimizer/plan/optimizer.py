"""Heating schedule optimiser: dynamic programming over a room-temperature grid.

State  : room temperature (grid) × compressor mode (on/off with run-length counter
         for minimum on/off times).
Action : heat output per step: 0 or one of `levels` values between Q_min and Q_max.
Cost   : price · P_el · dt  +  comfort penalty  +  start penalty. Comfort: free inside the soft
         band; between a soft and a hard edge the penalty grows quadratically to its full slope
         (below_min_penalty) at the hard edge, and linearly beyond it (soft, always solvable).
The backward pass runs in numpy (every state of a step at once; ~0.5 s for 100 steps, ~2 s with a tank); the forward pass and the
reference backward pass (_backward_py, for the tests) in pure Python.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import bisect
import functools
import math

import numpy as np

from ..config import CFG, setting_default
from ..models.house_model import (COP_RANGE, Params, water_mass, local_hour, unit_of, flow_for, hz_at, mass_step, water_rise, qmin_at, room_step, sun_kw,
                    unit_air, water_steady, water_step, OFF_DROP_TAU_H, OFF_DROP_RECOVER_H, WATER_SUBSTEPS)
from ..models.unit_view import cw                    # the heating liquid: kW per (l/min · K)
from ..models.rounding import rnd

_P = CFG["plan"]




def _round1(x: float | None) -> float | None:
    return None if x is None else rnd(x, "flow_lpm")

GRID_STEP = _P["grid_step"]          # K
VALUES_MB = _P["values_mb"]          # MB: the values a plan keeps (_Values)
REAL = np.float32                      # the backward pass's numbers: half the memory of float64, a plan within 0.1 cent of its cost
STEP_MB = _P["step_mb"]              # MB: the most the values of one step may take (_optimise)
TIE_BREAK = _P["tie_break"]          # €/kWh heat, makes equal-cost plans unique (prefers less heat)
START_TIE_KWH = _P["start_tie_kwh"]  # kWh of electricity (at the step's price) per compressor start: prefers fewer starts
TERMINAL_HOURS = _P["terminal_hours"]  # end-of-horizon shortfall is weighted as this many hours
SEARCH_TOL = _P["search_tol_kw"]     # kW: the backward pass tries the heat in levels at most this far apart ...
LEVELS_MAX = _P["search_levels_max"]  # ... at most this many; the forward pass searches it to a quarter of the tolerance
COP_Q_POINTS = _P["cop_q_points"]    # the COP per step between this many heats from minimum load to maximum ...
COP_FLOW_LO = _P["cop_flow_lo"]      # ... and flows from this (°C) in 1 K steps to the highest flow (linear between)
WATER_NODES = _P["water_nodes"]      # K: the water's excess over the room at the plan's nodes (linear between), the
WATER_TOP_MIN = _P["water_top_min_k"]  # hottest at most what Max flow temperature allows, at least this (_water_nodes)
WATER_NEAR_K = _P["water_near_k"]    # K: a node nearer to the hottest than this is left out
WT_X_STEP, WT_X_MAX, WT_Q_STEP = _P["water_table"]   # the water step's table: excess step and top (K), heat step (kW)
GRID_BELOW = _P["grid_below_k"]      # K: the grid reaches this far below the lowest (hard) minimum ...
GRID_ABOVE = _P["grid_above_k"]      # ... this far above the highest maximum ...
GRID_START = _P["grid_start_k"]      # ... and at least this far around the start temperature
BASELINE_BACKOFF = _P["baseline_backoff_kw"]  # kW: the thermostat comparison backs off in these steps
OFF_KW = CFG["heat_pump"]["off_kw"]  # kW drawn in heating mode with the compressor off (water pump)
OFF_KW_STOPPED = CFG["heat_pump"]["off_kw_stopped"]  # kW with the heat pump switched off in off steps (pump stopped)
BOILER_LEVELS = CFG["hybrid"]["boiler_levels"]      # output levels of a modulating boiler between its minimum and maximum
DROP_LEVELS = CFG["plan"]["drop_levels"]          # levels of the drop after the heat stops (0 … −off_drop) in the plan


@dataclass
class Settings:
    # the coordinator fills these from the setting entities: the defaults are theirs (min_on / min_off at 15-min steps)
    below_min_penalty: float = float(setting_default("below_min_penalty"))  # €/K·h: the slope at and beyond the hard limits
    terminal_below: float = float(setting_default("terminal_below"))  # K below reference allowed at horizon end
    flow_min: float = float(setting_default("flow_min"))
    flow_max: float = float(setting_default("flow_max"))
    min_on_steps: int = 2
    min_off_steps: int = 1
    ramp: list | None = None         # [(heat fraction, electricity fraction)] per step after a start
    lowload: bool = bool(setting_default("lowload"))  # low-load mode: Q_min at minimum frequency (soft-start target)
    minload_margin: float = float(setting_default("minload_margin"))  # kW above Q_min still counted as minimum load (block averages land there)
    off_kw: float = OFF_KW           # kW in an off step: the water pump running, or the unit idle when it is switched off
    # the pump flows the pump steering can set while heating, with the pump's electricity at each: ((l/min, kW), ...)
    # from the calibrated pump curve (Pump: steer pump duty on); the plan takes per step the one with the least heat
    # pump + pump electricity (the unit map has the flow as an axis). Empty: the pump's usual flow (the map's lpm)
    pump_flows: tuple = ()
    pump_memo: dict = field(default_factory=dict, repr=False, compare=False)   # pump_choice: the flow per condition
    # hybrid: a second heat source (off: the heat pump alone, as before). The "boiler" fields hold for every kind:
    # a gas boiler or an electric element in the water circuit, a pellet stove or an airco in the room
    hybrid: bool = False
    hybrid_parallel: bool = False    # both may run at the same time (else one at a time; a room source always may)
    boiler_modulating: bool = True   # the source takes a level / water temperature (else on/off at its maximum)
    gas_eur_kwh: float = 0.0         # € per kWh of heat from a fuel: fuel price / (kWh per unit × efficiency)
    source_room: bool = False        # the source heats the room directly (pellet stove, airco), not the water
    source_elec: bool = False        # the source runs on electricity: each step's price ÷ its COP (src_cop_at)
    src_cop7: float = 1.0            # COP of an electric source at +7 °C outdoor ...
    src_copm7: float = 1.0           # ... and at −7 °C (linear in between and beyond; never below 1); element: 1, 1
    source_available: bool = True    # the source may be used (Hybrid: second heat source available now; off: the plan leaves it off)
    src_min_on_steps: int | None = None   # the source's own minimum on / off time in steps (None: the heat pump's)
    src_min_off_steps: int | None = None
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
    q_limit: float | None = None     # the max output *Power limit for the plan* allows (None: no limit or it fits)
    qmax_cond: float | None = None   # the max output under the conditions alone, before the plan limit capped qmax
    p_limit: float | None = None     # kW: the step's power limit (*Power limit for the plan* and the schedules on in it)
    limit_by: tuple = ()             # what sets it: "plan" and / or schedule entity ids
    q_other: float = 0.0             # kW: the Other heat sources' heat into the room (observed now, fading out)
    hz_lim: float | None = None      # the frequency limit behind qmax: the unit's step at the reading it will see
                                     # (with the alternative sensor, its shifted reading, when that gives more)
    hz_lim_off: float | None = None  # the same without the alternative sensor (None: no sensor or not known)
    t_air_unit: float | None = None  # °C the air at the outdoor unit: the forecast t_out + the local shift
                                     # (model.local_air); every unit-map lookup of the step is read there (unit_air),
                                     # the house's weather stays t_out. None: t_out (fitting._set_readings sets it)
    t_reading: float | None = None   # °C the heat pump's own outdoor reading expected in this step, alternative sensor
                                     # off: the forecast + the local shift (model.local_air, learned from that reading,
                                     # so = t_air_unit); the frequency limits (minimum, maximum) go by it.
                                     # None: t_out (fitting._set_readings sets it)
    t_reading_alt: float | None = None  # the same with the alternative sensor on: T + offset + slope·T (live.alt_expect;
                                        # None: no sensor in use)
    price_est: bool = False          # price from a forecast, not yet published
    rh: float | None = None          # outdoor relative humidity (%), None: not known (COP at the dry temperature)
    aux_on_kw: float = 0.0           # kW: the Unit heaters that run in this step with the compressor running (ADR-0010;
    aux_off_kw: float = 0.0          # ... and with it off); a heater of unknown power is not in them (unit map info)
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
    gas_cost: float = 0.0            # € of the second heat source (fuel or electricity; included in cost)
    gas_m3: float = 0.0              # fuel units of the second heat source (m³ gas, kg pellets)
    src_el_kwh: float = 0.0          # kWh of electricity of an electric second heat source (element, airco)
    tank_cost: float = 0.0           # € of the planned Tank runs' electricity (included in cost; ADR-0012)
    tank_el_kwh: float = 0.0         # kWh of electricity of the planned Tank runs (included in energy_el)
    tank_heat_kwh: float = 0.0       # kWh of heat the planned Tank runs give the tank
    tank_runs: int = 0               # planned Tank runs (a run of consecutive tank steps counts once)
    baseline_tank_cost: float = 0.0  # € of the heat pump's own reheat over the horizon (included in baseline_cost;
                                     # plan/tank_plan.reheat_cost, ADR-0012 stage 3)


@dataclass
class TankIn:
    """The hot-water tank in the plan (ADR-0012; plan/tank_plan.py makes it from the Tank model): the tank temperature
    is one more continuous state (linear between `nodes`), a Tank run one more action. Per plan step: `fall` (K the
    tank falls outside a run), `gain` (K a whole run step adds; 0: no run allowed in the step: no learned run there, or
    its electricity above the step's power limit), the run's electricity `pel0 + pel1 · (tank − target)` (kW: the
    learned run's, else the run's heat over the unit map's COP at the tank's water temperature) and `heat` (kW).
    Tank preloading (ADR-0012 decision 11): a run may go on up to `top` (the Maximum tank target; None: the target);
    above the target the fall grows by `fall2` K per K and the run's electricity by `pel2` kW per K (both 0 without
    preloading: the plan as before). The end value counts the tank only up to the target."""
    floor: float                     # °C: the Tank floor (a hard limit, its penalty like the room's)
    target: float                    # °C: the Normal tank target (a run ends there; a step that crosses it is partial)
    nodes: list                      # °C: the tank axis (floor − 1 … target + 1)
    min_run_steps: int               # the Minimum run time in plan steps: a run pauses earlier only at the target
    t0: float                        # °C: the tank now
    fall: list
    gain: list
    pel0: list
    pel1: list
    heat: list
    end_k: float = 0.0               # €/K: the tank's shortfall below the target at the horizon end (the cost to reheat)
    below_k: float = 0.5             # K: a run starts or continues only with the tank this far below the target
    run0: int = 0                    # plan steps a run in progress has run (0: none)
    top: float | None = None         # °C: the Maximum tank target (a run ends there; None: the target, no preloading)
    fall2: list | None = None        # K per K above the target: the extra fall there (None: 0)
    pel2: list | None = None         # kW per K above the target: the run's extra electricity there (None: 0)
    # the hot-water hours (tank_plan.run_hours; None: runs at any hour): per plan step whether a run may start in it and
    # whether a run past its Minimum run time may go on in it. In the other steps only for a tank that would fall below
    # the floor + rescue_k, and such a start counts as rescue_eur, so the plan doesn't let the tank run down for it
    start_ok: list | None = None
    go_ok: list | None = None
    rescue_k: float = 0.5
    rescue_eur: float = 0.0

    def __post_init__(self):
        if self.top is None or self.top < self.target:
            self.top = self.target
        n = len(self.fall)
        self.fall2 = list(self.fall2) if self.fall2 is not None else [0.0] * n
        self.pel2 = list(self.pel2) if self.pel2 is not None else [0.0] * n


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


def _max_rows(p: Params, s: Settings, st: Step) -> dict:
    """The step's maximum under the conditions alone (weather, capacity, emitters) and under *Power limit for the
    plan*, as heat, electricity and frequency (for the graphs), at the warmest room the plan may aim for."""
    q_cond = st.qmax_cond if st.qmax_cond is not None else qmax_step(p, s, st)
    room = st.tmax if st.tmax is not None else st.target

    def pel(q):
        if q <= 0:
            return 0.0
        r = _heat(p, s, q, room, unit_air(st), st.rh, st.irr, st.wind)
        return None if r is None else rnd(r[2], "power_kw")
    # the maximum frequency: the unit's limit at the reading it will see (with the alternative sensor its lower
    # reading: a higher step) when the capacity comes from the limit; else the frequency for that heat
    hz_max = (round(st.hz_lim) if st.hz_lim is not None else round(hz_at(p, q_cond, unit_air(st), None, st.rh))) if q_cond > 0 else 0
    return {"q_max_cond": rnd(q_cond, "power_kw"), "hz_max": hz_max,
            "hz_max_off": None if st.hz_lim_off is None else (round(st.hz_lim_off) if q_cond > 0 else 0),
            "p_el_max": pel(q_cond), "p_el_limit": None if st.q_limit is None else pel(st.q_limit)}


def _actions(p: Params, s: Settings, st: Step) -> list[float]:
    """0 (off), the minimum load and the maximum: the ends of the continuous heat range (for the hybrid
    combinations and the display; the plan searches the heat in between)."""
    hi = qmax_step(p, s, st)
    if hi <= 0:
        return [0.0]
    lo = min(qmin_at(p, unit_air(st), None, st.rh, st.t_reading), hi)
    return [0.0, lo] if hi - lo < 1e-6 else [0.0, lo, hi]


def _boiler_levels(s: Settings) -> list[float]:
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


def _is_low(p: Params, s: Settings, st: Step, q: float) -> bool:
    """At (or just above) the minimum load: the heat pump runs at minimum frequency."""
    a = _actions(p, s, st)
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


def _cop_at(p: Params, s: Settings, q: float, flow: float, t_out: float, rh: float | None = None,
            irr: float | None = None, wind: float | None = None) -> float:
    """COP for heat q at this flow temperature from the heat pump's numbers in use (Params.unit: the unit map), at
    the plan's pump flow (pump_choice) when the pump is steered. The plan and the saving per K both use this."""
    pc = pump_choice(p, s, q, flow, t_out, rh, irr, wind)
    if pc is not None:
        return max(COP_RANGE[0], min(COP_RANGE[1], max(q, 0.05) / pc[1]))
    return _unit(p, s).cop(q, t_out, flow, rh, irr, wind)


def _heat(p: Params, s: Settings, q: float, t: float, t_out: float, rh: float | None = None,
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


INF = float("inf")
reach = True          # work out only the states the plan can get to (False: every state, for the tests)
TOO_MANY = "no plan: the minimum times are too long together, choose shorter ones (heat pump, hot water or second heat source)"
BIG = 1e9                             # an impossible state's value in the arithmetic (INF · 0 would be no number)


def _water_nodes(p: Params, s: Settings, steps: list[Step], room: float) -> list[float]:
    """The plan's nodes of the water's excess over the room (K): WATER_NODES, but the hottest no warmer than the water
    may be: one more step at minimum load from there, in the warmest room of the grid, still stays within Max flow
    temperature, so a run can go on at every node. Until b46 it was always 24 K: above a maximum of 40 °C, so no run
    could go on there within its minimum on time, and through the interpolation between the nodes every start was
    impossible (#101). The nodes above the hottest are left out."""
    q = max(qmin_at(p, unit_air(st), None, st.rh, st.t_reading) for st in steps)
    dt, top = max(st.dt_h for st in steps), s.flow_max - room - _rise_fn(p)(q)
    lo, hi = WATER_TOP_MIN, WATER_NODES[-1]
    for _ in range(20):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if water_step(p, mid, q, dt)[0] <= top else (lo, mid)
    top_x = WATER_NODES[-1] if WATER_NODES[-1] - lo < 0.01 else lo
    return [x for x in WATER_NODES if x <= top_x - WATER_NEAR_K] + [top_x]


class _Space:
    """The plan's state space: the room grid, the heat pump's timer states (minimum off time, minimum on time and the
    start-up profile: s.ramp[j] = (heat fraction, electricity fraction) in step j after a start), the second heat
    source's timer states (hybrid), the drop levels after the heat stops and the water nodes (the heating water's
    excess over the room); with a tank (TankIn) also the Tank run timer and the tank temperature's nodes. A state
    index is base · NC + (jd · NW + w) · NT + it with the timer base (m · MB + mb) · TR + r and NC = ND · NW · NT; a
    value row has one value per grid point. Without a tank TR = NT = 1: the layout as before the tank.
    The run timer r: 0 no run, 1 … TR − 2 a run that may not pause yet (the Minimum run time), TR − 1 a run that may;
    a Minimum run time of one step needs none (TR = 1)."""

    def __init__(self, p: Params, s: Settings, steps: list[Step], t0: float, tank: TankIn | None = None):
        lo = min(st.tmin if st.hmin is None else st.hmin for st in steps) - GRID_BELOW
        hi = max(st.tmax for st in steps) + GRID_ABOVE
        lo, hi = min(lo, t0 - GRID_START), max(hi, t0 + GRID_START)
        self.lo = lo
        self.G = int(math.ceil((hi - lo) / GRID_STEP)) + 1
        self.grid = [lo + i * GRID_STEP for i in range(self.G)]
        self.ramp = list(s.ramp or [])
        self.R = len(self.ramp)
        self.noff, self.non = max(1, s.min_off_steps), max(1, s.min_on_steps)
        self.mon = max(self.non, self.R + 1)
        self.M = self.noff + self.mon
        self.blev = _boiler_levels(s)
        self.bnoff = max(1, s.src_min_off_steps) if s.src_min_off_steps else self.noff   # the source's own timers
        self.bnon = max(1, s.src_min_on_steps) if s.src_min_on_steps else self.non       # (else the heat pump's)
        self.MB = (self.bnoff + self.bnon) if len(self.blev) > 1 else 1   # source states (1: no second heat source)
        self.A = max(0.0, p.off_drop)
        self.ND = max(2, int(DROP_LEVELS)) if self.A > 0 else 1
        self.DL = [-self.A * j / (self.ND - 1) for j in range(self.ND)] if self.ND > 1 else [0.0]
        self.water = water_mass(p) > 0
        self.XN = _water_nodes(p, s, steps, self.grid[-1]) if self.water else [0.0]
        self.NW = len(self.XN)
        self.tank = tank
        self.TN = [float(v) for v in tank.nodes] if tank is not None else [0.0]
        self.NT = len(self.TN)
        n = max(1, int(tank.min_run_steps)) if tank is not None else 1
        self.TR = n + 1 if n > 1 else 1
        self.NB = self.M * self.MB * self.TR             # timer bases
        self.NC = self.ND * self.NW * self.NT            # continuous nodes per timer base
        self.NS = self.NB * self.NC

    def step_mb(self) -> float:
        """MB of one step's values (a number per state and room temperature)."""
        return self.NB * self.ND * self.NW * self.NT * self.G * REAL().nbytes / 1e6


def _timers(sp: _Space):
    """The timer transitions: (trans, btrans, ridx, factors). trans(m, on) → (next heat pump state or None if not
    allowed, start); btrans(mb, on) → next source state or None; ridx(m2) → the start-up profile step;
    factors(r) → (heat fraction, electricity fraction) in that step."""
    noff, non, mon, MB, bnoff, bnon, R, ramp, water = (sp.noff, sp.non, sp.mon, sp.MB, sp.bnoff, sp.bnon, sp.R,
                                                        sp.ramp, sp.water)

    def trans(m: int, turn_on: bool):
        if m < noff:
            if turn_on:
                return (noff, True) if m == noff - 1 else (None, False)
            return (min(m + 1, noff - 1), False)
        j = m - noff
        if not turn_on:
            return (0, False) if j + 1 >= non else (None, False)
        return (noff + min(j + 1, mon - 1), False)

    def btrans(mb: int, turn_on: bool):
        if MB == 1:
            return None if turn_on else 0
        if mb < bnoff:
            if turn_on:
                return bnoff if mb == bnoff - 1 else None
            return min(mb + 1, bnoff - 1)
        j = mb - bnoff
        if not turn_on:
            return 0 if j + 1 >= bnon else None
        return bnoff + min(j + 1, bnon - 1)

    def ridx(m2: int) -> int:
        return min(m2 - noff, R) if m2 >= noff else R

    def factors(r: int):
        if r >= R:
            return 1.0, 1.0
        hf, ef = ramp[r]
        return (hf, hf) if water else (hf, ef)          # with the water node the COP follows from the flow

    return trans, btrans, ridx, factors


def _value_at(sp: _Space, pen_lo: float):
    """vat(V, base, d, x, t, y): the value at timer base, drop d, water excess x, room t and tank y (linear between
    the nodes; below the grid, and below the tank axis, the terminal penalty per K)."""
    lo, G, A, ND, NW, XN, NT, TN = sp.lo, sp.G, sp.A, sp.ND, sp.NW, sp.XN, sp.NT, sp.TN

    NWND = sp.NC

    def weights(d: float, x: float, t: float, yt: float = 0.0):
        """The interpolation weights at drop d, water excess x, room t and tank y: (grid index, fraction, penalty below
        the grid, ((row offset, weight), ...), penalty below the tank axis or None); the same for every target
        state."""
        xg = (t - lo) / GRID_STEP
        if xg <= 0:
            i, f, extra = 0, 0.0, -xg * GRID_STEP * pen_lo
        elif xg >= G - 1:
            i, f, extra = G - 2, 1.0, 0.0
        else:
            i = int(xg)
            f, extra = xg - i, 0.0
        if ND > 1:
            y = -d / A * (ND - 1)
            y = 0.0 if y < 0 else (ND - 1.0 if y > ND - 1 else y)
            jd = int(y)
            if jd > ND - 2:
                jd = ND - 2
            dws = ((jd, 1.0 - (y - jd)), (jd + 1, y - jd))
        else:
            dws = ((0, 1.0),)
        if NW > 1:
            if x <= 0:
                w, fw = 0, 0.0
            elif x >= XN[-1]:
                w, fw = NW - 2, 1.0
            else:
                w = bisect.bisect_right(XN, x) - 1
                fw = (x - XN[w]) / (XN[w + 1] - XN[w])
            wws = ((w, 1.0 - fw), (w + 1, fw))
        else:
            wws = ((0, 1.0),)
        if NT == 1:
            return i, f, extra, tuple((jd * NW + w, wd * ww) for jd, wd in dws if wd != 0.0 for w, ww in wws if ww != 0.0), None
        if yt <= TN[0]:                                # below the tank axis: its lowest node + the penalty per K
            it, ft, ext = 0, 0.0, (TN[0] - yt) * pen_lo
        elif yt >= TN[-1]:
            it, ft, ext = NT - 2, 1.0, 0.0
        else:
            it = bisect.bisect_right(TN, yt) - 1
            ft, ext = (yt - TN[it]) / (TN[it + 1] - TN[it]), 0.0
        tws = ((it, 1.0 - ft), (it + 1, ft))
        return i, f, extra, tuple(((jd * NW + w) * NT + jt, wd * ww * wt) for jd, wd in dws if wd != 0.0
                                  for w, ww in wws if ww != 0.0 for jt, wt in tws if wt != 0.0), ext

    def vat_w(Vl: list, base: int, W) -> float:
        """The value at timer base with the weights W (weights())."""
        i, f, extra, comb, ext = W
        b0 = base * NWND
        v = 0.0
        g = 1 - f
        for off, wt in comb:
            row = Vl[b0 + off]
            v += wt * (row[i] * g + row[i + 1] * f)
        return v + extra if ext is None else v + extra + ext

    def vat(Vl: list, base: int, d: float, x: float, t: float, y: float = 0.0) -> float:
        return vat_w(Vl, base, weights(d, x, t, y))

    vat.weights, vat.at = weights, vat_w
    return vat


def _water_table(p: Params, s: Settings, steps: list[Step], blev: list[float]):
    """The water step is the same function of (water excess, heat in) in every step of the same length (the first
    step's): wtab(x, q) → (next excess, heat into the room), bilinear in a table. None without the water node."""
    dt = steps[0].dt_h
    qtop = max(max(qmax_step(p, s, st) for st in steps), 0.0) + (max(blev) if blev else 0.0) + 0.5
    WX = [WT_X_STEP * i for i in range(int(WT_X_MAX / WT_X_STEP) + 2)]
    WQ = [WT_Q_STEP * i for i in range(int(qtop / WT_Q_STEP) + 2)]
    WTX = [[0.0] * len(WQ) for _ in WX]
    WTE = [[0.0] * len(WQ) for _ in WX]
    for a_, xx in enumerate(WX):
        for b_, qq in enumerate(WQ):
            WTX[a_][b_], WTE[a_][b_] = water_step(p, xx, qq, dt)
    nX, nQ = len(WX) - 1, len(WQ) - 1

    def wtab(x: float, q: float):
        u = x / WT_X_STEP
        u = 0.0 if u < 0 else (nX - 1e-9 if u > nX else u)
        ia = int(u)
        if ia > nX - 1:
            ia = nX - 1
        fu = u - ia
        v = q / WT_Q_STEP
        v = 0.0 if v < 0 else (nQ - 1e-9 if v > nQ else v)
        ib = int(v)
        if ib > nQ - 1:
            ib = nQ - 1
        fv = v - ib
        X0, X1, E0, E1 = WTX[ia], WTX[ia + 1], WTE[ia], WTE[ia + 1]
        x2 = (X0[ib] * (1 - fv) + X0[ib + 1] * fv) * (1 - fu) + (X1[ib] * (1 - fv) + X1[ib + 1] * fv) * fu
        e = (E0[ib] * (1 - fv) + E0[ib + 1] * fv) * (1 - fu) + (E1[ib] * (1 - fv) + E1[ib + 1] * fv) * fu
        return x2, e

    wtab.tables = (WTX, WTE)                          # for the numpy pass (_wtab_nodes)
    return wtab


class _StepPre:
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
            cop = [[_cop_at(p, s, q, f, unit_air(st), st.rh, st.irr, st.wind) for f in self.fs] for q in self.qs]
            if cop_memo is not None:
                cop_memo[key] = cop
        self.cop = cop
        self._q0, self._qspan, self._nq = self.qs[0], self.qs[-1] - self.qs[0], len(self.qs)
        self._nf = len(self.fs)
        # the comfort penalty's step constants (_comfort)
        self.w_lo = max(0.0, st.tmin - st.hmin) if st.hmin is not None else 0.0
        self.w_hi = max(0.0, st.hmax - st.tmax) if st.hmax is not None else 0.0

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


def _rise_fn(p: Params):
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


def _soft_pen(d: float, w: float) -> float:
    return 0.0 if d <= 0 else (d if w <= 1e-6 else (d * d / (2 * w) if d <= w else d - w / 2))   # _soft


def _make_options(p: Params, s: Settings, sp: _Space, vat, wtab):
    """options(pr, k, m, mb, t, x, d, Vn, tol, cache, y, rt) → every allowed action from timer state (m, mb) and run
    timer rt at room t, water excess x, drop d and tank y: [(value, q, b, m2, mb2, start, stage, tank)], with the heat
    pump's best continuous heat per action; tank: None without a tank, else (a Tank run, next tank, next run timer,
    the run's kW, the share of the step it runs)."""
    trans, btrans, ridx, factors = _timers(sp)
    R, MB, ND, blev, water, TR, tk = sp.R, sp.MB, sp.ND, sp.blev, sp.water, sp.TR, sp.tank
    WT_DT = sp.wt_dt
    rise_of = _rise_fn(p)
    weights, vat_w = vat.weights, vat.at
    fac = [factors(r) for r in range(R + 1)]           # the start-up profile's (heat, electricity) fractions
    source_room, flow_max, flow_min, boiler_flow_max, off_kw = (s.source_room, s.flow_max, s.flow_min,
                                                               s.boiler_flow_max, s.off_kw)
    penalty = s.below_min_penalty

    def stage(pr, q: float, r: int, t: float, x: float, d: float, b: float = 0.0, pel_t: float | None = None):
        """One step from room t, water excess x, drop d with heat pump heat q (ramp step r) and second-source heat b
        (into the water, or with s.source_room straight into the room): (energy cost, comfort, next room, next water
        excess, next drop, (flow, cop, pel), source flow) or None. pel_t: a Tank run's electricity (q 0: the house
        gets no heat pump heat, the compressor runs for the tank)."""
        st = pr.st
        hf, ef = fac[r] if q > 0 else (1.0, 1.0)
        qe = q * hf
        b_room = b if source_room else 0.0
        qin = qe + (b - b_room)
        rise = rise_of(qin)                            # the outlet above the water's mean while heating (outlet_rise)
        if water:
            x2, qroom = wtab(x, qin) if st.dt_h == WT_DT else water_step(p, x, qin, st.dt_h)
            flow_end = t + x2 + rise
            f_cop = t + 0.5 * (x + x2) + rise
        else:
            x2 = water_steady(p, qin)
            qroom = qin
            flow_end = f_cop = t + x2 + rise
        if qin > 0 and flow_end > (boiler_flow_max if qin - qe > 0 and q <= 0 else flow_max) + 1e-9:
            return None
        if q > 0:
            f_cop = (f_cop if f_cop >= flow_min else flow_min) if not water else f_cop
            c = pr.cop_at(q, f_cop)
            pel = q / c * ef + st.aux_on_kw            # the ramp's electricity fraction of the full heat's
        elif pel_t is not None:
            c, pel = 0.0, pel_t + st.aux_on_kw
        else:
            c, pel = 0.0, off_kw + st.aux_off_kw
        t2 = pr.a * t + pr.b * (qroom + b_room) + pr.c
        d2 = (pr.d_off if q <= 0 and b <= 0 else pr.d_on)(d) if ND > 1 else 0.0
        dt_h = st.dt_h
        cost = st.price * pel * dt_h + pr.src_eur * b * dt_h
        tc = t2 + d2                                   # _comfort, inlined
        com = penalty * (_soft_pen(st.tmin - tc, pr.w_lo) + _soft_pen(tc - st.tmax, pr.w_hi)) * dt_h \
            + TIE_BREAK * (qin + b_room) * dt_h
        flow_out = (flow_end if flow_end >= flow_min else flow_min) if q > 0 else None
        bflow = (flow_min if flow_min >= flow_end else flow_end) if b > 0 and not source_room else None
        return cost, com, t2, (t + x2) - t2, d2, (flow_out, c, pel), bflow, qe

    def best_q(pr, r: int, t: float, x: float, d: float, Vn: list, base2: int, tol: float, b: float = 0.0,
               memo: dict | None = None, yn: float = 0.0, levels: bool = False):
        """The best continuous heat for staying / turning on into state base2 (with second-source heat b alongside):
        (value, q, stage) or None. memo: the stage results at this room, water and drop, shared by every target state
        (a stage does not depend on it; every search starts at the same heats). levels: the best of _levels() and the
        highest feasible heat instead of the search (the backward pass)."""
        qa, qb = pr.qlo, pr.qhi
        if qb <= 0:
            return None

        mq = None if memo is None else memo.get((r, b))
        if memo is not None and mq is None:
            mq = memo[(r, b)] = {}

        def val(q):
            if mq is None:
                sp = stage(pr, q, r, t, x, d, b)
                W = None if sp is None else weights(sp[4], sp[3], sp[2], yn)
            else:
                e = mq.get(q)
                if e is None:
                    sp = stage(pr, q, r, t, x, d, b)
                    e = mq[q] = (sp, None if sp is None else weights(sp[4], sp[3], sp[2], yn))
                sp, W = e
            if sp is None:
                return INF, None
            return sp[0] + sp[1] + vat_w(Vn, base2, W), sp

        va, spa = val(qa)
        if levels:
            best = None
            top = _levels(qa, qb)
            if len(top) > 1 and spa is not None and val(qb)[1] is None:
                ok_, bad = qa, qb
                for _ in range(8):
                    mid = 0.5 * (ok_ + bad)
                    ok_, bad = (ok_, mid) if val(mid)[1] is None else (mid, bad)
                top.append(ok_)
            for q in top:
                v, sp_ = val(q)
                if sp_ is not None and (best is None or v < best[0]):
                    best = (v, q, sp_)
            return best
        if qb - qa < tol:
            return (va, qa, spa) if spa is not None else None
        vb, spb = val(qb)
        if spb is None:                                # beyond the flow limit at full heat: find the highest feasible
            if spa is None:
                return None
            ok_, bad = qa, qb
            for _ in range(8):
                mid = 0.5 * (ok_ + bad)
                if val(mid)[1] is None:
                    bad = mid
                else:
                    ok_ = mid
            qb = ok_
            vb, spb = val(qb)
        if spa is None:
            return (vb, qb, spb) if spb is not None else None
        g = 0.6180339887
        c1, c2 = qb - g * (qb - qa), qa + g * (qb - qa)
        v1, s1 = val(c1)
        v2, s2 = val(c2)
        while qb - qa > tol:
            if v1 <= v2:
                qb, c2, v2, s2 = c2, c1, v1, s1
                c1 = qb - g * (qb - qa)
                v1, s1 = val(c1)
            else:
                qa, c1, v1, s1 = c1, c2, v2, s2
                c2 = qa + g * (qb - qa)
                v2, s2 = val(c2)
        best = None
        for c in ((va, pr.qlo, spa), (vb, qb, spb), (v1, c1, s1), (v2, c2, s2)):
            if c[2] is not None and (best is None or c[0] < best[0]):    # the first of equal values, as min()
                best = c
        return best

    def options(pr, k: int, m: int, mb: int, t: float, x: float, d: float, Vn: list, tol: float, cache: dict,
                y: float = 0.0, rt: int = 0, levels: bool = False):
        """All allowed actions from timer state (m, mb) and run timer rt: [(value, q, b, m2, mb2, start, stage, tank)]."""
        out = []
        start_cost = START_TIE_KWH * pr.st.price
        memo = cache.get(None)
        if memo is None:
            memo = cache[None] = {}
        if tk is not None:
            # the tank: it falls in a house step; a run (allowed in the step and below the target) gains, up to the
            # target, where the heat pump ends it. Within the Minimum run time the run goes on, unless it may not run
            # (the power limit, the target) or the room is below its hard minimum (ADR-0012 decision 4)
            hm = pr.st.hmin
            gk = tk.gain[k]
            can_run = gk > 0 and y < tk.top - tk.below_k
            y1 = y - (tk.fall[k] + tk.fall2[k] * max(0.0, y - tk.target))
            # a run may end at the Normal tank target also within the Minimum run time (as before Tank preloading,
            # when the heat pump ended it there): going on above it is the plan's choice, never forced
            house = rt == 0 or rt == TR - 1 or not can_run or y >= tk.target - tk.below_k or (hm is not None and t + d < hm)
            tkh = (False, y1, 0, 0.0, 0.0)
            # outside the hot-water hours: only a tank about to fall below its floor (a run within its Minimum run
            # time goes on)
            late = 0.0
            if tk.start_ok is not None and not (tk.start_ok[k] if rt == 0 else rt < TR - 1 or tk.go_ok[k]):
                can_run = can_run and y1 < tk.floor + tk.rescue_k
                late = tk.rescue_eur if rt == 0 else 0.0
        else:
            can_run, y1, house, tkh, late = False, 0.0, True, None, 0.0
        for b in (blev if house else ()):
            mb2 = btrans(mb, b > 0)
            if mb2 is None:
                continue
            m2, start = trans(m, False)                # heat pump off (boiler b or nothing)
            if m2 is not None:
                key = ("off", m2, mb2, b)
                if key not in cache:
                    mq = memo.get((R, b))              # the stage itself is the same for every target state
                    if mq is None:
                        mq = memo[(R, b)] = {}
                    e = mq.get(0.0)
                    if e is None:
                        sp = stage(pr, 0.0, R, t, x, d, b)
                        e = mq[0.0] = (sp, None if sp is None else weights(sp[4], sp[3], sp[2], y1))
                    sp, W = e
                    cache[key] = None if sp is None else (sp[0] + sp[1] + vat_w(Vn, (m2 * MB + mb2) * TR, W), 0.0, sp)
                if cache[key] is not None:
                    out.append((cache[key][0], 0.0, b, m2, mb2, False, cache[key][2], tkh))
            m2, start = trans(m, True)                 # heat pump on
            if m2 is None:
                continue
            r = ridx(m2)
            if b > 0:
                # both at once: a room source always may, a water source with Hybrid: ... may run at the same time.
                # The heat pump gets its best heat alongside the source's (until 0.28 it was fixed at its maximum,
                # which a water source's extra heat made infeasible: the warmer water cut the heat pump's capacity
                # below it, so "both" never came out)
                if not (s.source_room or s.hybrid_parallel):
                    continue
                key = ("both", m2, mb2, b, r)
                if key not in cache:
                    cache[key] = best_q(pr, r, t, x, d, Vn, (m2 * MB + mb2) * TR, tol, b, memo, y1, levels)
            else:
                key = ("on", m2, mb2, r)
                if key not in cache:
                    cache[key] = best_q(pr, r, t, x, d, Vn, (m2 * MB + mb2) * TR, tol, 0.0, memo, y1, levels)
            if cache[key] is not None:
                # a start (only from off: m2 == noff) costs a little electricity, so a plan that only differs by an extra
                # stop and start keeps running (the start's own loss; with a flat price the decisive tie-breaker)
                v = cache[key][0] + (start_cost if start else 0.0)
                out.append((v, cache[key][1], b, m2, mb2, start, cache[key][2], tkh))
        if can_run:
            m2, start = trans(m, True)                 # a Tank run: the compressor on, the house gets no heat pump heat
            if m2 is not None:
                y2 = y1 + gk
                if y2 >= tk.top:                       # the heat pump ends the run at its target: a partial step
                    frac, y2, r2 = (tk.top - y1) / gk, tk.top, 0
                else:
                    frac, r2 = 1.0, (rt + 1 if rt + 1 < TR - 1 else TR - 1)
                pel_t = (tk.pel0[k] + tk.pel1[k] * (y - tk.target) + tk.pel2[k] * max(0.0, y - tk.target)) * frac
                sw = (1.0 if start else 0.0) + (1.0 if rt == 0 else 0.0)
                for b in blev:
                    mb2 = btrans(mb, b > 0)
                    if mb2 is None or (b > 0 and not (s.source_room or s.hybrid_parallel)):
                        continue
                    key = ("tank", b)
                    if key not in cache:
                        sp = stage(pr, 0.0, R, t, x, d, b, pel_t)
                        cache[key] = None if sp is None else (sp, weights(sp[4], sp[3], sp[2], y2))
                    if cache[key] is not None:
                        sp, W = cache[key]
                        # each run piece costs a valve switch like a start, and a start when the compressor was off
                        v = sp[0] + sp[1] + vat_w(Vn, (m2 * MB + mb2) * TR + r2, W) + start_cost * sw + late
                        out.append((v, 0.0, b, m2, mb2, start, sp, (True, y2, r2, pel_t, frac)))
        return out

    return options


def _backward_py(sp: _Space, steps: list[Step], mnom: list, options, V_end) -> list:
    """The reference backward pass in pure Python through options() (the numpy pass _backward must give the same
    values: tests/test_plan_numpy.py): the value of every state at every step (Vs[k]: per state index a row over the
    grid)."""
    p, s = sp.p, sp.s
    V_end = V_end.tolist() if isinstance(V_end, np.ndarray) else V_end
    M, MB, ND, NW, NS, G, DL, XN, grid = sp.M, sp.MB, sp.ND, sp.NW, sp.NS, sp.G, sp.DL, sp.XN, sp.grid
    NT, TN, TR, NC = sp.NT, sp.TN, sp.TR, sp.NC
    Vs = [None] * (len(steps) + 1)
    Vs[len(steps)] = V_end
    for k in range(len(steps) - 1, -1, -1):
        pr = _StepPre(p, s, sp.A, steps[k], mnom[k], sp.cop_memo)
        Vn = [[min(v, BIG) for v in row] for row in Vs[k + 1]]
        Vk = [None] * NS
        fl = _tank_floor_pen(sp, steps[k])
        for jd in range(ND):
            d = DL[jd]
            for w in range(NW):
                x = XN[w]
                for it in range(NT):
                    y = TN[it]
                    rows = [(m, mb, r, [INF] * G) for m in range(M) for mb in range(MB) for r in range(TR)]
                    for m, mb, r, row in rows:
                        Vk[((m * MB + mb) * TR + r) * NC + (jd * NW + w) * NT + it] = row
                    for i in range(G):
                        t = grid[i]
                        cache = {}
                        for m, mb, r, row in rows:
                            opts = options(pr, k, m, mb, t, x, d, Vn, SEARCH_TOL, cache, y, r, True)
                            if opts:
                                v = opts[0][0]
                                for o in opts:
                                    if o[0] < v:
                                        v = o[0]
                                row[i] = v if v < BIG / 1e3 else INF
                    if fl is not None:                 # the tank below its floor: the penalty for being there
                        for m, mb, r, row in rows:
                            row[:] = [v + fl[it] for v in row]
        Vs[k] = Vk
    return Vs


def _tank_floor_pen(sp: _Space, st: Step) -> list | None:
    """Per tank node the penalty (€) for the tank below the Tank floor during this step: the room's hard-limit slope
    (below_min_penalty per K·h). None without a tank."""
    tk = sp.tank
    if tk is None:
        return None
    return [sp.s.below_min_penalty * max(0.0, tk.floor - y) * st.dt_h for y in sp.TN]


def _rise_np(p: Params):
    """_rise_fn over arrays (the same branches; between the table's heats np.interp)."""
    t, res = p.loop_dt, p.water_resistance
    if not t:
        return lambda q: res * np.maximum(q, 0.0)
    keys, ds = np.array([r[0] for r in t], float), np.array([r[1] for r in t], float)
    (qa, da), (qz, dz) = t[0], t[-1]

    def rise(q):
        out = np.where(q >= qz, 0.5 * dz * q / qz, 0.5 * np.interp(q, keys, ds))
        out = np.where(q <= qa, 0.5 * da * q / qa if qa > 0 else 0.5 * da, out)
        return np.where(q <= 0, 0.0, out + res * q)
    return rise


def _wtab_nodes(wtab, XN, G: int):
    """_water_table's wtab over arrays for the plan's points, whose water excess is always a node (XN, each G points):
    the table read at the nodes once, then linear in the heat (the same clamps and bilinear weights)."""
    WTX, WTE = (np.array(a) for a in wtab.tables)
    nX, nQ = WTX.shape[0] - 1, WTX.shape[1] - 1
    u = np.clip(np.asarray(XN, float) / WT_X_STEP, 0.0, nX - 1e-9)
    ia = np.minimum(u.astype(np.intp), nX - 1)
    fu = (u - ia)[:, None]
    tabs = [(T[ia] * (1 - fu) + T[ia + 1] * fu).ravel() for T in (WTX, WTE)]
    row = np.repeat(np.arange(len(XN)) * (nQ + 1), G)

    def tab(q, sel):
        v = q / WT_Q_STEP
        v = np.where(v < 0, 0.0, np.where(v > nQ, nQ - 1e-9, v))
        ib = np.minimum(v.astype(np.intp), nQ - 1)
        fv = v - ib
        at = row[sel] + ib
        return [T[at] * (1 - fv) + T[at + 1] * fv for T in tabs]
    return tab


def _water_step_np(p: Params, x, q_in, dt_h: float):
    """house_model.water_step over arrays (steps of another length than the table's)."""
    C, n, u, en = water_mass(p), max(1, WATER_SUBSTEPS), p.emitter_u, p.emitter_n
    h, e_sum = dt_h / n, 0.0
    for _ in range(n):
        g = en * u * np.maximum(x, 0.3) ** (en - 1.0)
        xs = x + (q_in - np.where(x > 0, u * np.maximum(x, 0.0) ** en, 0.0)) / g
        x2 = xs + (x - xs) * np.exp(-g * h / C)
        x2 = np.where(x2 < 0, 0.0, x2)
        e_sum = e_sum + q_in * h - C * (x2 - x)
        x = x2
    return x, e_sum / dt_h


def _soft_np(d, w: float):
    if w <= 1e-6:
        return np.where(d <= 0, 0.0, d)
    return np.where(d <= 0, 0.0, np.where(d <= w, d * d / (2 * w), d - w / 2))


def _levels(qlo: float, qhi: float) -> list[float]:
    """The heats the backward pass tries in a step: from minimum load to the maximum at most SEARCH_TOL apart (a wide
    range: LEVELS_MAX of them)."""
    if qhi - qlo < SEARCH_TOL:
        return [qlo]
    n = min(LEVELS_MAX, int(math.ceil((qhi - qlo) / SEARCH_TOL - 1e-9)) + 1)
    return [qlo + (qhi - qlo) * j / (n - 1) for j in range(n)]


class _Rows:
    """A value array as options() reads it in the forward pass: rows as lists (single values faster than numpy's), made
    when asked for (a step reads a few of the thousands); an impossible state is BIG, never INF (INF · 0 is no number)."""

    def __init__(self, V):
        self.V, self.rows = V, {}

    def __getitem__(self, i: int) -> list:
        row = self.rows.get(i)
        if row is None:
            row = self.rows[i] = np.minimum(self.V[i], BIG).tolist()
        return row


class _Values:
    """The value of every state at every step, v[k] for k = 0 … n, kept within VALUES_MB (#141: with a hot-water tank they
    came to 1.8 GB and more, and Home Assistant was killed for lack of memory). Each step is kept as its distinct blocks
    (_pack: the timer states share about half of them). When all steps do not fit, the last ones make room, but for every
    L-th: the forward pass, which starts at step 0, works them out again from there (the same arithmetic on the same
    numbers, so the same values). step(k, v[k + 1]) → v[k], both as (block · tank node, water node
    · room temperature); v[k] itself and end: (block · water node · tank node, room temperature); shape: (blocks, water
    nodes, tank nodes, room temperatures).
    reach (_Reach) and start (room, water excess): only the states the plan can get to from there are worked out, and in
    the second pass those from where it is by then (near()); without them every state is."""

    def __init__(self, n: int, end, step, shape: tuple, reach=None, start: tuple | None = None):
        self.n, self.step, self.shape, self.reach = n, step, shape, reach
        self._end = end
        self._work(start)

    def _work(self, start: tuple | None) -> None:
        n, end, shape = self.n, self._end, self.shape
        self.area = {} if start is None or self.reach is None else self.reach.areas(0, n, *start)
        self._first = dict(self.area)
        self.kept: dict = {}
        self.L = math.isqrt(n) + 1
        self.bytes = 0
        self._last = (n, end)
        nb, nw, nt, g = shape
        v = np.ascontiguousarray(end.reshape(shape).transpose(0, 2, 1, 3)).reshape(nb * nt, nw * g)
        self._keep(n, v)
        self._steps(n, 0, v)

    def _steps(self, j: int, k: int, v) -> bool:
        """The steps j - 1 … k from v = v[j], within their areas; an area that proves too small: all of them again,
        whole."""
        for i in range(j - 1, k - 1, -1):
            v = self.step(i, v, self.area.get(i), self.area.get(i + 1))
            if v is None:
                self._work(None)
                return False
            self._keep(i, v)
        return True

    def near(self, k: int, pr, t: float, x: float) -> None:
        """Before v[k + 1] is read at step k (pr) from room t and water excess x: make it if it was dropped, for what can
        be reached from there; when the plan could leave the area kept: every state."""
        if self.reach is None:
            return
        if k + 1 not in self.kept and self._last[0] != k + 1:
            j = min(i for i in self.kept if i > k + 1)
            self.area.update({i: a for i, a in self.reach.areas(k, j, t, x).items() if k < i < j})
            for i in range(k + 1, j):                  # within what v[j] holds
                self.area[i] = self.reach.common(self.area[i], self.area.get(j) and self._first.get(i))
        a = self.area.get(k + 1)
        if a is not None and not self.reach.inside(a, *self.reach.after(pr, t, t, x, x)):
            self._work(None)

    def _keep(self, k: int, v) -> None:
        self.kept[k] = x = self._pack(v)
        self.bytes += x[1].nbytes
        while self.bytes > VALUES_MB * 1e6:
            out = max((i for i in self.kept if (self.n - i) % self.L), default=None)      # never every L-th
            if out is None or out <= k + self.L:       # what a stretch between two of them needs stays
                break
            self.bytes -= self.kept.pop(out)[1].nbytes

    def _pack(self, v):
        """(per (block, tank node) its place, the distinct ones)."""
        seen: dict = {}
        place = np.array([seen.setdefault(x.tobytes(), len(seen)) for x in v], np.intp)
        first = np.unique(place, return_index=True)[1]
        return place, v[first]

    @staticmethod
    def _unpack(x):
        place, a = x
        return a[place]

    def __len__(self) -> int:
        return self.n + 1

    def __getitem__(self, k: int):
        if not 0 <= k <= self.n:
            raise IndexError(k)
        if self._last[0] == k:
            return self._last[1]
        if k not in self.kept:
            j = min(i for i in self.kept if i > k)
            for i in [i for i in self.kept if i < k]:  # the forward pass is done with them
                self.bytes -= self.kept.pop(i)[1].nbytes
            if not self._steps(j, k, self._unpack(self.kept[j])):
                return self[k]
        nb, nw, nt, g = self.shape
        self._last = (k, self._unpack(self.kept[k]).reshape(nb, nt, nw, g).transpose(0, 2, 1, 3).reshape(-1, g))
        return self._last[1]


class _Reach:
    """Which rooms and water excesses a plan can get to: an area is (first water node, end, first room, end), None:
    everything. Bounds, not a search: the most and the least heat a step can have. The backward pass checks them (a step
    from an area that ends outside the next one: None, and everything is worked out)."""

    def __init__(self, sp: _Space, pre):
        self.sp, self.pre = sp, pre
        self.top = max(sp.s.flow_max, sp.s.boiler_flow_max if len(sp.blev) > 1 else 0.0)

    def after(self, pr, ta: float, tb: float, xa: float, xb: float) -> tuple:
        """(room from, to, water excess from, to) after step pr from a room in ta … tb and an excess in xa … xb."""
        sp, dt = self.sp, pr.st.dt_h
        b = max(sp.blev)
        room = b if sp.s.source_room else 0.0
        q = pr.qhi + b - room
        if sp.water:
            step = sp.wtab if dt == sp.wt_dt else lambda x, w: water_step(sp.p, x, w, dt)
            (x1, r1), (x2, r2) = step(xa, 0.0), step(xb, q)
        else:
            x1, r1, x2, r2 = 0.0, 0.0, 0.0, q
        t1, t2 = pr.a * ta + pr.b * r1 + pr.c, pr.a * tb + pr.b * (r2 + room) + pr.c
        x2 = max(xb, min(x2, self.top - ta))           # heating stops at the highest flow temperature
        rise = max(abs(t2 - tb), abs(t1 - ta))         # the excess is over the room after the step
        return t1, t2, x1 - rise, x2 + rise

    def area(self, t1: float, t2: float, x1: float, x2: float) -> tuple:
        """The area of nodes around these bounds."""
        sp = self.sp
        i0 = min(max(int((t1 - sp.lo) / GRID_STEP) - 1, 0), sp.G - 2)
        i1 = max(min(int((t2 - sp.lo) / GRID_STEP) + 3, sp.G), i0 + 2)
        if sp.NW == 1:
            return 0, 1, i0, i1
        w0 = min(max(bisect.bisect_right(sp.XN, x1) - 1, 0), sp.NW - 2)
        w1 = max(min(bisect.bisect_left(sp.XN, x2) + 1, sp.NW), w0 + 2)
        return w0, w1, i0, i1

    def areas(self, k: int, n: int, t: float, x: float) -> dict:
        """The areas of the steps k + 1 … n from (t, x) at step k; the one of k itself holds just that point."""
        out = {k: self.area(t, t, x, x)}
        for i in range(k, n):
            w0, w1, i0, i1 = out[i]
            out[i + 1] = self.area(*self.after(self.pre(i), self.sp.grid[i0], self.sp.grid[i1 - 1], self.sp.XN[w0], self.sp.XN[w1 - 1]))
        return out

    @staticmethod
    def common(a: tuple, b: tuple | None) -> tuple:
        if not b:
            return a
        c = max(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), min(a[3], b[3])
        return c if c[1] - c[0] >= min(2, a[1] - a[0]) and c[3] - c[2] >= 2 else b

    def inside(self, a: tuple, t1: float, t2: float, x1: float, x2: float) -> bool:
        sp = self.sp
        w0, w1, i0, i1 = a
        return ((i0 == 0 or t1 >= sp.grid[i0]) and (i1 == sp.G or t2 <= sp.grid[i1 - 1])
                and (w0 == 0 or x1 >= sp.XN[w0]) and (w1 == sp.NW or x2 <= sp.XN[w1 - 1]))


def _backward(sp: _Space, steps: list[Step], mnom: list, options, V_end, origin: tuple | None = None) -> _Values:
    """The backward pass in numpy: Vs[k] an array (state index × grid). The same rules and arithmetic as options() with
    the heat in levels (the reference: _backward_py), over every node of a step at once.
    What makes it fast (#109: 19 minutes a plan on a Home Assistant Green with a hot-water tank): in a step the next
    room and water depend on the heat, the room and the water only, not on the tank, the drop or the timers. So the
    physics are worked out once per (heat level, water node, room), and the next step's values are first interpolated
    along the tank and the drop (one weight per node there), then read per level for every tank node, drop and target
    state together, a whole row of them per point (the values are laid out point first, so a lookup copies one block of
    memory). An action's value depends on its target state and start-up step but not on the state it leaves:
    each distinct action is valued once, and every timer state takes the least of the actions it allows (+ the start
    cost). A Tank run is one more action per (compressor target, next run timer, source heat): its next run timer is 0
    where the step reaches the target (per tank node), and a house action from a run within its Minimum run time is
    allowed only where the run cannot go on or the room is below its hard minimum.
    origin (_start): only the states a plan from there can get to; None: all of them."""
    p, s = sp.p, sp.s
    trans, btrans, ridx, factors = _timers(sp)
    M, MB, ND, NW, G, R, A, blev, water = sp.M, sp.MB, sp.ND, sp.NW, sp.G, sp.R, sp.A, sp.blev, sp.water
    NT, TR, NB, tk = sp.NT, sp.TR, sp.NB, sp.tank
    # a point is (water node w, room i) at w · G + i; the values here have the axes (timer base, drop, tank, point)
    P = NW * G
    t_all, x_all = np.tile(np.asarray(sp.grid, REAL), NW), np.repeat(np.asarray(sp.XN, REAL), G)
    points = np.arange(P).reshape(NW, G)
    DL, TN, XN = np.asarray(sp.DL, REAL), np.asarray(sp.TN, REAL), np.asarray(sp.XN, REAL)
    lo, pen_lo, penalty = sp.lo, sp.pen_lo, s.below_min_penalty
    rise = _rise_np(p)
    wtab = _wtab_nodes(sp.wtab, sp.XN, G) if water else None
    source_room, flow_min, flow_max = s.source_room, s.flow_min, s.flow_max
    u, ninv = max(1e-6, p.emitter_u), 1.0 / max(0.5, p.emitter_n)
    fac = [factors(r) for r in range(R + 1)]

    # the actions as options() lists them: house (on, target timer base, start-up step, source heat) and Tank runs
    # ("tank", compressor and source target, next run timer, source heat); per timer base ((m · MB + mb) · TR + r) its
    # allowed ones with their start costs (1 a start, a Tank run's piece + 1: its valve switch) and whether a run
    # within its Minimum run time holds it (lock)
    acts, key_of, allow = [], {}, []

    def add(key):
        if key not in key_of:
            key_of[key] = len(acts)
            acts.append(key)
        return key_of[key]
    both = s.source_room or s.hybrid_parallel
    live = _live(sp, origin)                           # the timer states that can occur
    for m in range(M):
        for mb in range(MB):
            for rt in range(TR):
                lst, lock = [], 0 < rt < TR - 1
                if (m, mb, rt) not in live:
                    allow.append(lst)
                    continue
                for b in blev:
                    mb2 = btrans(mb, b > 0)
                    if mb2 is None:
                        continue
                    for on in (False, True):
                        m2, start = trans(m, on)
                        if m2 is None or (on and b > 0 and not both):
                            continue
                        lst.append((add((on, (m2 * MB + mb2) * TR, ridx(m2) if on else R, b)), 1.0 if start else 0.0, lock, None))
                m2, start = trans(m, True)
                if tk is not None and m2 is not None:
                    rn = rt + 1 if rt + 1 < TR - 1 else TR - 1
                    for b in blev:
                        mb2 = btrans(mb, b > 0)
                        if mb2 is None or (b > 0 and not both):
                            continue
                        lst.append((add(("tank", m2 * MB + mb2, rn, b)), (1.0 if start else 0.0) + (1.0 if rt == 0 else 0.0), False,
                                    "start" if rt == 0 else None if lock else "go"))
                allow.append(lst)
    groups: dict = {}                                  # (on, start-up step, source heat): its house actions, one stage for all
    for a, key in enumerate(acts):
        if key[0] != "tank":
            groups.setdefault((key[0], key[2], key[3]), []).append(a)
    tank_ids = [a for a, key in enumerate(acts) if key[0] == "tank"]

    def tank_at(y):
        """Per tank node its interpolation at the tank temperatures y: (node, fraction, penalty below the axis)."""
        j = np.where(y <= TN[0], 0, np.clip(np.searchsorted(TN, y, side="right") - 1, 0, NT - 2))
        f = np.where(y <= TN[0], 0.0, np.where(y >= TN[-1], 1.0, (y - TN[j]) / (TN[j + 1] - TN[j])))
        return j, f[:, None], np.where(y <= TN[0], (TN[0] - y) * pen_lo, 0.0)[:, None]

    def at_drop(W, d):
        """The values at the drop d (one per drop node)."""
        if ND == 1:
            return W
        y = np.clip(-d / A * (ND - 1), 0.0, ND - 1.0)
        j = np.minimum(y.astype(np.intp), ND - 2)
        f = (y - j)[:, None, None]
        return W[:, j] * (1 - f) + W[:, j + 1] * f

    @functools.lru_cache(maxsize=None)
    def pre(k):
        return _StepPre(p, s, A, steps[k], mnom[k], sp.cop_memo)

    def step(k, V, here=None, there=None):
        """The values at step k from those at step k + 1, both laid out as (timer base · drop · tank node, point); here:
        the area of step k to work out (_Reach), the rest INF, there: the area V holds; None when a point here can end
        outside there."""
        w0, w1, g0, g1 = there or (0, NW, 0, G)
        V = V.reshape(NB, ND, NT, NW, G)[:, :, :, w0:w1, g0:g1].reshape(NB, ND, NT, -1)
        gn, xn = g1 - g0, XN[w0:w1]
        sel = points[here[0]:here[1], here[2]:here[3]].ravel() if here else points.ravel()
        t0, x0, P = t_all[sel], x_all[sel], len(sel)
        left = False
        with np.errstate(all="ignore"):
            pr = pre(k)
            st = pr.st
            dt, price = st.dt_h, st.price
            V = np.minimum(V, BIG)
            COP = np.asarray(pr.cop, REAL)
            nq, nf = pr._nq, pr._nf
            d_on = pr.d_on(DL) if ND > 1 else np.zeros(1, REAL)
            d_off = pr.d_off(DL) if ND > 1 else d_on

            def cop(q, f):                             # _StepPre.cop_at
                y = np.clip((q - pr._q0) / pr._qspan * (nq - 1), 0.0, nq - 1.0)
                iq = np.minimum(y.astype(np.intp), nq - 2)
                fq = y - iq
                z = np.clip(f - pr.f0, 0.0, nf - 1.0)
                jf = np.minimum(z.astype(np.intp), nf - 2)
                ff = z - jf
                return ((COP[iq, jf] * (1 - ff) + COP[iq, jf + 1] * ff) * (1 - fq)
                        + (COP[iq + 1, jf] * (1 - ff) + COP[iq + 1, jf + 1] * ff) * fq)

            def stage(q, on, r, b):
                """options().stage for the heats q (levels × points) without the drop: (feasible, cost + tie-break, next
                room, next water excess); a stop's own electricity is left out (off or a Tank run: added by the caller)."""
                hf, ef = fac[r] if on else (1.0, 1.0)
                qe = q * hf
                b_room = b if source_room else 0.0
                qin = qe + (b - b_room)
                rs = rise(qin)
                if water:
                    x2, qroom = wtab(qin, sel) if dt == sp.wt_dt else _water_step_np(p, x0, qin, dt)
                    flow_end, f_cop = t0 + x2 + rs, t0 + 0.5 * (x0 + x2) + rs
                else:
                    x2 = np.where(qin > 0, (np.maximum(0.0, qin) / u) ** ninv, 0.0)   # water_steady
                    qroom = qin
                    flow_end = t0 + x2 + rs
                    f_cop = np.where(flow_end >= flow_min, flow_end, flow_min)
                top = s.boiler_flow_max if b - b_room > 0 and not on else flow_max
                pel = q / cop(q, f_cop) * ef + st.aux_on_kw if on else 0.0
                t2 = pr.a * t0 + pr.b * (qroom + b_room) + pr.c
                return (~((qin > 0) & (flow_end > top + 1e-9)),
                        price * pel * dt + pr.src_eur * b * dt + TIE_BREAK * (qin + b_room) * dt, t2, (t0 + x2) - t2)

            def value(W, cost, t2, x2, d2):
                """cost + the comfort + the next values W (point, action · drop · tank) at (t2, x2) for one heat level."""
                nonlocal left
                xg = (t2 - lo) / GRID_STEP
                i = np.clip(np.floor(xg), 0, G - 2).astype(np.intp)
                if there:
                    out = (i < g0) | (i > g1 - 2)
                    if NW > 1:
                        out |= (x2 < xn[0]) & (w0 > 0) | (x2 > xn[-1]) & (w1 < NW)
                    left = left or bool((out & (cost < BIG)).any())
                f = np.where(xg <= 0, 0.0, np.where(xg >= G - 1, 1.0, xg - i))
                tc = t2[:, None] + d2
                cc = (cost + np.where(xg <= 0, -xg * GRID_STEP * pen_lo, 0.0))[:, None] \
                    + penalty * (_soft_np(st.tmin - tc, pr.w_lo) + _soft_np(tc - st.tmax, pr.w_hi)) * dt
                i = np.clip(i - g0, 0, gn - 2)
                if NW > 1:
                    w = np.where(x2 <= 0, 0, np.clip(np.searchsorted(xn, x2, side="right") - 1, 0, len(xn) - 2))
                    fw = np.where(x2 <= 0, 0.0, np.where(x2 >= xn[-1], 1.0, (x2 - xn[w]) / (xn[w + 1] - xn[w])))
                    corners = ((0, (1 - f) * (1 - fw)), (1, f * (1 - fw)), (gn, (1 - f) * fw), (gn + 1, f * fw))
                    i = w * gn + i
                else:
                    corners = ((0, 1 - f), (1, f))
                v = None
                for off, wt in corners:
                    term = W.take(i + off, axis=0)
                    term *= wt[:, None]
                    v = term if v is None else np.add(v, term, out=v)
                v = v.reshape(P, -1, ND, NT)
                v += cc[:, None, :, None]
                return v.reshape(P, -1)

            if tk is not None:                         # options(): the tank's fall, whether a run may go on, the lock
                y1 = TN - (tk.fall[k] + tk.fall2[k] * np.maximum(0.0, TN - tk.target))
                gk, ty = tk.gain[k], tank_at(y1)
                can = (TN < tk.top - tk.below_k) if gk > 0 else np.zeros(NT, bool)
                free = (~can | (TN >= tk.target - tk.below_k))[None, :, None]
                if st.hmin is not None:
                    free = free | (t0 + DL[:, None] < st.hmin)[:, None, :]
                held = np.where(free, 0.0, INF)        # added to a house action a run holds
                late = {}                              # added to a Tank run outside the hot-water hours (options())
                if tk.start_ok is not None:
                    low = y1 < tk.floor + tk.rescue_k
                    if not tk.start_ok[k]:
                        late["start"] = np.where(low, tk.rescue_eur, INF)[None, :, None]
                    if not tk.go_ok[k]:
                        late["go"] = np.where(low, 0.0, INF)[None, :, None]
            AV = np.full((len(acts), ND, NT, P), INF, REAL)  # per action its value; INF: not feasible
            for (on, r, b), ids in groups.items():
                if on and pr.qhi <= 0:
                    continue
                d2 = d_on if on or b > 0 else d_off
                W = V[[acts[a][1] for a in ids]]
                if tk is not None:
                    j, f, below = ty
                    W = W[:, :, j] * (1 - f) + W[:, :, j + 1] * f + below
                W = at_drop(W, d2).reshape(-1, V.shape[-1]).T.copy()
                shape = (len(ids), ND, NT, P)
                if not on:
                    ok, cost, t2, x2 = stage(np.zeros(P, REAL), False, r, b)
                    AV[ids] = value(W, np.where(ok, cost + price * (s.off_kw + st.aux_off_kw) * dt, BIG), t2, x2, d2).T.reshape(shape)
                    continue
                Q = np.repeat(np.array(_levels(pr.qlo, pr.qhi))[:, None], P, axis=1)
                if len(Q) > 1:
                    first, last = stage(Q[0], True, r, b)[0], stage(Q[-1], True, r, b)[0]
                    part = first & ~last               # beyond the flow limit at full heat: also the highest feasible
                    if part.any():
                        ok_, bad = Q[0], Q[-1]
                        for _ in range(8):
                            mid = 0.5 * (ok_ + bad)
                            fm = stage(mid, True, r, b)[0]
                            ok_, bad = np.where(fm, mid, ok_), np.where(fm, bad, mid)
                        Q = np.vstack([Q, np.where(part, ok_, Q[0])])
                ok, cost, t2, x2 = stage(Q, True, r, b)
                cost, best = np.where(ok, cost, BIG), None
                for n in range(len(Q)):
                    if ok[n].any():
                        v = value(W, cost[n], t2[n], x2[n], d2)
                        best = v if best is None else np.minimum(best, v, out=best)
                if best is not None:
                    AV[ids] = best.T.reshape(shape)
            if tank_ids and can.any():                 # a Tank run: the house as off, the run's electricity, the tank
                y2 = y1 + gk
                reached = y2 >= tk.top
                frac = np.where(reached, (tk.top - y1) / gk, 1.0)
                j, f, below = tank_at(np.where(reached, tk.top, y2))
                tpel = (tk.pel0[k] + tk.pel1[k] * (TN - tk.target) + tk.pel2[k] * np.maximum(0.0, TN - tk.target)) * frac
                run_cost = (price * (tpel + st.aux_on_kw) * dt)[:, None]
                for a in tank_ids:
                    _, mm, rn, b = acts[a]
                    d2 = d_off if b <= 0 else d_on
                    ok, cost, t2, x2 = stage(np.zeros(P, REAL), False, R, b)
                    base = np.where(reached, mm * TR, mm * TR + rn)       # per tank node; (tank, drop, point) → (drop, tank, point)
                    W = (V[base, :, j].transpose(1, 0, 2) * (1 - f) + V[base, :, j + 1].transpose(1, 0, 2) * f + below)[None]
                    v = value(at_drop(W, d2).reshape(-1, V.shape[-1]).T.copy(), np.where(ok, cost, BIG), t2, x2, d2).T.reshape(ND, NT, P) + run_cost
                    AV[a] = np.where(can[:, None], v, INF)
            sc = START_TIE_KWH * price
            Vk = np.full((NB, ND, NT, P), INF, REAL)
            for sb, lst in enumerate(allow):
                for a, starts, lock, run in lst:
                    v = AV[a] + sc * starts if starts else AV[a]
                    if run is not None and run in late:
                        v = v + late[run]
                    np.minimum(Vk[sb], v + held if lock else v, out=Vk[sb])
            if tk is not None:
                Vk += np.asarray(_tank_floor_pen(sp, st), REAL)[:, None]
            Vk[Vk >= BIG / 1e3] = INF
            if left:
                return None
            if here:
                part, Vk = Vk, np.full((NB, ND, NT, NW * G), INF, REAL)
                Vk[..., sel] = part
            return Vk.reshape(-1, NW * G)
    return _Values(len(steps), np.asarray(V_end, REAL), step, (NB * ND, NW, NT, G), origin and _Reach(sp, pre), origin and origin[3:])


def _live(sp: _Space, start: tuple | None) -> set:
    """The timer states (heat pump, second heat source, Tank run) a plan from start can get to; None: all."""
    every = {(m, mb, rt) for m in range(sp.M) for mb in range(sp.MB) for rt in range(sp.TR)}
    if start is None:
        return every
    trans, btrans, _, _ = _timers(sp)
    on = sp.noff + sp.mon - 1                          # the forward pass' way out when nothing is allowed
    todo, seen = [start[:3]] + [(on, mb, 0) for mb in range(sp.MB)], set()
    while todo:
        m, mb, rt = at = todo.pop()
        if at in seen:
            continue
        seen.add(at)
        rn = min(rt + 1, sp.TR - 1)
        for b in (False, True) if sp.MB > 1 else (False,):
            mb2 = btrans(mb, b)
            if mb2 is None:
                continue
            for turn_on in (False, True):
                m2 = trans(m, turn_on)[0]
                if m2 is not None:
                    todo.append((m2, mb2, 0))
                    if turn_on and sp.tank is not None:
                        todo.append((m2, mb2, rn))
    return seen


def _start(sp: _Space, steps: list[Step], t0: float, on0: bool, b_on0: bool, d0: float, x0: float | None,
           run0: int | None) -> tuple:
    """The state the plan starts from: (heat pump timer, second heat source timer, Tank run timer, room, water excess)."""
    p, noff, mon, tk = sp.p, sp.noff, sp.mon, sp.tank
    rt = min(tk.run0, sp.TR - 1) if tk is not None and tk.run0 > 0 and sp.TR > 1 else 0
    x = x0 if (sp.water and x0 is not None) else (water_steady(p, qmin_at(p, unit_air(steps[0]), None, steps[0].rh, steps[0].t_reading)) if on0 else 2.0)
    if run0 is None:                                    # on or off long enough
        m = (noff + mon - 1) if on0 else (noff - 1)
    elif on0:                                           # run0 steps into the run (0: it starts with the first step)
        m = noff + min(run0 - 1, mon - 1) if run0 > 0 else noff - 1
    else:                                               # run0 steps off (0: it stops with the first step)
        m = min(run0 - 1, noff - 1) if run0 > 0 else noff + mon - 1
    mb = 0 if sp.MB == 1 else ((sp.bnoff + sp.bnon - 1) if b_on0 else (sp.bnoff - 1))
    return m, mb, rt, t0 - (min(0.0, d0) if sp.ND > 1 else 0.0), x


def _forward(sp: _Space, steps: list[Step], Vs, options, start: tuple, on0: bool, m0: float | None, d0: float,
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
        pr = _StepPre(p, sp.s, sp.A, st, tm, sp.cop_memo)
        if isinstance(Vs, _Values):
            Vs.near(k, pr, t, x)
        Vn = _Rows(np.asarray(Vs[k + 1], float))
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


def _plan_from(p: Params, s: Settings, sp: _Space, rows_out: list) -> Plan:
    """The Plan from the forward pass: one row per plan step and the totals."""
    _, _, ridx, _ = _timers(sp)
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
            "mode": "off" if q <= 0 else ("low" if _is_low(p, s, st, q) else "normal"),
            "cop": rnd(qe / pel, "cop") if q > 0 and pel > 0 else None, "start_ramp": q > 0 and r < R,
            "p_el": rnd(pel, "power_kw"), "price": rnd(st.price, "price"), "price_est": st.price_est, "cost": rnd(el + gas, "money"), "t_out": rnd(st.t_out, "temperature"),
            "t_air_unit": None if st.t_air_unit is None else rnd(st.t_air_unit, "temperature"),
            "t_reading": None if st.t_reading is None else rnd(st.t_reading, "temperature"),
            "t_reading_alt": None if st.t_reading_alt is None else rnd(st.t_reading_alt, "temperature"), "irr": round(st.irr), "wind": rnd(st.wind, "wind"),
            "hz": round(hz_at(p, q, unit_air(st), f, st.rh)) if q > 0 else 0,
            "rh": None if st.rh is None else round(st.rh),
            "t_mass": None if tm2 is None else rnd(tm2, "temperature"),
            "alt_sensor": alt_needed(s, st, q),
            "pump_lpm_plan": _round1((pump_choice(p, s, q, f, unit_air(st), st.rh, st.irr, st.wind) or (None,))[0])
                             if q > 0 and f is not None else None,
            "q_max": rnd(qmax_step(p, s, st), "power_kw"), "q_max_off": None if st.qmax_off is None else rnd(st.qmax_off, "power_kw"),
            "q_limit": None if st.q_limit is None else rnd(st.q_limit, "power_kw"),
            "p_limit": None if st.p_limit is None else rnd(st.p_limit, "power_kw"),
            "limit_by": list(st.limit_by) or None,
            "q_other": rnd(st.q_other, "power_kw") if st.q_other else 0.0,
            "hz_limit": None if st.q_limit is None else (round(hz_at(p, st.q_limit, unit_air(st), f, st.rh)) if st.q_limit > 0 else 0),
            **_max_rows(p, s, st),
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
    backward pass tries it in levels at most SEARCH_TOL apart (_levels), the forward pass then searches the best heat
    (golden section; the cost is convex in it: the electricity rises faster than the heat, the comfort penalty is
    convex), so the planned heat is not tied to levels and needs no averaging afterwards. The value between grid points,
    drop levels and water nodes is interpolated linearly. x0: the water excess now (None: steady for the heat now).
    tank: the hot-water tank (TankIn): its temperature one more state, a Tank run one more action (ADR-0012)."""
    if not steps:
        return Plan(message="no steps (prices or weather missing)")
    sp = _Space(p, s, steps, t0, tank)
    # the timers' states multiply (heat pump × second heat source × Tank run): long minimum times together make a plan that
    # takes too much memory and time (#141). No plan then, rather than a coarser one (owner, 25 Dec 2026)
    if sp.step_mb() > STEP_MB:
        return Plan(message=TOO_MANY)
    sp.p, sp.s, sp.wt_dt = p, s, steps[0].dt_h
    sp.cop_memo = {} if cop_memo is None else cop_memo
    sp.pen_lo = pen_lo = s.below_min_penalty * TERMINAL_HOURS
    vat = _value_at(sp, pen_lo)
    sp.wtab = wtab = _water_table(p, s, steps, sp.blev) if sp.water else None
    options = _make_options(p, s, sp, vat, wtab)
    ref_end = steps[-1].target - s.terminal_below
    room_end = [pen_lo * max(0.0, ref_end - t) for t in sp.grid]
    if tank is None:
        V_end = np.tile(np.array(room_end), (sp.NS, 1))
    else:
        # the tank at the horizon end: its shortfall below the target at the cost to reheat it (else the plan would
        # leave it empty), below the floor the floor's penalty as in a step
        fl = _tank_floor_pen(sp, steps[-1])
        te = [tank.end_k * max(0.0, tank.target - y) + fl[it] for it, y in enumerate(sp.TN)]
        V_end = np.tile(np.array(room_end) + np.array(te)[:, None], (sp.NS // sp.NT, 1))
    start = _start(sp, steps, t0, on0, b_on0, d0, x0, run0)
    Vs = _backward(sp, steps, mass_nominal(steps, m0), options, V_end, start if reach else None)
    rows_out = _forward(sp, steps, Vs, options, start, on0, m0, d0, hold_first)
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
        r = _heat(p, s, q, t, unit_air(st), st.rh, st.irr, st.wind)
        while r is None and q > 0:                     # emitters limit: back off
            q = max(0.0, q - BASELINE_BACKOFF)
            r = _heat(p, s, q, t, unit_air(st), st.rh, st.irr, st.wind)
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
    c = _cop_at(p, s, q, f, air, rh, irr, wind)
    return p.heat_loss * 24.0 / c * price
