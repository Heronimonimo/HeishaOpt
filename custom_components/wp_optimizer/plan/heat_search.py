"""The best of the heats for many states at once: where each heat leads (LookUps), the values there (Table), and which
heats to read (HeatSearch)."""
from __future__ import annotations

import copy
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

    def only(self, columns) -> Table:
        """A small copy with a few of the columns."""
        few = copy.copy(self)
        few.values, few.drop_ends = self.values.take(columns, axis=1), np.searchsorted(columns, self.drop_ends).tolist()
        few.columns, few.batch = len(columns), BATCH // len(columns)
        return few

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
    others are read near the best heats of a few columns, and on from there where another column's best is at the edge."""
    STRIDE = _P["search_stride"]
    ROOMS = _P["search_rooms"]
    TANKS = _P["search_tanks"]
    LITTLE = 2000                                      # with no more heats and points all are read ...
    NARROW = 50000                                     # ... and with no more values

    def __init__(self, table: Table, look, top, heats: int, rooms: int):
        """look(heat, point): the LookUps of these, by their numbers; top: per point its highest heat; heats: how many
        there are; rooms: the points of a water node."""
        self.table, self.look, self.top, self.heats, self.rooms = table, look, top, heats, rooms
        # every drop, the first and the last timer; the best heat depends on a tank that needs a run soon, on others hardly
        self.few = table.only(np.unique(table.which[:, [0, -1]][:, :, [*range(table.which.shape[2])[:self.TANKS], -1]]))

    def best(self):
        """(point, column)."""
        n = len(self.top)
        if self.heats * n <= self.LITTLE:
            heat, point = np.indices((self.heats, n)).reshape(2, -1)
            return self._every(self.look(heat, point), n)
        low, high = self._ends()
        settled, band = np.flatnonzero(low | high), np.flatnonzero(~(low | high))
        # the settled points at their end, then the others at every heat
        heat, point = np.indices((self.heats, len(band))).reshape(2, -1)
        look = self.look(np.concatenate([np.where(low, 0, self.top)[settled], heat]), np.concatenate([settled, band[point]]))
        found = np.empty((n, self.table.columns), REAL)
        found[settled] = self.table.read(look, slice(len(settled)))
        if band.size:
            rest = LookUps(look.at[len(settled):], look.corners, look.weights[:, len(settled):], look.cost[:, len(settled):])
            if len(rest.at) * self.table.columns <= self.NARROW:
                found[band] = self._every(rest, len(band))
            else:
                order, found[band[order]] = self._around(rest, self.top[band])
        return found

    def _every(self, look: LookUps, points: int):
        """The least of every heat."""
        return self.table.read(look).reshape(self.heats, points, -1).min(axis=0)

    def _ends(self):
        """Per point whether all columns have their best heat at minimum load, and at the highest heat: where a sampled
        room on both sides has it, at a few heats and columns."""
        rooms = np.arange(0, self.rooms + self.ROOMS - 1, self.ROOMS).clip(max=self.rooms - 1)       # the last one too
        some = (np.arange(0, len(self.top), self.rooms)[:, None] + rooms).ravel()
        top, steps = self.top[some], np.array([0, 1, *range(self.STRIDE, self.heats, 2 * self.STRIDE)])
        heat = np.concatenate([np.minimum(steps[:, None], np.maximum(top - 2, 0)), [np.maximum(top - 1, 0), top]])
        v = self.few.read(self.look(heat.ravel(), np.tile(some, len(heat)))).reshape(*heat.shape, -1)
        least, room = v.min(axis=0), np.arange(self.rooms)
        for k in (0, -1):
            end = (v[k] <= least).all(axis=1).reshape(-1, len(rooms))
            yield (end[:, room // self.ROOMS] & end[:, (room + self.ROOMS - 1) // self.ROOMS]).ravel()

    def _around(self, look: LookUps, top):
        """(the order of the points, all their columns) near the best heats of a few columns."""
        n, rim = len(top), 2                           # two heats more on both sides, never read: no neighbour is outside
        who, number = np.arange(n), np.arange(-rim, self.heats + rim)
        heats = np.minimum(np.array([*range(0, self.heats, self.STRIDE), self.heats])[:, None], top)
        v = self.few.read(look, (heats * n + who).ravel()).reshape(*heats.shape, -1)
        best = heats[v.argmin(axis=0), who[:, None]] + rim
        done = (number < 0) | (number > top[:, None])
        todo = np.zeros_like(done)
        for beside in (-1, 0, 1):
            todo[who[:, None], best + beside] = True
        todo &= ~done
        values = np.full((n, self.table.columns), BIG, REAL)
        while todo.any():
            order = np.argsort(-todo.sum(axis=1), kind="stable")
            who, todo, done, values = who[order], todo[order], done[order], values[order]
            # the first heat of every point, the second of those that have more ...: each a stretch of the points
            point, heat = np.nonzero(todo)
            count = np.bincount(point)
            turn = np.arange(count[0])[:, None]
            by_turn = (np.cumsum(count) - count + turn)[turn < count]
            point, heat = point[by_turn], heat[by_turn]
            new = self.table.read(look, (heat - rim) * n + who[point])
            ends = np.cumsum((turn < count).sum(axis=1)).tolist()
            turns = [new[a:b] for a, b in zip([0, *ends], ends)]
            for some in turns:
                np.minimum(values[:len(some)], some, out=values[:len(some)])
            # where a column's best is next to a heat not read yet: that one and the next
            best = np.concatenate([(some == values[:len(some)]).any(axis=1) for some in turns])
            point, heat = point[best], heat[best]
            done |= todo
            todo[:] = False
            for side in (-1, 1):
                on = ~done[point, heat + side]
                todo[point[on], heat[on] + side] = todo[point[on], heat[on] + 2 * side] = True
            todo &= ~done
        return who, values
