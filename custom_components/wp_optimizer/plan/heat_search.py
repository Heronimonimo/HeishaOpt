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

    def per_action(self, found):
        """From (point, column) to (drop, tank node, point) per action; each valid until the next."""
        found, out = found.T.copy().reshape(len(self.drops), -1, len(found)), None
        for which in self.which:
            out = found.take(which, axis=1, out=out, mode="clip")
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
    lies between them too, and differs. A sample shows which points are settled at an end: they are read there only."""
    STRIDE = _P["search_stride"]
    ROOMS = _P["search_rooms"]
    LITTLE = 50000                                     # so few values are all read: quicker than to choose

    def __init__(self, table: Table, look, top, heats: int, rooms: int):
        """look(heat, point): the LookUps of these, by their numbers; top: per point its highest heat; heats: how many
        there are; rooms: the points of a water node."""
        self.table, self.look, self.top, self.heats, self.rooms = table, look, top, heats, rooms

    def best(self):
        """(point, column)."""
        n, columns = len(self.top), self.table.values.shape[1]
        # the look-ups of a place take as long as reading some ten columns
        little = self.heats * n * (columns + 10) <= self.LITTLE
        low, high = np.zeros((2, n), bool) if little else self._ends()
        settled, rest = np.flatnonzero(low | high), np.flatnonzero(~(low | high))
        # the settled points at their end, then the others at every heat: one look for all
        heat, point = np.indices((self.heats, len(rest))).reshape(2, -1)
        look = self.look(np.append(np.where(low, 0, self.top)[settled], heat), np.append(settled, rest[point]))
        found = np.empty((n, columns), REAL)
        found[settled] = self.table.read(look.part(slice(len(settled))))
        if rest.size:
            order, values = self._between(look.part(slice(len(settled), None)), self.top[rest])
            found[rest[order]] = values
        return found

    def _ends(self):
        """Per point whether minimum load is the best heat of all columns, and whether the highest heat is: where it is
        so in a sampled room on both sides, for a few heats and the first and last timer and tank node."""
        few = self.table.only(np.unique(self.table.which[[0, -1]][:, [0, -1]]))
        rooms = np.append(np.arange(0, self.rooms - 1, self.ROOMS), self.rooms - 1)
        point = (np.arange(0, len(self.top), self.rooms)[:, None] + rooms).ravel()
        top, steps = self.top[point], np.array([0, 1, *range(self.STRIDE, self.heats, 2 * self.STRIDE)])[:, None]
        heat = np.concatenate([np.minimum(steps, np.maximum(top - 2, 0)), [np.maximum(top - 1, 0), top]])
        v = few.read(self.look(heat.ravel(), np.tile(point, len(heat)))).reshape(*heat.shape, -1)
        least, room = v.min(axis=0), np.arange(self.rooms)
        for k in (0, -1):
            end = (v[k] <= least).all(axis=1).reshape(-1, len(rooms))
            yield (end[:, room // self.ROOMS] & end[:, (room + self.ROOMS - 1) // self.ROOMS]).ravel()

    def _between(self, look: LookUps, top):
        """(the order of the points, their values): read at every few heats, then between each of these that is a
        column's best and the ones beside it."""
        n, heat = len(top), np.arange(self.heats)
        stride = 1 if len(look.at) * self.table.values.shape[1] <= self.LITTLE else self.STRIDE
        steps = np.minimum(np.array([*range(0, self.heats, stride), self.heats])[:, None], top)
        v = self.table.read(look.part((steps * n + np.arange(n)).ravel())).reshape(*steps.shape, -1)
        values = v.min(axis=0)
        if stride == 1:
            return np.arange(n), values
        best, below = (v == values).any(axis=2), heat // stride
        todo = (best[below] | best[below + 1]) & (heat % stride > 0)[:, None] & (heat[:, None] < top)
        # the first heat of every point, then the second of those with more ...: each for the first so many points
        count = todo.sum(axis=0)
        order = np.argsort(-count, kind="stable")
        values, count = values[order], count[order]
        point, heat = np.nonzero(todo.T[order])
        turn = np.arange(count[0])[:, None] < count
        by_turn = (np.cumsum(count) - count + np.arange(count[0])[:, None])[turn]
        new, a = self.table.read(look.part((heat * n + order[point])[by_turn])), 0
        for size in turn.sum(axis=1).tolist():
            np.minimum(values[:size], new[a:a + size], out=values[:size])
            a += size
        return order, values
