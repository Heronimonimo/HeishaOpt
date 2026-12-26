"""The best of the heats for many states at once: where each heat leads (LookUps), the values there (Table), and which
heats to read (HeatSearch)."""
from __future__ import annotations

from typing import NamedTuple

import numpy as np

from ..config import CFG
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

    def __init__(self, sp: StateSpace, after: StepValues, bases, tank: TankPlaces | None, drops):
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
            (at, low, high), which = _distinct(nodes, after.place[first], after.place[first + 1])
            rows = _between(after.rows, low, high, share[at])
            rows += below[at]
        self.drop_ends = [0, len(rows)]
        if sp.ND > 1:
            y = np.clip(-drops / sp.A * (sp.ND - 1), 0.0, sp.ND - 1.0)
            j = np.minimum(y.astype(np.intp), sp.ND - 2)
            f = (y - j)[:, None]
            levels = np.broadcast_to(np.arange(sp.ND)[:, None, None], which.shape)
            (at, low, high), which = _distinct(levels, which[j], which[j + 1])
            rows = _between(rows, low, high, f[at])
            self.drop_ends = np.searchsorted(at, np.arange(sp.ND + 1)).tolist()
        self.which = which                             # (drop, action, tank node): its column
        self.values = rows.T.astype(REAL, order="C")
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

    def least(self, look: LookUps):
        """The least value over all the levels (point, column)."""
        found = np.full((look.points, self.columns), BIG, REAL)
        every, some = np.arange(len(look.at)).reshape(-1, look.points), max(1, self.batch // look.points)
        for a in range(0, look.points, self.batch):
            part = found[a:a + self.batch]
            for level in range(0, len(every), some):
                places = every[level:level + some, a:a + self.batch]
                for values in self.read(look, places.ravel()).reshape(*places.shape, -1):
                    np.minimum(part, values, out=part)
        return found

    def per_action(self, found):
        """From (point, column) to (drop, tank node, point) per action; each valid until the next."""
        found, out = found.T.copy(), None
        for which in self.which.transpose(1, 0, 2):
            out = found.take(which, axis=0, out=out, mode="clip")
            yield out


def _between(rows, low, high, share):
    """rows[low] · (1 − share) + rows[high] · share, a few rows at a time (within the processor's cache)."""
    share = np.asarray(share, REAL)
    out = np.empty((len(low), rows.shape[1]), REAL)
    batch = max(1, BATCH // rows.shape[1])
    room = np.empty((batch, rows.shape[1]), REAL)
    for a in range(0, len(low), batch):
        b = a + batch
        first, second, part = out[a:b], room[:len(low[a:b])], share[a:b]
        rows.take(low[a:b], axis=0, out=first, mode="clip")
        rows.take(high[a:b], axis=0, out=second, mode="clip")
        first *= 1 - part
        second *= part
        first += second
    return out


def _distinct(*keys):
    """(the distinct combinations of these whole numbers, sorted; per element its combination)."""
    size = [int(key.max()) + 1 for key in keys]
    code = np.ravel_multi_index(keys, size)
    found, which = np.unique(code, return_inverse=True)
    return np.unravel_index(found, size), which.reshape(code.shape)


class HeatSearch:
    """Per point and column the least value over the heats, without reading them all where that is much. Over the heats
    a value falls and rises, mostly with one valley, at about the same heat for all columns. A sample of the columns,
    read at every STRIDE-th heat, gives each point's best heat and its other valleys. All columns are read at the best,
    then at the others and both ends, and on from each heat that made a column better."""
    STRIDE = _P["search_stride"]
    FEW = _P["search_sample"]
    MUCH = _P["search_above"]                          # numbers: fewer are read faster than looked through

    def __init__(self, table: Table, look: LookUps):
        self.table, self.look = table, look
        self.levels = len(look.at) // look.points

    def best(self):
        """(point, column)."""
        n = self.look.points
        if self.levels <= self.STRIDE + 1 or self.levels * n * self.table.columns < self.MUCH:
            return self.table.least(self.look)
        self.found = np.full((n, self.table.columns), BIG, REAL)
        self.done = np.zeros((self.levels, n), bool)
        for places in self._valleys():
            self._read(places)
        return self.found

    def _read(self, todo) -> None:
        """Read these (level, point), and on from each that made a column better. All points at once, each at the lowest
        level it still has to read: a few large reads instead of many small ones."""
        n = self.look.points
        todo &= ~self.done
        while (points := np.flatnonzero(todo.any(axis=0))).size:
            levels = todo[:, points].argmax(axis=0)
            self.done[levels, points] = True
            todo[levels, points] = False
            better = self._try(levels * n + points, points)
            levels, points = levels[better], points[better]
            for beside in (levels - 1, levels + 1):
                there = (beside >= 0) & (beside < self.levels)
                at = beside[there], points[there]
                todo[at] = ~self.done[at]

    def _try(self, places, points):
        """Read each of these points at its place and keep the lesser values; whether any column of it got better."""
        better = np.empty(len(points), bool)
        for a in range(0, len(points), self.table.batch):
            some = points[a:a + self.table.batch]
            new = self.table.read(self.look, places[a:a + self.table.batch])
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
        at, weights = (a.reshape(self.levels, n, -1)[::self.STRIDE] for a in (look.at, look.weights))
        v = look.cost.reshape(self.levels, n, -1)[::self.STRIDE].take(drop, axis=2)
        for c, corner in enumerate(look.corners):
            term = few.take(at[..., 0] + corner, axis=0, mode="clip")
            term *= weights[..., c:c + 1]
            v += term
        low = np.ones(v.shape, bool)
        low[1:] &= v[1:] < v[:-1]
        low[:-1] &= v[:-1] <= v[1:]
        best, valleys = np.zeros((self.levels, n), bool), np.zeros((self.levels, n), bool)
        best[levels[np.median(v.argmin(axis=0), axis=1).astype(np.intp)], np.arange(n)] = True
        valleys[levels] = low.any(axis=2)
        valleys[1:-1] |= valleys[:-2] | valleys[2:]                # the lowest place may lie between two that were read
        valleys[[0, -1]] = True
        return best, valleys
