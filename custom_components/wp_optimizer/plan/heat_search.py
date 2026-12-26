"""The best of the heats for many states at once: where each heat leads (LookUps), the values there (Table), and which
heats to read (HeatSearch)."""
from __future__ import annotations

from typing import NamedTuple

import numpy as np

from ..config import CFG
from . import native
from .options import BIG
from .state_space import REAL, StateSpace
from .step_values import StepValues

_P = CFG["plan"]
BATCH = 32768                          # numbers read at a time: 128 kB, within the cache of small processors too


class TankPlaces(NamedTuple):
    """Where the tank is after the step, per tank node before it."""
    node: np.ndarray                                   # the node below its temperature then ...
    share: np.ndarray                                  # ... the part of the way to the next (node, 1) ...
    below: np.ndarray                                  # ... and the penalty for ending below the axis, € (node, 1)


class LookUps(NamedTuple):
    """Where each (level · points + point) ends in a Table, and its cost up to there."""
    at: np.ndarray                                     # the lowest corner's row
    corners: tuple                                     # the corners' rows from there ...
    weights: np.ndarray                                # ... and their weights (…, corner)
    cost: np.ndarray                                   # (…, drop)
    points: int


class Table:
    """The values after the step where a group of actions leads: a row per point after the step, a column per (drop,
    action, tank node) before it, with the drop's and the tank's own change in the step already in it. Equal columns are
    kept, and read, once: many timer states are worth the same."""

    def __init__(self, sp: StateSpace, after: StepValues, bases, tank: TankPlaces | None, drops, alive=None):
        """bases: per (action, tank node) the timer base; tank: where the tank goes (None: no tank); drops: per
        drop level the next one."""
        self.drops = drops
        node, share, below = tank if tank is not None else (np.zeros(1, np.intp), None, None)
        first = (bases[None] * sp.ND + np.arange(sp.ND)[:, None, None]) * sp.NT + node       # (drop, action, tank node)
        if share is None:
            (at,), which = _distinct(after.place[first])
            rows = after.rows[at]
        else:
            nodes = np.broadcast_to(np.arange(sp.NT), first.shape)
            low, high, none = after.place[first], after.place[first + 1], len(after.rows) - 1
            dead = (low == none) & (high == none)
            if alive is not None:
                dead |= ~alive
            (at, low, high), which = _distinct(np.where(dead, 0, nodes), np.where(dead, none, low),
                                               np.where(dead, none, high))
            if native.LIB:
                rows = native.blend(after.rows, low, high, share[at], below[at])
            else:
                rows = after.rows[low] * (1 - share[at]) + after.rows[high] * share[at] + below[at]
        self.drop_ends = [0, len(rows)]
        if sp.ND > 1:
            y = np.clip(-drops / sp.A * (sp.ND - 1), 0.0, sp.ND - 1.0)
            j = np.minimum(y.astype(np.intp), sp.ND - 2)
            f = (y - j)[:, None]
            levels = np.broadcast_to(np.arange(sp.ND)[:, None, None], which.shape)
            (at, low, high), which = _distinct(levels, which[j], which[j + 1])
            rows = native.blend(rows, low, high, f[at]) if native.LIB else rows[low] * (1 - f[at]) + rows[high] * f[at]
            self.drop_ends = np.searchsorted(at, np.arange(sp.ND + 1)).tolist()
        self.which = which                             # (drop, action, tank node): its column
        self.values = native.transpose(rows) if native.LIB else rows.T.astype(REAL, order="C")
        self.columns = self.values.shape[1]
        self.batch = max(1, BATCH // self.columns)
        self.buffers = np.empty((2, self.batch, self.columns), REAL)

    def read(self, look: LookUps, places):
        """The values (at most a batch) at these places of look; valid until the next read."""
        out, term = self.buffers[:, :len(places)]
        at, weights, cost = look.at[places], look.weights[places], look.cost[places]
        for c, corner in enumerate(look.corners):
            to = term if c else out
            self.values.take(at + corner, axis=0, out=to, mode="clip")
            to *= weights[:, c:c + 1]
            if c:
                out += term
        for drop, (a, b) in enumerate(zip(self.drop_ends, self.drop_ends[1:])):
            out[:, a:b] += cost[:, drop:drop + 1]
        return out

    def read_all(self, look: LookUps):
        """The values of every point at the first level (point, column)."""
        if native.LIB:
            return native.best(self, look, 1, 1, 1, BIG * 1e6)
        found = np.empty((look.points, self.columns), REAL)
        for a in range(0, look.points, self.batch):
            places = np.arange(a, min(look.points, a + self.batch))
            found[a:a + len(places)] = self.read(look, places)
        return found

    def spread(self, found):
        """From (point, column) to (drop, action, tank node, point)."""
        return native.spread(found, self.which) if native.LIB else found.T[self.which]


def _distinct(*keys):
    """(the distinct combinations of these whole numbers, sorted; per element its combination)."""
    size = [int(key.max()) + 1 for key in keys]
    code = np.ravel_multi_index(keys, size)
    found, which = np.unique(code, return_inverse=True)
    return np.unravel_index(found, size), which.reshape(code.shape)


class HeatSearch:
    """Per point and column the least value over the heats, without reading them all. Over the heats a value falls and
    rises, mostly with one valley, at about the same heat for all columns. A sample of the columns, read at every
    STRIDE-th heat, gives each point's best heat and its other valleys. All columns are read at the best, then at the
    others and both ends, and on from each heat that made a column better."""
    STRIDE = _P["search_stride"]
    FEW = _P["search_sample"]                          # a table with no more columns is read at every heat

    def __init__(self, table: Table, look: LookUps):
        self.table, self.look = table, look
        self.levels = len(look.at) // look.points

    def best(self):
        """(point, column)."""
        if native.LIB:
            return native.best(self.table, self.look, self.levels, self.STRIDE, self.FEW, BIG)
        n = self.look.points
        self.found = np.full((n, self.table.columns), BIG, REAL)
        self.done = np.zeros((self.levels, n), bool)
        if self.levels <= self.STRIDE + 1 or self.table.columns <= self.FEW:
            self._read(np.ones((self.levels, n), bool))
        else:
            for places in self._valleys():
                self._read(places)
        return self.found

    def _read(self, todo) -> None:
        """Read these (level, point), and on from each that made a column better."""
        todo &= ~self.done
        while todo.any():
            for level in range(self.levels):
                points = np.flatnonzero(todo[level])
                if points.size:
                    self.done[level, points] = True
                    todo[level] = False
                    better = points[self._try(level, points)]
                    for beside in (level - 1, level + 1):
                        if 0 <= beside < self.levels and better.size:
                            todo[beside, better] = ~self.done[beside, better]

    def _try(self, level: int, points):
        """Read these points at a level and keep the lesser values; whether any column of a point got better."""
        better = np.empty(len(points), bool)
        for a in range(0, len(points), self.table.batch):
            some = points[a:a + self.table.batch]
            new = self.table.read(self.look, level * self.look.points + some)
            old = self.found[some]
            better[a:a + len(some)] = (new < old).any(axis=1)
            self.found[some] = np.minimum(old, new, out=old)
        return better

    def _valleys(self):
        """(level, point), twice: the sample's best heat, and all its valleys and both ends."""
        table, look, n = self.table, self.look, self.look.points
        # over all drops, timers and tank nodes
        columns = np.linspace(0, table.columns - 1, self.FEW).astype(np.intp)
        drop = np.searchsorted(table.drop_ends, columns, side="right") - 1
        few = table.values[:, columns]
        levels = np.arange(0, self.levels, self.STRIDE)
        places = (levels[:, None] * n + np.arange(n)).ravel()
        at, weights = look.at[places], look.weights[places]
        v = look.cost[places][:, drop]
        for c, corner in enumerate(look.corners):
            v += few[at + corner] * weights[:, c:c + 1]
        v = v.reshape(len(levels), n, -1)
        low = np.ones(v.shape, bool)
        low[1:] &= v[1:] < v[:-1]
        low[:-1] &= v[:-1] <= v[1:]
        best, valleys = np.zeros((self.levels, n), bool), np.zeros((self.levels, n), bool)
        best[levels[np.median(v.argmin(axis=0), axis=1).astype(np.intp)], np.arange(n)] = True
        valleys[levels] = low.any(axis=2)
        valleys[1:-1] |= valleys[:-2] | valleys[2:]                # the lowest place may lie between two that were read
        valleys[[0, -1]] = True
        return best, valleys
