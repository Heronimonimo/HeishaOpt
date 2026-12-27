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
        place = np.full((sp.NB, size), len(first), np.int32)
        place[bases] = found.reshape(-1, size)
        kept = np.empty((len(first) + 1, area.size), REAL)
        rows.take(first, axis=0, out=kept[:-1], mode="clip")
        kept[-1] = BIG
        return cls(sp, area, place.ravel(), kept)

    @classmethod
    def at_end(cls, sp: StateSpace, values) -> StepValues:
        """From the values at the horizon's end (tank node, room), the same for all timers, drops and water nodes."""
        rows = np.full((sp.NT + 1, sp.NW * sp.G), BIG, REAL)
        rows[:-1] = np.tile(values, sp.NW)
        return cls(sp, Area(0, sp.NW, 0, sp.G), np.tile(np.arange(sp.NT), sp.NB * sp.ND), rows)

    def around(self, area: Area, bases: list, tanks: range) -> StepValues:
        """A small copy: only this part of the area, these timer bases and tank nodes (the others become impossible)."""
        sp, own = self.sp, self.area
        place = np.full((sp.NB, sp.ND, sp.NT), len(self.rows) - 1, np.intp)
        part = np.ix_(bases, range(sp.ND), tanks)
        place[part] = self.place.reshape(place.shape)[part]
        used, place = np.unique(place, return_inverse=True)
        rows = self.rows.reshape(-1, own.w1 - own.w0, own.g1 - own.g0)
        rows = rows[used, area.w0 - own.w0:area.w1 - own.w0, area.g0 - own.g0:area.g1 - own.g0].reshape(len(used), -1)
        first, found = _equal_rows(rows)               # more are equal over this part than over the whole area
        return StepValues(sp, area, found[place.ravel()], rows[first])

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
    factors = np.cumprod(np.full(bits.shape[1], 2654435769, np.uint32), dtype=np.uint32)       # as good as random, odd
    _, first, found = np.unique(np.einsum("ij,j->i", bits, factors), return_index=True, return_inverse=True)
    if any((bits[a:a + 64] != bits[first[found[a:a + 64]]]).any() for a in range(0, len(bits), 64)):
        _, first, found = np.unique(bits, axis=0, return_index=True, return_inverse=True)     # two of the same checksum
    return first, found.ravel().astype(np.int32)
