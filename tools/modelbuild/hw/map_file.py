"""The unit map file (ADR-0009, ADR-0010): its format, its column-end rules and its lookup (MapUnit). For the
model build only (build_maps.py writes with write() and column(), and checks with parse() and MapUnit): the integration
uses the fitted model (models/fitted_unit.py, ADR-0013).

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
corners are combined at one frequency), for one point or for arrays of them. NumPy, no Home Assistant."""
from __future__ import annotations

import array
import copy
import gzip
import hashlib
import io
import itertools
import json
import math
import sys
from collections.abc import Callable

import numpy as np

from .models.unit_view import DEFAULT_LPM, REF_FLOW, RH_DEFAULT, _Unit, cw

SOURCE_MAP = "unit map"
FORMAT = 2
COLUMN_END = "nan-ends; at-limit-fill"      # the rules column() writes (the header's column_end)
SAME_KW = 1e-9                              # heats this close are the same: rounding of the interpolation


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
    vals = array.array("f")
    with gzip.open(io.BytesIO(data)) as f:
        head = json.loads(f.readline())
        if head.get("format") != FORMAT:
            raise ValueError(f"map format {head.get('format')} (expected {FORMAT}: rebuild the map)")
        if head.get("column_end", COLUMN_END) != COLUMN_END:
            raise ValueError(f"map column rules {head.get('column_end')!r} (expected {COLUMN_END!r})")
        while part := f.read(1 << 20):             # 1 MB at a time: a map takes 7-15 MB, all at once twice that
            vals.frombytes(part)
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


def _place(axis: np.ndarray, x):
    """(the axis' point below x, the part of the way from it to the next); before the first point and after the last the
    axis' first and last step go on."""
    i = axis[1:-1].searchsorted(x, "right")
    return i, (x - axis[i]) / (axis[i + 1] - axis[i])


def _inside(axis: np.ndarray, x):
    """_place() with x kept between the axis' ends."""
    return _place(axis, np.minimum(np.maximum(x, axis[0]), axis[-1]))


def _between(rows: np.ndarray, j, part):
    """Per row the value this part of the way from its number j to the next."""
    at, values = np.arange(j.size).reshape(j.shape) * rows.shape[-1] + j, rows.ravel()
    return values[at] * (1.0 - part) + values[at + 1] * part


def _rows(columns: np.ndarray, hz: np.ndarray) -> np.ndarray:
    """The map as MapUnit reads it: a row per column, its heat at every Hz, its electricity at every Hz and a 1. A
    column that ended goes on as its last two points do; one of fewer points is all 0: it counts for nothing."""
    size = len(hz)
    usable = np.isfinite(columns).all(axis=-1)
    points = np.where(usable.all(axis=-1), size, usable.argmin(axis=-1))
    rows = np.empty((len(columns), 2 * size + 1), np.float32)
    rows[:, :size], rows[:, size:-1], rows[:, -1] = columns[..., 0], columns[..., 1], 1.0
    ended = np.flatnonzero((points > 1) & (points < size))
    at, last = np.arange(len(ended)), points[ended] - 1
    beyond = (hz - hz[last, None]) / (hz[last] - hz[last - 1])[:, None]      # in lengths of the column's last step
    for part in (slice(0, size), slice(size, -1)):
        kw = rows[ended, part].astype(float)
        end = kw[at, last]
        rows[ended, part] = np.where(beyond > 0, end[:, None] + (end - kw[at, last - 1])[:, None] * beyond, kw)
    rows[points < 2] = 0.0
    return rows


class MapUnit(_Unit):
    """The heat pump from its unit map. lpm: the flow for lookups without one (the pump's usual flow); pump_kw: the
    pump's electricity at a flow; electronics_kw: the Electronics added to the Map electricity (None: the header's
    aux_loads.electronics_kw, 0 without one).

    heat() and by_heat() take numbers, or arrays that broadcast together, and give the same back. The map is read once
    per outdoor air, humidity and pump flow: a table of heats and outlets in one condition (a plan step's) takes about
    as long as two single lookups."""
    source = SOURCE_MAP

    def __init__(self, head: dict, vals: array.array, entry: dict | None = None, limits=None, lpm: float = DEFAULT_LPM,
                 pump_kw=None, electronics_kw: float | None = None) -> None:
        self.head, self.entry, self.limits = head, entry or {}, limits
        rh, lpm_ax, air, self.ret, self.hz = (np.array(head["axes"][k], float)
                                              for k in ("rh", "lpm", "air", "ret", "hz"))
        self.lpm = float(lpm)
        self.pump_kw = pump_kw or (lambda _l: 0.0)
        if electronics_kw is None:
            electronics_kw = ((head.get("aux_loads") or {}).get("electronics_kw")) or 0.0
        self.el_kw = float(electronics_kw)
        self._take(rh, lpm_ax, air, _rows(np.asarray(vals).reshape(-1, len(self.hz), 2), self.hz))

    def _take(self, rh: np.ndarray, lpm: np.ndarray, air: np.ndarray, rows: np.ndarray) -> None:
        """The map's conditions and its rows, in a block (a row per return temperature) for each of them."""
        self.rh, self.lpm_ax, self.air = rh, lpm, air
        self.v = rows.reshape(-1, len(self.ret), rows.shape[-1])
        self._block = np.array([len(lpm) * len(air), len(air), 1])
        self._corners = np.array([self._block @ corner for corner in itertools.product((0, 1), repeat=3)])

    def cut_to(self, air, rh, lpm):
        """A copy with only the part of the map that lookups at these conditions (arrays) read. For a plan's own process
        (plan_process.py): 1-7 % of the map's 8-15 MB."""
        unit, axes = copy.copy(self), (self.rh, self.lpm_ax, self.air)
        below = [_inside(axis, x)[0] for axis, x in zip(axes, (rh, lpm, air))]
        keep = [slice(i.min(), i.max() + 2) for i in below]
        rows = self.v.reshape(*map(len, axes), *self.v.shape[1:])
        unit._take(*(axis[k] for axis, k in zip(axes, keep)), rows[tuple(keep)])
        return unit

    # ---------------------------------------------------------------------------------------------- the interpolation
    def _conditions(self, air, rh, lpm, ret=None) -> tuple[np.ndarray, np.ndarray]:
        """The map's rows at these conditions, one per return temperature, and the number of each condition's first.
        With one return temperature per condition (ret): only the two rows around it, numbered as if all were there."""
        (h, x), (f, y), (a, z) = (_inside(axis, value) for axis, value in (
            (self.rh, RH_DEFAULT if rh is None else rh), (self.lpm_ax, lpm), (self.air, air)))
        shares = np.array([u * v * w for u in (1.0 - x, x) for v in (1.0 - y, y) for w in (1.0 - z, z)])
        block = np.asarray(h * self._block[0] + f * self._block[1] + a)
        corners, number = np.add.outer(self._corners, block), np.arange(block.size).reshape(block.shape)
        if ret is not None and np.size(ret) == block.size:
            low = _inside(self.ret, ret)[0]
            rows, first = self.v[corners[..., None], np.stack((low, low + 1), axis=-1)], number * 2 - low
        else:
            rows, first = self.v[corners], number * len(self.ret)
        rows = np.einsum("c...,c...rk->...rk", shares, rows)
        return rows.reshape(-1, rows.shape[-1]), first

    def _at_return(self, rows: np.ndarray, first: np.ndarray, ret) -> np.ndarray:
        """_conditions()' rows at these return temperatures; NaN where no column has values, elsewhere without those
        that have none."""
        i, part = _inside(self.ret, ret)
        i, part = first + i, part[..., None]
        line = rows[i] * (1.0 - part) + rows[i + 1] * part
        return line / line[..., -1:]

    # ---------------------------------------------------------------------------------------------- the interface
    def at_return(self, hz: float, air: float, ret: float, rh: float | None, lpm: float) -> tuple[float, float] | None:
        """The map's own (heat, electricity) kW at a return temperature: no pump, no electronics added; None where no
        column is usable. The model build checks the shipped interpolation with this (build_maps.py)."""
        with np.errstate(invalid="ignore"):
            line = self._at_return(*self._conditions(air, rh, lpm), ret)
        j, part = _place(self.hz, hz)
        heat, power = (float(_between(line, j + k, part)) for k in (0, len(self.hz)))
        return None if math.isnan(heat) else (heat, power)

    def heat(self, hz, air, flow=None, rh=None, lpm=None):
        """Heat (kW) at this Hz and outlet; 0 where no column is usable."""
        out, lp = REF_FLOW if flow is None else flow, self.lpm if lpm is None else np.maximum(0.5, lpm)
        rows, first = self._conditions(air, rh, lp)
        j, part = _place(self.hz, hz)
        ret = out - 3.0                          # start: the return 3 K below the outlet (iterated)
        with np.errstate(invalid="ignore"):
            for _ in range(4):                   # the return water from the outlet and the heat
                heat = np.fmax(0.0, _between(self._at_return(rows, first, ret), j, part))
                ret = out - heat / (cw() * lp)
        heat = np.where(np.asarray(hz) > 0, heat, 0.0)
        return heat if heat.ndim else float(heat)

    def by_heat(self, q, air, flow=None, rh=None, irr=None, wind=None, lpm=None):
        """(Hz, electricity kW incl. the pump and the electronics, or None; in arrays NaN) for heat q at the outlet
        flow: the lowest Hz that gives it. Never below the map's lowest: less heat than its floor gives is the floor's
        electricity, not an extrapolation (#67: 15.8 Hz on a 19.5 Hz map). Above the most heat of the map the last step
        goes on, or, flat in every corner (the current limit's values), that Hz is where the heat stops rising."""
        out, lp = REF_FLOW if flow is None else flow, self.lpm if lpm is None else np.maximum(0.5, lpm)
        size = len(self.hz)
        with np.errstate(all="ignore"):
            ret = out - q / (cw() * lp)
            line = self._at_return(*self._conditions(air, rh, lp, ret), ret)
            heat = np.maximum.accumulate(line[..., :size], axis=-1)
            most = heat[..., -1]
            q = np.where(most - heat[..., -2] > SAME_KW, q, np.minimum(q, most))
            j = (heat[..., 1:-1] < q[..., None] - SAME_KW).sum(axis=-1)
            low = _between(heat, j, 0.0)
            part = np.fmax(0.0, (q - low) / (_between(heat, j, 1.0) - low))
            hz = self.hz[j] + part * (self.hz[j + 1] - self.hz[j])
            power = _between(line, size + j, part)
            pump = np.reshape([self.pump_kw(x) for x in np.ravel(lp)], np.shape(lp))
            power = np.where(power > 0, power + pump + self.el_kw, np.nan)
        return (hz, power) if power.ndim else (float(hz), float(power) if power > 0 else None)

    def top_hz(self) -> float:
        return float(self.hz[-1])

    def bottom_hz(self) -> float:
        return float(self.hz[0])

    def key(self) -> tuple:
        return (self.source, self.head.get("map_version"), self.head.get("code"))

    def info(self) -> dict:
        return {"source": self.source, "map": self.head.get("name"), "map_version": self.head.get("map_version"),
                "built_at": self.head.get("built_at"), "points": self.head.get("points"), "lpm": self.lpm,
                "hz": [self.bottom_hz(), self.top_hz()],
                "interpolation_error_pct": self.head.get("interpolation_error_pct")}


def verify(data: bytes, entry: dict) -> str | None:
    """None when the bytes are the manifest's file (entry: a Model's entry or its map part), else why not."""
    entry = entry.get("map", entry)
    if entry.get("size") is not None and len(data) != entry["size"]:
        return f"size {len(data)} != {entry['size']}"
    h = hashlib.sha256(data).hexdigest()
    return None if h == entry.get("sha256") else f"sha256 {h[:12]}… != {str(entry.get('sha256'))[:12]}…"


def load(data: bytes, entry: dict, **kw) -> MapUnit:
    """A verified map file's MapUnit; ValueError when the bytes are not the manifest's file or not a map."""
    why = verify(data, entry)
    if why:
        raise ValueError(why)
    head, vals = parse(data)
    if not isinstance((head.get("aux_loads") or {}).get("electronics_kw"), (int, float)):
        raise ValueError("map header has no aux_loads.electronics_kw (ADR-0010: rebuild the map)")
    ver = (entry.get("map") or {}).get("version")
    if head.get("code") != entry.get("code") or head.get("map_version") != ver:
        raise ValueError(f"map is {head.get('code')} {head.get('map_version')}, the manifest says "
                         f"{entry.get('code')} {ver}")
    return MapUnit(head, vals, entry, **kw)
