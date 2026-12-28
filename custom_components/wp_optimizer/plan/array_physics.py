"""The step physics over whole arrays, for the backward pass: the same arithmetic as house_model.py and step_physics.py
have for one value (tests/test_plan_numpy.py compares the two)."""
from __future__ import annotations

import numpy as np

from ..models.house_model import WATER_EXCESS_MIN_K, WATER_SUBSTEPS, Params, water_mass
from .state_space import WT_Q_STEP, WT_X_STEP


def whole_and_rest(x, top: int):
    """(the whole part of these numbers, from 0 to top; what is left of them), in x's own precision."""
    whole = np.clip(np.floor(x), 0, top)
    return whole.astype(np.intp), x - whole


def rise_np(p: Params):
    """step_physics.rise_function over arrays (the same branches; between the table's heats np.interp)."""
    t, res, shift = p.loop_dt, p.water_resistance, p.water_shift
    if not t:
        return lambda q: np.where(q <= 0, 0.0, shift + res * q)
    keys, ds = np.array([r[0] for r in t], float), np.array([r[1] for r in t], float)
    (qa, da), (qz, dz) = t[0], t[-1]

    def rise(q):
        out = np.where(q >= qz, 0.5 * dz * q / qz, 0.5 * np.interp(q, keys, ds))
        out = np.where(q <= qa, 0.5 * da * q / qa if qa > 0 else 0.5 * da, out)
        return np.where(q <= 0, 0.0, out + shift + res * q)
    return rise


def water_table_np(wtab, XN, G: int):
    """state_space.water_table() over arrays for the plan's points, whose water excess is always a node (XN, each G
    points): the table read at the nodes once, then linear in the heat (the same clamps and bilinear weights)."""
    WTX, WTE = (np.array(a, XN.dtype) for a in wtab.tables)
    nX, nQ = WTX.shape[0] - 1, WTX.shape[1] - 1
    ia, fu = whole_and_rest(np.clip(XN / WT_X_STEP, 0.0, nX - 1e-9), nX - 1)
    fu = fu[:, None]
    tabs = [(T[ia] * (1 - fu) + T[ia + 1] * fu).ravel() for T in (WTX, WTE)]
    row = np.repeat(np.arange(len(XN)) * (nQ + 1), G)

    def tab(q, sel):
        ib, fv = whole_and_rest(np.clip(q / WT_Q_STEP, 0.0, nQ), nQ - 1)
        at = row[sel] + ib
        return [T[at] * (1 - fv) + T[at + 1] * fv for T in tabs]
    return tab


def water_step_np(p: Params, x, q_in, dt_h: float):
    """house_model.water_step over arrays (steps of another length than the table's)."""
    C, n, u, en = water_mass(p), max(1, WATER_SUBSTEPS), p.emitter_u, p.emitter_n
    h, e_sum = dt_h / n, 0.0
    for _ in range(n):
        g = en * u * np.maximum(x, WATER_EXCESS_MIN_K) ** (en - 1.0)
        xs = x + (q_in - np.where(x > 0, u * np.maximum(x, 0.0) ** en, 0.0)) / g
        x2 = xs + (x - xs) * np.exp(-g * h / C)
        x2 = np.where(x2 < 0, 0.0, x2)
        e_sum = e_sum + q_in * h - C * (x2 - x)
        x = x2
    return x, e_sum / dt_h


def soft_penalty_np(d, w: float):
    if w <= 1e-6:
        return np.where(d <= 0, 0.0, d)
    return np.where(d <= 0, 0.0, np.where(d <= w, d * d / (2 * w), d - w / 2))
