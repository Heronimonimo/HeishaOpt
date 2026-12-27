"""The plan's state space: every situation the plan tells apart, which is the room, the heating water, the drop after
the heat stops, the tank and the minimum times' timers (timers.py)."""
from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from ..config import CFG
from ..models.house_model import Params, water_mass, water_step
from .plan_types import Settings, Step, TankIn
from .step_physics import boiler_levels, qmax_step, qmin_step, rise_function
from .timers import Timers, TimerState

_P = CFG["plan"]
TERMINAL_HOURS = _P["terminal_hours"]  # end-of-horizon shortfall is weighted as this many hours
GRID_STEP = _P["grid_step"]          # K
# the values' numbers: half the memory of float64, a plan within 0.1 cent of its cost
REAL = np.float32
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
    q = max(qmin_step(p, st) for st in steps)
    dt, top = max(st.dt_h for st in steps), s.flow_max - room - rise_function(p)(q)
    lo, hi = WATER_TOP_MIN, WATER_NODES[-1]
    for _ in range(20):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if water_step(p, mid, q, dt)[0] <= top else (lo, mid)
    top_x = WATER_NODES[-1] if WATER_NODES[-1] - lo < 0.01 else lo
    return [x for x in WATER_NODES if x <= top_x - WATER_NEAR_K] + [top_x]


class State(NamedTuple):
    """One situation of a plan."""
    heat_pump: int                                     # the timers (Timers)
    source: int
    run: int
    room: float                                        # °C, without the drop
    excess: float                                      # K: the water over the room
    drop: float = 0.0                                  # K, ≤ 0: how far the room reads lower after the heat stopped
    tank: float = 0.0                                  # °C

    @property
    def timers(self) -> TimerState:
        return TimerState(*self[:3])


class StateSpace:
    """The nodes of everything the plan tells apart. A state index is a timer state's number (Timers.base) · NC + (drop
    level · NW + water node) · NT + tank node; a row of values has one value per room of the grid. NB timer states, ND
    drop levels, NW water nodes, NT tank nodes, G rooms, NC = ND · NW · NT, NS = NB · NC."""

    def __init__(self, p: Params, s: Settings, steps: list[Step], t0: float, tank: TankIn | None = None):
        self.p, self.s, self.tank = p, s, tank
        self.pen_lo = s.below_min_penalty * TERMINAL_HOURS          # € per K below the grid, and below the tank's axis
        self.emitter_u, self.emitter_ninv = max(1e-6, p.emitter_u), 1.0 / max(0.5, p.emitter_n)
        self.rise = rise_function(p)
        self.water = water_mass(p) > 0

        low = min(st.tmin if st.hmin is None else st.hmin for st in steps) - GRID_BELOW
        high = max(st.tmax for st in steps) + GRID_ABOVE
        self.lo, high = min(low, t0 - GRID_START), max(high, t0 + GRID_START)
        self.G = int(math.ceil((high - self.lo) / GRID_STEP)) + 1
        self.grid = [self.lo + i * GRID_STEP for i in range(self.G)]

        self.blev = boiler_levels(s)
        self.timers = Timers(s, len(self.blev) > 1, tank, self.water)
        self.A = max(0.0, p.off_drop)
        self.ND = max(2, int(DROP_LEVELS)) if self.A > 0 else 1
        self.DL = [-self.A * j / (self.ND - 1) for j in range(self.ND)] if self.ND > 1 else [0.0]
        self.XN = water_nodes(p, s, steps, self.grid[-1]) if self.water else [0.0]
        self.NW = len(self.XN)
        self.TN = [float(v) for v in tank.nodes] if tank is not None else [0.0]
        self.NT = len(self.TN)
        self.NB = self.timers.count
        self.NC = self.ND * self.NW * self.NT
        self.NS = self.NB * self.NC

    def prepare(self, steps: list[Step], cop_memo: dict | None) -> None:
        """The tables for a plan's many look-ups (not made for a plan that turns out too large)."""
        self.wt_dt, self.cop_memo = steps[0].dt_h, {} if cop_memo is None else cop_memo
        self.wtab = water_table(self.p, self.s, steps, self.blev) if self.water else None

    def step_mb(self) -> float:
        """MB of one step's values (a number per state and room temperature)."""
        return self.NB * self.ND * self.NW * self.NT * self.G * REAL().nbytes / 1e6


def floor_penalty(sp: StateSpace, st: Step, tank: float) -> float:
    """€: the penalty for a tank of this temperature below the Tank floor during this step: the room's hard-limit slope
    (below_min_penalty per K·h)."""
    return sp.s.below_min_penalty * max(0.0, sp.tank.floor - tank) * st.dt_h


def tank_floor_penalty(sp: StateSpace, st: Step) -> list | None:
    """floor_penalty() of every tank node, None without a tank."""
    return None if sp.tank is None else [floor_penalty(sp, st, node) for node in sp.TN]


def water_table(p: Params, s: Settings, steps: list[Step], blev: list[float]):
    """The water step is the same function of (water excess, heat in) in every step of the same length (the first
    step's): wtab(x, q) → (next excess, heat into the room), bilinear in a table. None without the water node."""
    from .array_physics import water_step_np           # here: array_physics needs this module
    dt = steps[0].dt_h
    qtop = max(max(qmax_step(p, s, st) for st in steps), 0.0) + (max(blev) if blev else 0.0) + 0.5
    WX = WT_X_STEP * np.arange(int(WT_X_MAX / WT_X_STEP) + 2.0)
    WQ = WT_Q_STEP * np.arange(int(qtop / WT_Q_STEP) + 2.0)
    tables = water_step_np(p, WX[:, None], WQ, dt)
    WTX, WTE = (table.tolist() for table in tables)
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

    wtab.tables = tables                               # for the numpy pass (water_table_np)
    return wtab
