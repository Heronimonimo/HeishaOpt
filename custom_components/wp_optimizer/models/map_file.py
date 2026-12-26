"""The unit map file (ADR-0009, ADR-0010): its format, its column-end rules and its lookup (MapUnit). One module for
the model build (tools/modelbuild/build_maps.py writes with write() and column()) and the integration (reads with
parse() and MapUnit): what is validated is what ships.

File: gzip of one JSON header line, then little-endian float32 values, [heat kW, electricity kW] per grid point, the
axes in the header's "order" (rh, lpm, air, ret, hz; hz fastest). Format 2 (ADR-0010; format 1 is refused): the
electricity is the Map electricity, the refrigerant cycle alone (compressor with its inverter, outdoor fan, the
defrosts on average); the header's aux_loads declares the Auxiliary loads (the Electronics, the pump's data, the Unit
heaters) and column_end names the rules below. MapUnit.by_heat adds the Electronics and the pump (from its flow).

The column-end rules (one column = every Hz at one humidity, flow, air and return), written by column() and read by
MapUnit:
  - a point that does not solve ends the column (NaN from there on);
  - heat that no longer rises with Hz ends the column;
  - a column whose lowest Hz is already above the current limit is empty (all NaN);
  - from the first Hz above the current limit on, the column holds the at-limit values: heat where the electricity
    crosses the limit (linear between the last point below and the first above), electricity = the limit (from
    2026.12.13-3; earlier maps ended the column there). MapUnit finds a Hz in the rising part only (by_heat stops at
    that crossing) and never extrapolates a cut column.

MapUnit interpolates multilinearly in humidity, pump flow, air and return water and along each column in Hz (the
corners are combined at one frequency). Pure Python, no Home Assistant."""
from __future__ import annotations

import array
import bisect
import copy
import gzip
import itertools
import json
import math
import sys
from collections.abc import Callable

from .unit_view import BY_HEAT_ITER, DEFAULT_LPM, REF_FLOW, RH_DEFAULT, _Unit, cw

SOURCE_MAP = "unit map"
FORMAT = 2
COLUMN_END = "nan-ends; at-limit-fill"      # the rules column() writes (the header's column_end)


def column(hzs, solve: Callable[[float], tuple[float, float]], plim: float | None) -> list[float]:
    """One column's values, flat [heat, elec, ...] per Hz of hzs, with the column-end rules applied (the module
    docstring). solve(hz) -> (heat kW, electricity kW), NaN where it does not solve; plim: the current limit (kW
    electricity) or None."""
    out: list[float] = []
    last, prev = 0.0, None
    fill = None                                 # (heat, elec) at the limit, once reached
    stop = False
    for hz in hzs:
        if fill is not None:
            out += list(fill)
            continue
        q, e = (math.nan, math.nan) if stop else solve(hz)
        if math.isfinite(q) and plim is not None and e > plim:
            if prev is None:
                q = e = math.nan
                stop = True                     # above the limit at the lowest Hz: no column
            else:
                q0, e0 = prev
                t = (plim - e0) / (e - e0) if e > e0 else 1.0
                fill = (q0 + t * (q - q0), plim)
                out += list(fill)
                continue
        elif math.isfinite(q) and q <= last + 1e-6:
            q = e = math.nan
            stop = True                         # the column ends: heat no longer rises
        if math.isfinite(q):
            last, prev = q, (q, e)
        out += [q, e]
    return out


def parse(data: bytes) -> tuple[dict, array.array]:
    """(header, values) of a map file's bytes (gzip); ValueError when it is not a usable map."""
    raw = gzip.decompress(data)
    nl = raw.index(b"\n")
    head = json.loads(raw[:nl])
    if head.get("format") != FORMAT:
        raise ValueError(f"map format {head.get('format')} (expected {FORMAT}: rebuild the map)")
    if head.get("column_end", COLUMN_END) != COLUMN_END:
        raise ValueError(f"map column rules {head.get('column_end')!r} (expected {COLUMN_END!r})")
    vals = array.array("f")
    vals.frombytes(raw[nl + 1:])
    if sys.byteorder != "little":
        vals.byteswap()
    n = 2
    for k in head["order"]:
        n *= len(head["axes"][k])
    if len(vals) != n:
        raise ValueError(f"map has {len(vals)} values, the axes need {n}")
    return head, vals


def write(head: dict, vals: array.array) -> bytes:
    """A map file's bytes (gzip, level 9) from its header and values; the inverse of parse()."""
    out = array.array("f", vals)
    if sys.byteorder != "little":
        out.byteswap()
    return gzip.compress(json.dumps(head, separators=(",", ":")).encode() + b"\n" + out.tobytes(), compresslevel=9,
                         mtime=0)


def _w(xs: tuple, x: float) -> tuple[tuple[int, float], ...]:
    """(index, weight) pairs on one axis, clamped to its ends (no extrapolation across the grid's edge)."""
    if len(xs) == 1:
        return ((0, 1.0),)
    x = min(xs[-1], max(xs[0], x))
    i = min(len(xs) - 2, max(0, bisect.bisect_right(xs, x) - 1))
    w = (x - xs[i]) / (xs[i + 1] - xs[i])
    return ((i, 1.0 - w), (i + 1, w))


class MapUnit(_Unit):
    """The heat pump from its unit map. lpm: the flow for lookups without one (the pump's usual flow); pump_kw: the
    pump's electricity at a flow; electronics_kw: the Electronics added to the Map electricity (None: the header's
    aux_loads.electronics_kw, 0 without one)."""
    source = SOURCE_MAP

    def __init__(self, head: dict, vals: array.array, entry: dict | None = None, limits=None, lpm: float = DEFAULT_LPM,
                 pump_kw=None, electronics_kw: float | None = None) -> None:
        self.head, self.v, self.entry, self.limits = head, vals, entry or {}, limits
        ax = head["axes"]
        self.rh, self.lpm_ax, self.air, self.ret, self.hz = (tuple(float(x) for x in ax[k])
                                                             for k in ("rh", "lpm", "air", "ret", "hz"))
        self.lpm = float(lpm)
        self.pump_kw = pump_kw or (lambda _l: 0.0)
        if electronics_kw is None:
            electronics_kw = ((head.get("aux_loads") or {}).get("electronics_kw")) or 0.0
        self.el_kw = float(electronics_kw)
        nh = len(self.hz)
        self._s = (len(self.lpm_ax) * len(self.air) * len(self.ret), len(self.air) * len(self.ret), len(self.ret))
        cols = len(self.rh) * self._s[0]
        n = array.array("B", bytes(cols))          # per column: how many points from the lowest Hz are usable
        v = self.v
        for c in range(cols):
            b = c * nh * 2
            k = 0
            while k < nh and math.isfinite(v[b + 2 * k]) and math.isfinite(v[b + 2 * k + 1]):
                k += 1
            n[c] = k
        self.n = n
        r = array.array("B", bytes(cols))          # per column: how many of those points have heat still rising
        for c in range(cols):                      # (fewer than n: flat at the current limit's heat above it)
            b, k = c * nh * 2, min(1, n[c])
            while k < n[c] and v[b + 2 * k] > v[b + 2 * (k - 1)]:
                k += 1
            r[c] = k
        self.r = r

    def part(self, rhs: list, lpms: list, airs: list) -> MapUnit:
        """The same map around these humidities (None: the default), flows and air temperatures only: a few percent of
        its 8-15 MB, for the plan's process. Any other look-up would give the part's nearest edge."""
        def around(axis: tuple, asked: list) -> tuple[int, int]:
            return _w(axis, min(asked))[0][0], _w(axis, max(asked))[-1][0] + 1

        (h0, h1), (l0, l1), (a0, a1) = (around(self.rh, [RH_DEFAULT if rh is None else rh for rh in rhs]),
                                        around(self.lpm_ax, lpms), around(self.air, airs))
        out, (by_rh, by_lpm, by_air), points = copy.copy(self), self._s, 2 * len(self.hz)
        out.rh, out.lpm_ax, out.air = self.rh[h0:h1], self.lpm_ax[l0:l1], self.air[a0:a1]
        out._s = (len(out.lpm_ax) * len(out.air) * by_air, len(out.air) * by_air, by_air)
        out.v, out.n, out.r = (array.array(values.typecode) for values in (self.v, self.n, self.r))
        for h, lpm in itertools.product(range(h0, h1), range(l0, l1)):
            a, b = (h * by_rh + lpm * by_lpm + air * by_air for air in (a0, a1))        # columns side by side
            out.v += self.v[a * points:b * points]
            out.n += self.n[a:b]
            out.r += self.r[a:b]
        return out

    # ---------------------------------------------------------------------------------------------- one column
    def _col(self, i_rh: int, i_l: int, i_a: int, i_r: int) -> tuple[int, int]:
        c = i_rh * self._s[0] + i_l * self._s[1] + i_a * self._s[2] + i_r
        return c * len(self.hz) * 2, self.n[c]

    def _at(self, base: int, n: int, hz: float, j: int) -> tuple[float, float]:
        """Value j (0 heat, 1 electricity) of a column at hz and its slope; linear, extrapolated from the end
        segments."""
        xs, v = self.hz, self.v
        i = min(n - 2, max(0, bisect.bisect_right(xs, hz, 0, n) - 1))
        y0, y1 = v[base + 2 * i + j], v[base + 2 * (i + 1) + j]
        k = (y1 - y0) / (xs[i + 1] - xs[i])
        return y0 + k * (hz - xs[i]), k

    def _corners(self, air: float, ret: float, rh: float | None, lpm: float):
        h = RH_DEFAULT if rh is None else rh
        out, tot = [], 0.0
        for i0, w0 in _w(self.rh, h):
            for i1, w1 in _w(self.lpm_ax, lpm):
                for i2, w2 in _w(self.air, air):
                    for i3, w3 in _w(self.ret, ret):
                        w = w0 * w1 * w2 * w3
                        if not w:
                            continue
                        base, n = self._col(i0, i1, i2, i3)
                        if n >= 2:
                            out.append((base, n, w))
                            tot += w
        return [(b, n, w / tot) for b, n, w in out] if tot > 0 else []

    # ---------------------------------------------------------------------------------------------- the interface
    def _heat_ret(self, hz, air, ret, rh, lpm) -> float:
        return sum(w * self._at(b, n, hz, 0)[0] for b, n, w in self._corners(air, ret, rh, lpm))

    def at_return(self, hz: float, air: float, ret: float, rh: float | None, lpm: float) -> tuple[float, float] | None:
        """The map's own (heat, electricity) kW at a return temperature: no pump, no electronics added; None where no
        column is usable. The model build checks the shipped interpolation with this (build_maps.py)."""
        cs = self._corners(air, ret, rh, lpm)
        if not cs:
            return None
        return (sum(w * self._at(b, n, hz, 0)[0] for b, n, w in cs),
                sum(w * self._at(b, n, hz, 1)[0] for b, n, w in cs))

    def heat(self, hz: float, air: float, flow: float | None = None, rh: float | None = None,
             lpm: float | None = None) -> float:
        if hz <= 0:
            return 0.0
        f = REF_FLOW if flow is None else flow
        lp = self.lpm if lpm is None else max(0.5, lpm)
        mc = cw() * lp
        ret, q = f - 3.0, 0.0                    # start: the return 3 K below the outlet (iterated)
        for _ in range(4):                       # the return water from the outlet and the heat
            q = max(0.0, self._heat_ret(hz, air, ret, rh, lp))
            ret = f - q / mc
        return q

    def by_heat(self, q, air, flow=None, rh=None, irr=None, wind=None, lpm: float | None = None):
        """(Hz, electricity kW incl. the pump and the electronics, or None) for heat q at the outlet and flow."""
        f = REF_FLOW if flow is None else flow
        lp = self.lpm if lpm is None else max(0.5, lpm)
        cs = self._corners(air, f - q / (cw() * lp), rh, lp)
        if not cs:
            return 0.0, None
        hz = sum(w * self._hz_of(b, n, q) for b, n, w in cs)     # start: each corner at the heat
        for _ in range(BY_HEAT_ITER):                              # Newton on heat(hz) = q
            qh = dq = 0.0
            for b, n, w in cs:
                y, k = self._at(b, n, hz, 0)
                qh, dq = qh + w * y, dq + w * k
            if dq <= 1e-9:
                break
            step = (qh - q) / dq
            hz -= step
            if abs(step) < 0.01:
                break
        hz = max(self.bottom_hz(), hz)          # never below the map's floor: less heat than the floor gives is the
        # floor's electricity, not an extrapolation (#67: 15.8 Hz on a 19.5 Hz map)
        cap = self._crossing(cs)
        if cap is not None:                                        # every corner flat above its crossing
            hz = min(cap, hz)
        e = sum(w * self._at(b, n, hz, 1)[0] for b, n, w in cs)
        return hz, (e + self.pump_kw(lp) + self.el_kw if e > 0 else None)

    def _rising(self, base: int) -> int:
        return self.r[base // (2 * len(self.hz))]

    def _crossing(self, cs) -> float | None:
        """The highest Hz where heat still rises when every corner column is flat above its current-limit crossing
        (the at-limit values of build_maps), else None (a rising corner: the old lookup, extrapolated)."""
        ms = [(n, self._rising(b)) for b, n, _w in cs]
        if not ms or any(m >= n or m < 2 for n, m in ms):
            return None
        return float(max(self.hz[m - 1] for _n, m in ms))

    def _hz_of(self, base: int, n: int, q: float) -> float:
        """The Hz of heat q in one column: interpolated in the part where heat rises; a column flat above its
        current-limit crossing gives that crossing's Hz for q at or above its heat (not a divide by ~0)."""
        v, xs = self.v, self.hz
        m = self._rising(base)
        if 2 <= m < n:
            if q >= v[base + 2 * (m - 1)]:
                return float(xs[m - 1])
            n = m
        qs = [v[base + 2 * i] for i in range(n)]
        i = min(n - 2, max(0, bisect.bisect_right(qs, q) - 1))
        return xs[i] + (xs[i + 1] - xs[i]) * (q - qs[i]) / ((qs[i + 1] - qs[i]) or 1e-9)

    def top_hz(self) -> float:
        return float(self.hz[-1])

    def bottom_hz(self) -> float:
        return float(self.hz[0])

    def key(self) -> tuple:
        return (self.source, self.head.get("map_version"), self.head.get("code"))

    def info(self) -> dict:
        return {"source": self.source, "map": self.head.get("name"), "map_version": self.head.get("map_version"),
                "built_at": self.head.get("built_at"), "points": self.head.get("points"), "lpm": self.lpm,
                "hz": [self.hz[0], self.hz[-1]], "interpolation_error_pct": self.head.get("interpolation_error_pct")}
