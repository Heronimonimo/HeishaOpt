"""Unit maps built in the model build (ADR-0009): the manifest, the file format and the lookup (MapUnit).

maps/manifest.json (tools/modelbuild/map_manifest.py) lists every supported Model: a Model that is not in it is not
supported (no plan, no steering). Per Model: the HeishaMon entries that are it, its frequency limits, operating range
and defrost condition (the HeishaMon defrost guard), the labels oem_validated / user_validated, and its map (version,
a raw URL pinned to a commit of the repository's `maps` branch, size and SHA-256). The map is downloaded once per
version, accepted only with the manifest's hash and cached in Home Assistant's config directory (heatpump/unit_live.py).

File (written by write() below, called by the model build's build_maps.py): gzip of one JSON header line, then little-endian float32 values,
[heat kW, electricity kW] per grid point, the axes in the header's "order" (rh, lpm, air, ret, hz; hz fastest).
The electricity is the unit's without the pump (compressor + outdoor fan + electronics: the header's
electronics_kw_included; older maps without it: the refrigerant cycle only, the manifest's electronics_kw added
here); the pump (from its flow) is added here. NaN ends a column (no solve, heat no longer rising; maps before
2026.12.13-3 also at the current limit). From 2026.12.13-3 a column above the current limit holds the at-limit values
(heat flat, electricity = the limit): by_heat finds the Hz in the rising part only and stops at that crossing.
The defrosts are in the map on average.

MapUnit interpolates multilinearly in humidity, pump flow, air and return water and along each column in Hz (the
corners are combined at one frequency). Pure Python, no Home Assistant. The model build uses this module too (write
the file, and check its interpolation error with MapUnit.at_return): what is validated is what ships (ADR-0009)."""
from __future__ import annotations

import array
import bisect
import gzip
import hashlib
import json
import math
import os
import re
import sys

from .unit_view import BY_HEAT_ITER, CW, DEFAULT_LPM, REF_FLOW, RH_DEFAULT, _Unit

MANIFEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "maps", "manifest.json")
SOURCE_MAP = "unit map"
FORMAT = 1
_SIG = re.compile(r"^\s*(?:[0-9A-Fa-f]{2}[\s:,-]*){9}[0-9A-Fa-f]{2}\s*$")
_KW = re.compile(r"^\d+(?:[.,]\d+)?$")


def _read_manifest(path: str = MANIFEST) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"maps": []}


_MANIFEST = _read_manifest()   # read at import (Home Assistant imports in an executor: no file I/O in the event loop)


def manifest(path: str | None = None) -> dict:
    return _MANIFEST if path is None else _read_manifest(path)


def models(man: dict | None = None) -> list[dict]:
    """Every supported Model's entry."""
    return list((man or _MANIFEST).get("maps") or [])


def codes(man: dict | None = None) -> list[str]:
    """The supported Models' codes (the hp_model choices)."""
    return sorted(e["code"] for e in models(man))


def entry_for(code: str | None, man: dict | None = None) -> dict | None:
    """The manifest entry of a Model code (e.g. MDC05J3E5), else None (not supported)."""
    if not code:
        return None
    return next((e for e in models(man) if e.get("code") == code), None)


def _key(s) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())


def _kwk(v) -> str:
    try:
        return f"{float(str(v).replace(',', '.')):g}"
    except ValueError:
        return ""


def identify(raw, man: dict | None = None) -> dict | None:
    """The supported Model a HeishaMon model string (TOP92) is, in this order: the 10-byte signature, the exact label,
    a unit code followed by its kW, an alias code, the Model code anywhere in the string; None: not supported."""
    if raw is None or not str(raw).strip():
        return None
    s, es = str(raw).strip(), models(man)
    if _SIG.match(s):
        return next((e for e in es for h in e.get("heishamon") or [] if _key(h.get("bytes")) == _key(s)), None)
    k = _key(s)
    hit = next((e for e in es for h in e.get("heishamon") or [] if _key(h.get("label")) == k), None)
    if hit:
        return hit
    words = s.split()
    for i, w in enumerate(words[:-1]):               # a unit code followed by its kW
        if _KW.match(words[i + 1].rstrip(",;")):
            kw = _kwk(words[i + 1].rstrip(",;"))
            for e in es:
                for h in e.get("heishamon") or []:
                    lab = str(h.get("label") or "").split()
                    if lab and _key(lab[0]) == _key(w) and _kwk(h.get("kw")) == kw:
                        return e
    hits = [(len(_key(a)), e) for e in es for a in (e.get("aliases") or []) if _key(a) and _key(a) in k]
    hits += [(len(_key(e["code"])), e) for e in es if _key(e["code"]) in k]
    return max(hits, key=lambda h: h[0])[1] if hits else None


def verify(data: bytes, entry: dict) -> str | None:
    """None when the bytes are the manifest's file (entry: a Model's entry or its map part), else why not."""
    entry = entry.get("map", entry)
    if entry.get("size") is not None and len(data) != entry["size"]:
        return f"size {len(data)} != {entry['size']}"
    h = hashlib.sha256(data).hexdigest()
    return None if h == entry.get("sha256") else f"sha256 {h[:12]}… != {str(entry.get('sha256'))[:12]}…"


def parse(data: bytes) -> tuple[dict, array.array]:
    """(header, values) of a map file's bytes (gzip); ValueError when it is not a usable map."""
    raw = gzip.decompress(data)
    nl = raw.index(b"\n")
    head = json.loads(raw[:nl])
    if head.get("format") != FORMAT:
        raise ValueError(f"map format {head.get('format')} (expected {FORMAT})")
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
    pump's electricity at a flow; electronics_kw: the controls and electronics while running."""
    source = SOURCE_MAP

    def __init__(self, head: dict, vals: array.array, entry: dict | None = None, limits=None, lpm: float = DEFAULT_LPM,
                 pump_kw=None, electronics_kw: float | None = None) -> None:
        self.head, self.v, self.entry, self.limits = head, vals, entry or {}, limits
        ax = head["axes"]
        self.rh, self.lpm_ax, self.air, self.ret, self.hz = (tuple(float(x) for x in ax[k])
                                                             for k in ("rh", "lpm", "air", "ret", "hz"))
        self.lpm = float(lpm)
        self.pump_kw = pump_kw or (lambda _l: 0.0)
        if electronics_kw is None:                     # in the map's values already (MAPS3 on), else the manifest's
            electronics_kw = (0.0 if head.get("electronics_kw_included") is not None
                              else (self.entry.get("map") or {}).get("electronics_kw", 0.0))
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
        mc = CW * lp
        ret, q = f - 3.0, 0.0                    # start: the return 3 K below the outlet (iterated)
        for _ in range(4):                       # the return water from the outlet and the heat
            q = max(0.0, self._heat_ret(hz, air, ret, rh, lp))
            ret = f - q / mc
        return q

    def by_heat(self, q, air, flow=None, rh=None, irr=None, wind=None, lpm: float | None = None):
        """(Hz, electricity kW incl. the pump and the electronics, or None) for heat q at the outlet and flow."""
        f = REF_FLOW if flow is None else flow
        lp = self.lpm if lpm is None else max(0.5, lpm)
        cs = self._corners(air, f - q / (CW * lp), rh, lp)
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
        cap = self._crossing(cs)
        if cap is not None:                                        # every corner flat above its crossing
            hz = min(cap, max(self.bottom_hz(), hz))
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


def load(data: bytes, entry: dict, **kw) -> MapUnit:
    """A verified map file's MapUnit; ValueError when the bytes are not the manifest's file or not a map."""
    why = verify(data, entry)
    if why:
        raise ValueError(why)
    head, vals = parse(data)
    ver = (entry.get("map") or {}).get("version")
    if head.get("code") != entry.get("code") or head.get("map_version") != ver:
        raise ValueError(f"map is {head.get('code')} {head.get('map_version')}, the manifest says "
                         f"{entry.get('code')} {ver}")
    return MapUnit(head, vals, entry, **kw)
