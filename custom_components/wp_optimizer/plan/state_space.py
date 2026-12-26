"""The plan's state space: every situation the plan tells apart (room, heating water, drop after the heat stops, tank and
the minimum times' timers), how the timers go on, and which of them a plan can get to."""
from __future__ import annotations

import math

import numpy as np

from ..config import CFG
from ..models.house_model import Params, qmin_at, unit_air, water_mass, water_step
from .plan_types import Settings, Step, TankIn
from .step_physics import boiler_levels, rise_function, qmax_step

_P = CFG["plan"]
TERMINAL_HOURS = _P["terminal_hours"]  # end-of-horizon shortfall is weighted as this many hours
GRID_STEP = _P["grid_step"]          # K
REAL = np.float32                    # the values' numbers: half the memory of float64, a plan within 0.1 cent of its cost
WATER_NODES = _P["water_nodes"]      # K: the water's excess over the room at the plan's nodes (linear between), the
WATER_TOP_MIN = _P["water_top_min_k"]  # hottest at most what Max flow temperature allows, at least this (water_nodes)
WATER_NEAR_K = _P["water_near_k"]    # K: a node nearer to the hottest than this is left out
WT_X_STEP, WT_X_MAX, WT_Q_STEP = _P["water_table"]   # the water step's table: excess step and top (K), heat step (kW)
GRID_BELOW = _P["grid_below_k"]      # K: the grid reaches this far below the lowest (hard) minimum ...
GRID_ABOVE = _P["grid_above_k"]      # ... this far above the highest maximum ...
GRID_START = _P["grid_start_k"]      # ... and at least this far around the start temperature
DROP_LEVELS = CFG["plan"]["drop_levels"]          # levels of the drop after the heat stops (0 … −off_drop) in the plan


def water_nodes(p: Params, s: Settings, steps: list[Step], room: float) -> list[float]:
    """The plan's nodes of the water's excess over the room (K): WATER_NODES, but the hottest no warmer than the water
    may be: one more step at minimum load from there, in the warmest room of the grid, still stays within Max flow
    temperature, so a run can go on at every node. Until b46 it was always 24 K: above a maximum of 40 °C, so no run
    could go on there within its minimum on time, and through the interpolation between the nodes every start was
    impossible (#101). The nodes above the hottest are left out."""
    q = max(qmin_at(p, unit_air(st), None, st.rh, st.t_reading) for st in steps)
    dt, top = max(st.dt_h for st in steps), s.flow_max - room - rise_function(p)(q)
    lo, hi = WATER_TOP_MIN, WATER_NODES[-1]
    for _ in range(20):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if water_step(p, mid, q, dt)[0] <= top else (lo, mid)
    top_x = WATER_NODES[-1] if WATER_NODES[-1] - lo < 0.01 else lo
    return [x for x in WATER_NODES if x <= top_x - WATER_NEAR_K] + [top_x]


class StateSpace:
    """The plan's state space: the room grid, the heat pump's timer states (minimum off time, minimum on time and the
    start-up profile: s.ramp[j] = (heat fraction, electricity fraction) in step j after a start), the second heat
    source's timer states (hybrid), the drop levels after the heat stops and the water nodes (the heating water's
    excess over the room); with a tank (TankIn) also the Tank run timer and the tank temperature's nodes. A state
    index is base · NC + (jd · NW + w) · NT + it with the timer base (m · MB + mb) · TR + r and NC = ND · NW · NT; a
    value row has one value per grid point. Without a tank TR = NT = 1: the layout as before the tank.
    The run timer r: 0 no run, 1 … TR − 2 a run that may not pause yet (the Minimum run time), TR − 1 a run that may;
    a Minimum run time of one step needs none (TR = 1)."""

    def __init__(self, p: Params, s: Settings, steps: list[Step], t0: float, tank: TankIn | None = None):
        self.p, self.s = p, s
        self.pen_lo = s.below_min_penalty * TERMINAL_HOURS          # € per K below the grid, and below the tank's axis
        self.emitter_u, self.emitter_ninv = max(1e-6, p.emitter_u), 1.0 / max(0.5, p.emitter_n)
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
        self.blev = boiler_levels(s)
        self.bnoff = max(1, s.src_min_off_steps) if s.src_min_off_steps else self.noff   # the source's own timers
        self.bnon = max(1, s.src_min_on_steps) if s.src_min_on_steps else self.non       # (else the heat pump's)
        self.MB = (self.bnoff + self.bnon) if len(self.blev) > 1 else 1   # source states (1: no second heat source)
        self.A = max(0.0, p.off_drop)
        self.ND = max(2, int(DROP_LEVELS)) if self.A > 0 else 1
        self.DL = [-self.A * j / (self.ND - 1) for j in range(self.ND)] if self.ND > 1 else [0.0]
        self.water = water_mass(p) > 0
        self.XN = water_nodes(p, s, steps, self.grid[-1]) if self.water else [0.0]
        self.NW = len(self.XN)
        self.tank = tank
        self.TN = [float(v) for v in tank.nodes] if tank is not None else [0.0]
        self.NT = len(self.TN)
        n = max(1, int(tank.min_run_steps)) if tank is not None else 1
        self.TR = n + 1 if n > 1 else 1
        self.NB = self.M * self.MB * self.TR             # timer bases
        self.NC = self.ND * self.NW * self.NT            # continuous nodes per timer base
        self.NS = self.NB * self.NC

    def prepare(self, steps: list[Step], cop_memo: dict | None) -> None:
        """The tables for a plan's many look-ups (not made for a plan that turns out too large)."""
        self.wt_dt, self.cop_memo = steps[0].dt_h, {} if cop_memo is None else cop_memo
        self.wtab = water_table(self.p, self.s, steps, self.blev) if self.water else None

    def timer_base(self, m: int, mb: int, run: int) -> int:
        """The number of a timer state: heat pump, second heat source, Tank run."""
        return (m * self.MB + mb) * self.TR + run

    def step_mb(self) -> float:
        """MB of one step's values (a number per state and room temperature)."""
        return self.NB * self.ND * self.NW * self.NT * self.G * REAL().nbytes / 1e6


def timers(sp: StateSpace):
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


def tank_floor_penalty(sp: StateSpace, st: Step) -> list | None:
    """Per tank node the penalty (€) for the tank below the Tank floor during this step: the room's hard-limit slope
    (below_min_penalty per K·h). None without a tank."""
    tk = sp.tank
    if tk is None:
        return None
    return [sp.s.below_min_penalty * max(0.0, tk.floor - y) * st.dt_h for y in sp.TN]


def water_table(p: Params, s: Settings, steps: list[Step], blev: list[float]):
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
