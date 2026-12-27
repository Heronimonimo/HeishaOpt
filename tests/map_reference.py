"""The lookup in a unit map once more, slow and simple: one value at a time, by its definition and without NumPy. The
real one (tools/modelbuild/hw/map_file.MapUnit) must give the same: test_map_lookup.py, test_mapfile_flat.py."""
import itertools, math

CW = 4.186 / 60.0                                       # kW per (l/min · K) of water


def around(axis, x):
    """(place, share) of the axis' points around x, which is kept between the axis' ends."""
    x = min(axis[-1], max(axis[0], x))
    i = next(i for i in range(len(axis) - 1) if x <= axis[i + 1])
    share = (x - axis[i]) / (axis[i + 1] - axis[i])
    return (i, 1.0 - share), (i + 1, share)


class Reference:
    """by_heat(), heat() and at_return() of a map (its header's axes, its values), without the pump's electricity and
    the electronics."""

    def __init__(self, axes, vals):
        self.axes, self.vals, self.hz = [axes[k] for k in ("rh", "lpm", "air", "ret")], vals, axes["hz"]

    def columns(self, air, ret, rh, lpm):
        """(share, the points [(heat, electricity)] before the column ends) of the columns around this point that have
        at least two; the shares add up to 1."""
        out = []
        for corner in itertools.product(*(around(axis, x) for axis, x in zip(self.axes, (rh, lpm, air, ret)))):
            at, share = 0, 1.0
            for axis, (i, part) in zip(self.axes, corner):
                at, share = at * len(axis) + i, share * part
            at *= 2 * len(self.hz)
            points = [tuple(self.vals[at + 2 * j:at + 2 * j + 2]) for j in range(len(self.hz))]
            points = list(itertools.takewhile(lambda p: math.isfinite(p[0]) and math.isfinite(p[1]), points))
            if share > 0 and len(points) >= 2:
                out.append((share, points))
        total = sum(share for share, _ in out)
        return [(share / total, points) for share, points in out]

    def value(self, columns, hz, j):
        """The heat (j = 0) or the electricity (1) at hz: every column linear in Hz, beyond its ends as its first and
        its last two points."""
        total = 0.0
        for share, points in columns:
            i = next((i for i in range(len(points) - 2) if hz <= self.hz[i + 1]), len(points) - 2)
            part = (hz - self.hz[i]) / (self.hz[i + 1] - self.hz[i])
            total += share * (points[i][j] + part * (points[i + 1][j] - points[i][j]))
        return total

    def at_return(self, hz, air, ret, rh, lpm):
        columns = self.columns(air, ret, rh, lpm)
        return (self.value(columns, hz, 0), self.value(columns, hz, 1)) if columns else None

    def heat(self, hz, air, flow, rh, lpm):
        q = 0.0
        for step in range(4):                          # the return: 3 K below the outlet, then what the heat makes it
            columns = self.columns(air, flow - (q / (CW * lpm) if step else 3.0), rh, lpm)
            q = max(0.0, self.value(columns, hz, 0))
        return q

    def by_heat(self, q, air, flow, rh, lpm):
        """The lowest Hz of the map that gives the heat and its electricity; where no Hz does the last step goes on, or
        when the heat does not rise there: the lowest Hz that gives the most."""
        columns = self.columns(air, flow - q / (CW * lpm), rh, lpm)
        if not columns:
            return None, None
        heat = [self.value(columns, hz, 0) for hz in self.hz]
        if heat[-1] - max(heat[:-1]) <= 1e-9:
            q = min(q, max(heat))
        i = next((i for i in range(len(heat) - 2) if q <= heat[i + 1] + 1e-9), len(heat) - 2)
        hz = max(self.hz[0], self.hz[i] + (self.hz[i + 1] - self.hz[i]) * (q - heat[i]) / (heat[i + 1] - heat[i]))
        power = self.value(columns, hz, 1)
        return hz, power if power > 0 else None
