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
    """Where some places (a heat from a point) end in a Table, and their cost up to there."""
    at: np.ndarray                                     # the lowest corner's row
    corners: tuple                                     # the corners' rows from there ...
    weights: np.ndarray                                # ... and their weights (corner, place)
    cost: np.ndarray                                   # (drop, place)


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

    def read(self, look: LookUps, places=slice(None)):
        """The values of these places (place, column), a batch at a time (within the processor's cache)."""
        at, weights, costs = look.at[places], look.weights[:, places], look.cost[:, places]
        out, corners = np.empty((len(at), self.columns), REAL), np.array(look.corners)
        room = np.empty((min(self.batch, len(out)), len(corners), self.columns), REAL)
        for a in range(0, len(out), self.batch):
            b = a + self.batch
            some = out[a:b]
            near = self.values.take(at[a:b, None] + corners, axis=0, out=room[:len(some)], mode="clip")
            np.einsum("cp,pcv->pv", weights[:, a:b], near, out=some)
            for cost, first, last in zip(costs, self.drop_ends, self.drop_ends[1:]):
                some[:, first:last] += cost[a:b, None]
        return out

    def sample(self, look: LookUps, columns):
        """The values of a few columns (column, place)."""
        few, drop = self.values[:, columns].T.copy(), np.searchsorted(self.drop_ends, columns, side="right") - 1
        out = look.cost[drop]
        for corner, weight in zip(look.corners, look.weights):
            term = few.take(look.at + corner, axis=1, mode="clip")
            term *= weight
            out += term
        return out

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
    """Per point and column the least value over the heats, without trying them all. In a room too cold full heat is the
    best for every drop, timer and tank, in one too warm minimum load; only in the few rooms between the two the best
    heat lies between, and differs. A sample shows which points are settled at an end: they are read there, once. The
    others are read at the best heats of a few columns, and on from each heat that is a column's best."""
    STRIDE = _P["search_stride"]
    ROOMS = _P["search_rooms"]
    LITTLE = 2000                                      # with no more heats and points all are read

    def __init__(self, table: Table, look, top, heats: int, rooms: int):
        """look(heat, point): the LookUps of these, by their numbers; top: per point its highest heat; heats: how many
        there are; rooms: the points of a water node."""
        self.table, self.look, self.top, self.heats, self.rooms = table, look, top, heats, rooms
        # every drop, the first and the last timer, the tank at both ends and just above the lowest nodes
        tanks = table.which.shape[2]
        self.few = np.unique(table.which[:, [0, -1]][:, :, [0, min(2, tanks - 1), tanks - 1]])

    def best(self):
        """(point, column)."""
        n = len(self.top)
        if self.heats <= self.STRIDE + 1 or self.heats * n <= self.LITTLE:
            return self._all(np.arange(n))
        low, high = self._ends()
        settled, band = np.flatnonzero(low | high), np.flatnonzero(~(low | high))
        # the settled points at their end, then the others at every heat
        heat, point = np.indices((self.heats, len(band))).reshape(2, -1)
        look = self.look(np.r_[np.where(low, 0, self.top)[settled], heat], np.r_[settled, band[point]])
        found = np.empty((n, self.table.columns), REAL)
        found[settled] = self.table.read(look, slice(len(settled)))
        if band.size:
            rest = LookUps(look.at[len(settled):], look.corners, look.weights[:, len(settled):], look.cost[:, len(settled):])
            found[band] = self._around(rest, self.top[band])
        return found

    def _all(self, points):
        """The least of every heat."""
        heat, point = np.indices((self.heats, len(points))).reshape(2, -1)
        return self.table.read(self.look(heat, points[point])).reshape(self.heats, len(points), -1).min(axis=0)

    def _ends(self):
        """Per point whether all columns have their best heat at minimum load, and at the highest heat: where a sampled
        room on both sides has it, at a few heats and columns."""
        rooms = np.arange(0, self.rooms + self.ROOMS - 1, self.ROOMS).clip(max=self.rooms - 1)       # the last one too
        some = (np.arange(0, len(self.top), self.rooms)[:, None] + rooms).ravel()
        top, steps = self.top[some], np.r_[0, 1, np.arange(self.STRIDE, self.heats, 2 * self.STRIDE)]
        heat = np.concatenate([np.minimum(steps[:, None], np.maximum(top - 2, 0)), np.maximum(top - 1, 0)[None], top[None]])
        v = self.table.sample(self.look(heat.ravel(), np.tile(some, len(heat))), self.few).reshape(-1, *heat.shape)
        possible = (v[:, 0] < BIG / 1e3).all(axis=0)
        left = np.arange(self.rooms) // self.ROOMS
        right = (np.arange(self.rooms) + self.ROOMS - 1) // self.ROOMS
        for k in (0, -1):
            end = ((v[:, k:k + 1 or None] <= v).all(axis=(0, 1)) & possible).reshape(-1, len(rooms))
            yield (end[:, left] & end[:, right]).ravel()

    def _around(self, look: LookUps, top):
        """All columns of these points around the best heats of a few of them, and on from each that is one's best."""
        n, each = len(top), np.arange(len(top))
        heats = np.minimum(np.r_[np.arange(0, self.heats, self.STRIDE), self.heats][:, None], top)
        places = (heats * n + each).ravel()
        v = self.table.sample(LookUps(look.at[places], look.corners, look.weights[:, places], look.cost[:, places]), self.few)
        best = heats[v.reshape(-1, *heats.shape).argmin(axis=1), each]
        todo, done = np.zeros((n, self.heats), bool), np.arange(self.heats) > top[:, None]
        for beside in (-1, 0, 1):
            todo[each, np.clip(best + beside, 0, top)] = True
        values = np.full((n, self.table.columns), BIG, REAL)
        while todo.any():
            done |= todo
            count = todo.sum(axis=1)
            point, heat = np.nonzero(todo)
            turn = np.arange(len(point)) - np.repeat(np.cumsum(count) - count, count)
            order = np.lexsort((-count[point], turn))
            point, heat, turn = point[order], heat[order], turn[order]
            new = self.table.read(look, heat * n + point)
            a = 0
            for size in np.bincount(turn):
                some = point[a:a + size]
                values[some] = np.minimum(values[some], new[a:a + size])
                a += size
            best = (new == values[point]).any(axis=1)
            todo[:] = False
            point, heat = point[best], heat[best]
            for beside in (-1, 1):
                todo[point, np.clip(heat + beside, 0, top[point])] = True
            todo &= ~done
        return values
