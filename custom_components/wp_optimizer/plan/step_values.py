"""The values of all states at one step of a plan, kept small."""
from __future__ import annotations

import numpy as np

from .options import BIG, INF
from .reach import Area
from .state_space import REAL, StateSpace


class StepValues:
    """The values of all states at one step, only an area of the grid, and equal rows once. A row holds one
    (timer base, drop, tank node) over the area's points. Outside the area, and for an impossible state: BIG."""

    def __init__(self, sp: StateSpace, area: Area, place, rows):
        self.sp, self.area, self.place, self.rows = sp, area, place, rows
        self.nbytes = rows.nbytes
        self._lists: dict = {}

    @classmethod
    def pack(cls, sp: StateSpace, area: Area, values, bases) -> StepValues:
        """From values (timer base, drop, tank node, point) of these timer bases; the others are impossible."""
        size = sp.ND * sp.NT
        rows = values.reshape(-1, area.size)
        seen: dict = {}
        found = np.array([seen.setdefault(row.tobytes(), len(seen)) for row in rows], np.intp)
        first = np.unique(found, return_index=True)[1]
        place = np.full((sp.NB, size), len(seen), np.intp)
        place[bases] = found.reshape(-1, size)
        return cls(sp, area, place.ravel(), np.vstack([rows[first], np.full((1, area.size), BIG, REAL)]))

    @classmethod
    def at_end(cls, sp: StateSpace, values) -> StepValues:
        """From the values at the horizon's end (state index, room)."""
        v = np.asarray(values, REAL).reshape(sp.NB, sp.ND, sp.NW, sp.NT, sp.G).transpose(0, 1, 3, 2, 4)
        return cls.pack(sp, Area(0, sp.NW, 0, sp.G), np.minimum(np.ascontiguousarray(v), BIG), np.arange(sp.NB))

    def around(self, area: Area, tanks: range) -> StepValues:
        """A small copy: only this part of the area, and these tank nodes (the others become impossible)."""
        sp, own = self.sp, self.area
        columns = np.arange(own.size).reshape(own.w1 - own.w0, own.g1 - own.g0)
        columns = columns[area.w0 - own.w0:area.w1 - own.w0, area.g0 - own.g0:area.g1 - own.g0].ravel()
        place = np.full(len(self.place), len(self.rows) - 1, np.intp)
        node = np.arange(len(place)) % sp.NT
        kept = (node >= tanks.start) & (node < tanks.stop)
        place[kept] = self.place[kept]
        used, place = np.unique(place, return_inverse=True)
        return StepValues(sp, area, place, self.rows[np.ix_(used, columns)])

    def __getitem__(self, state: int) -> list:
        """The values of a state index over the rooms, as the forward pass reads them (lists: faster per value)."""
        row = self._lists.get(state)
        if row is None:
            sp, area = self.sp, self.area
            rest, it = divmod(state, sp.NT)
            rest, w = divmod(rest, sp.NW)
            row = [BIG] * sp.G
            if area.w0 <= w < area.w1:
                n = area.g1 - area.g0
                a = (w - area.w0) * n
                row[area.g0:area.g1] = self.rows[self.place[rest * sp.NT + it], a:a + n].tolist()
            self._lists[state] = row
        return row

    def full(self):
        """All values (state index, room), an impossible state INF: for the tests."""
        sp, (w0, w1, g0, g1) = self.sp, self.area
        v = np.full((sp.NB, sp.ND, sp.NT, sp.NW, sp.G), INF, REAL)
        v[:, :, :, w0:w1, g0:g1] = self.rows[self.place].reshape(sp.NB, sp.ND, sp.NT, w1 - w0, g1 - g0)
        v[v >= BIG] = INF
        return v.transpose(0, 1, 3, 2, 4).reshape(-1, sp.G)
