"""The values of all states at one step of a plan, kept small."""
from __future__ import annotations

import numpy as np

from .options import BIG, INF
from .reach import Area
from .state_space import REAL, StateSpace


class StepValues:
    """The values of all states at one step, only an area of the grid, and equal rows once. A row holds one
    (timer base, drop, tank node) over the area's points. At other water nodes, and for an impossible state: BIG; in
    colder and warmer rooms the values go on in a straight line (reach.Corridor)."""

    def __init__(self, sp: StateSpace, area: Area, place, rows):
        self.sp, self.area, self.place, self.rows = sp, area, place, rows
        self.nbytes = rows.nbytes
        self._lists: dict = {}

    @classmethod
    def pack(cls, sp: StateSpace, area: Area, values, bases) -> StepValues:
        """From values (timer base, drop, tank node, point) of these timer bases; the others are impossible."""
        size = sp.ND * sp.NT
        rows = values.reshape(-1, area.size)
        first, found = _equal_rows(rows)
        place = np.full((sp.NB, size), len(first), np.intp)
        place[bases] = found.reshape(-1, size)
        kept = np.empty((len(first) + 1, area.size), REAL)
        rows.take(first, axis=0, out=kept[:-1], mode="clip")
        kept[-1] = BIG
        return cls(sp, area, place.ravel(), kept)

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
                own = self.rows[self.place[rest * sp.NT + it], a:a + n]
                row = np.concatenate([own[0] + (own[0] - own[1]) * np.arange(area.g0, 0, -1), own,
                                      own[-1] + (own[-1] - own[-2]) * np.arange(1, sp.G - area.g1 + 1)]).tolist()
            self._lists[state] = row
        return row

    def full(self):
        """All values (state index, room), an impossible state INF: for the tests."""
        sp, (w0, w1, g0, g1) = self.sp, self.area
        v = np.full((sp.NB, sp.ND, sp.NT, sp.NW, sp.G), INF, REAL)
        v[:, :, :, w0:w1, g0:g1] = self.rows[self.place].reshape(sp.NB, sp.ND, sp.NT, w1 - w0, g1 - g0)
        v[v >= BIG] = INF
        return v.transpose(0, 1, 3, 2, 4).reshape(-1, sp.G)


def _equal_rows(rows):
    """(the first row of each group of equal ones, per row its group). Rows with the same checksum are compared."""
    bits = rows.view(np.uint32)
    factors = np.random.default_rng(1).integers(0, 1 << 32, bits.shape[1], np.uint32) | np.uint32(1)
    _, first, found = np.unique(np.einsum("ij,j->i", bits, factors), return_index=True, return_inverse=True)
    if any((bits[a:a + 64] != bits[first[found[a:a + 64]]]).any() for a in range(0, len(bits), 64)):
        _, first, found = np.unique(bits, axis=0, return_index=True, return_inverse=True)     # two of the same checksum
    return first, found.ravel()
