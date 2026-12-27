"""The best of the heats for many states at once: where each heat leads (LookUps), the values there (Table), and which
heats to read (HeatSearch)."""
from __future__ import annotations

import copy
from typing import NamedTuple

import numpy as np

from ..config import CFG
from .state_space import REAL, StateSpace
from .step_values import StepValues

_P = CFG["plan"]
BATCH = 65536                          # numbers read at a time: 256 kB, within the cache of small processors too


class TankPlaces(NamedTuple):
    """Where the tank is after the step, per tank node before it."""
    node: np.ndarray                                   # the node below its temperature then ...
    share: np.ndarray                                  # ... the part of the way to the next (node, 1) ...
    below: np.ndarray                                  # ... and the penalty for ending below the axis, € (node, 1)


class LookUps(NamedTuple):
    """Where some places (a heat from a point) end in a Table, and their cost up to there."""
    at: np.ndarray                                     # the lowest corner's row
    corners: tuple                                     # the corners' rows from there ...
    weights: np.ndarray                                # ... and their weights (corner, place)
    cost: np.ndarray                                   # (drop, place)

    def part(self, places) -> LookUps:
        return LookUps(self.at[places], self.corners, self.weights[:, places], self.cost[:, places])


class Table:
    """The values after the step where a group of actions leads, with the drop's and the tank's own change in the step
    already in them: a row per point after the step, a column per (drop, kind) before it. A kind: (action, tank node)
    pairs that are worth the same at every drop, as those of many timer states are; it is kept, and read, once."""

    def __init__(self, sp: StateSpace, after: StepValues, bases, tank: TankPlaces | None, drops):
        """bases: per (action, tank node) the timer base; tank: where the tank goes (None: no tank); drops: per
        drop level the next one."""
        self.drops = drops
        node, share, below = tank or (np.zeros(1, np.intp), np.zeros((1, 1)), np.zeros((1, 1)))
        first = (bases[None] * sp.ND + np.arange(sp.ND)[:, None, None]) * sp.NT + node     # (drop, action, tank node)
        nodes = np.broadcast_to(np.arange(sp.NT), first.shape)
        (at, *tanks), which = _distinct(nodes, after.place[first], after.place[first + (sp.NT > 1)])
        kinds, self.which = _distinct(*which)                      # (action, tank node): its kind
        # a value lies between two drop levels and two tank nodes: the rows of these four, with their weights
        y = np.clip(-drops * (sp.ND - 1) / (sp.A or 1.0), 0.0, sp.ND - 1.0)
        j = np.minimum(y.astype(np.intp), max(sp.ND - 2, 0))
        near = np.array(kinds)[[j, np.minimum(j + 1, sp.ND - 1)]]                            # (2, drop, kind)
        rows, up, share = np.array(tanks)[:, near], (y - j)[:, None], share[at[near[0]], 0]
        weights = np.array([[(1 - share) * (1 - up), (1 - share) * up], [share * (1 - up), share * up]], REAL)
        self.values = _mixed(after.rows, rows.reshape(4, -1), weights.reshape(4, -1),
                             below[at[near[0]], 0].reshape(1, -1).astype(REAL)).T.copy()

    def only(self, kinds) -> Table:
        """A small copy with a few of the kinds."""
        few = copy.copy(self)
        rows = len(self.values)
        few.values = self.values.reshape(rows, len(self.drops), -1)[:, :, kinds].reshape(rows, -1)
        return few

    def read(self, look: LookUps):
        """The values of these places (place, column)."""
        return _mixed(self.values, look.at + np.array(look.corners)[:, None], look.weights, look.cost)


def per_action(table: Table, found, cost=None):
    """From found (point, column) to (drop, tank node, point) per action, plus this cost (tank node, 1); each valid
    until the next."""
    kinds, shape = table.which, (len(table.drops), -1, len(found))
    del table                                          # free before there are two of the values found
    found, out = found.T.copy().reshape(shape), None
    for which in kinds:
        out = found.take(which, axis=1, out=out, mode="clip")
        if cost is not None:
            out += cost
        yield out


def _mixed(rows, at, weights, cost):
    """Per place the sum of some rows with their weights (row, place), and the place's cost: (drop, place), for each
    drop's part of the columns. A batch at a time, within the processor's cache."""
    out = np.empty((at.shape[1], rows.shape[1]), REAL)
    batch = max(1, BATCH // (len(at) * rows.shape[1]))
    room = np.empty((min(batch, len(out)), len(at), rows.shape[1]), REAL)
    for a in range(0, len(out), batch):
        b = a + batch
        some = out[a:b]
        near = rows.take(at[:, a:b].T, axis=0, out=room[:len(some)], mode="clip")
        np.einsum("cp,pcv->pv", weights[:, a:b], near, out=some)
        some = some.reshape(len(some), len(cost), -1)
        some += cost[:, a:b].T[..., None]
    return out


def _distinct(*keys):
    """(the distinct combinations of these whole numbers, sorted; per element its combination)."""
    size = [int(key.max()) + 1 for key in keys]
    code = np.ravel_multi_index(keys, size)
    found, which = np.unique(code, return_inverse=True)
    return np.unravel_index(found, size), which.reshape(code.shape)


class HeatSearch:
    """Per point and column the least value over the heats, without reading them all. In a room too cold full heat is
    the best for every drop, timer and tank, in one too warm minimum load; only in the few rooms between the best heat
    lies between them too, and differs. What a point is worth never depends on the other points: the values must come
    out the same when they are made again for a smaller area (values.py)."""
    STRIDE = _P["search_stride"]

    def __init__(self, table: Table, look, top, heats: int):
        """look(heat, point): the LookUps of these, by their numbers; top: per point its highest heat; heats: how many
        there are."""
        self.table, self.look, self.top, self.heats = table, look, top, heats

    def best(self):
        """(point, column)."""
        n, points = len(self.top), np.arange(len(self.top))
        steps = self._steps()
        look = self.look(steps.ravel(), np.tile(points, len(steps)))
        # settled: an end is the best of these for the first and last timer and tank node, at every drop
        few = self.table.only(np.unique(self.table.which[[0, -1]][:, [0, -1]]))
        v = few.read(look).reshape(*steps.shape, -1)
        least = v.min(axis=0)
        low, high = (v[0] <= least).all(axis=1), (v[-1] <= least).all(axis=1)
        settled, rest = np.flatnonzero(low | high), np.flatnonzero(~(low | high))
        found = np.empty((n, self.table.values.shape[1]), REAL)
        found[settled] = self.table.read(look.part(np.where(low, 0, (len(steps) - 1) * n)[settled] + settled))
        if rest.size:
            v = self.table.read(look.part((np.arange(len(steps))[:, None] * n + rest).ravel()))
            self._between(steps[:, rest], v.reshape(len(steps), len(rest), -1), rest, found)
        return found

    def _steps(self):
        """The heats to look at first (step, point), rising: every few, and beside both ends."""
        inner = np.array([0, 1, *range(self.STRIDE, self.heats, self.STRIDE)])[:, None]
        return np.concatenate([np.minimum(inner, np.maximum(self.top - 2, 0)), [np.maximum(self.top - 1, 0), self.top]])

    def _between(self, steps, v, points, found) -> None:
        """Find these points: the best of their steps (step, point, column), and of the heats between each step that is
        a column's best and the ones beside it."""
        values, heat = v.min(axis=0), np.arange(self.heats)[:, None, None]
        best = (v == values).any(axis=2)
        beside = best[:-1] | best[1:]
        todo = ((heat > steps[:-1]) & (heat < steps[1:]) & beside).any(axis=1)                # (heat, point)
        # the first heat of every point, then the second of those with more ...: each for the first so many points
        count = todo.sum(axis=0)
        order = np.argsort(-count, kind="stable")
        points, values, count = points[order], values[order], count[order]
        point, heat = np.nonzero(todo.T[order])
        turn = np.arange(count[0])[:, None]
        by_turn = (np.cumsum(count) - count + turn)[turn < count]
        new, a = self.table.read(self.look(heat[by_turn], points[point[by_turn]])), 0
        for size in (turn < count).sum(axis=1).tolist():
            np.minimum(values[:size], new[a:a + size], out=values[:size])
            a += size
        found[points] = values
