"""The heat pump as the plan and the steering see it (refactor step 7, option B): heat per Hz, the electricity (COP),
the minimum and the maximum output, from ONE source per install instead of locally fitted lines.

Sources, in order (``source`` names the one in use; sensor attribute ``unit_model``):
  fitted model  the fitted Cycle model of this Model (hardware/fitted_model.yaml) × the Unit heat factor (measured heat =
                model heat × factor), solved on a grid air × return water × Hz once a night (after the fit) and when the
                unit factors change, in the executor, and kept in the store (a restart does not rebuild it). Lookups
                interpolate the grid: cheap enough for the optimiser's inner loops.
  table         the service-manual reference table (capacity and the series COP at the wet-bulb effective air) with
                the heat per Hz taken as the table's capacity ÷ the Model's maximum frequency there (frequency limits)
  defaults      the former code defaults (settings.yaml ``unit_defaults``): a heat-per-Hz line, a Carnot-share COP,
                fixed minimum / maximum output
No further local fit: tested on the developer's unit (7.6 days, holdout), the fitted model × the Unit heat factor gave
the electricity at a given frequency within 1.7 % (bias +0.1 %) and the heat within 5.0 %; a unit frequency factor
(F1) or a full local regression added nothing (the latter could not even be fitted: the unit runs mostly at its minimum
frequency). F1 is computed as a drift diagnostic only (frequency_factor; not used by the plan or the steering).

The minimum output is the heat at the Model's minimum stable frequency (frequency limits, else its minimum frequency,
else ``unit_defaults.min_hz``); the maximum the heat at the frequency limit for the reading (the heat pump's own outdoor
reading: with the alternative sensor its colder value) or, without limits, the highest frequency of the grid.
Every lookup takes the outlet (flow) temperature; without one REF_FLOW. The grid is built at a fixed humidity
(GRID_RH) and the usual pump flow; the steering keeps its live trims (freqctl.HzCorrection, the power-limit trim).
Pure Python, no Home Assistant."""
from __future__ import annotations

import bisect
import math
import time as _time

from .config import CFG

_U = CFG["unit_map"]
_UD = CFG["unit_defaults"]
GRID_AIR = tuple(_U["air_c"])              # °C: the air (the weather's temperature, as the cycle model was fitted on)
GRID_RET = tuple(_U["return_c"])           # °C: the return water
GRID_HZ_N = int(_U["hz_points"])           # frequencies from the lowest to the highest, evenly spaced
GRID_HZ_DENSE = _U.get("hz_dense_below")   # Hz: half the frequencies below this (None: evenly)
GRID_RH = tuple(float(x) for x in _U["rh_points"])   # % RH: the grid's humidity layers (linear between them)
RH_DEFAULT = float(_U["rh_default"])       # % RH for a lookup without the outdoor humidity
REF_FLOW = float(_U["ref_flow_c"])         # °C outlet when a caller has none
DEFAULT_LPM = float(_U["default_lpm"])     # l/min when the pump's usual flow is unknown
HZ_RANGE_DEFAULT = tuple(_U["hz_range_default"])   # Hz: the grid's range without frequency limits
BY_HEAT_ITER = 4                           # Newton steps for the frequency at a heat (by_heat)
CW = 4.186 / 60.0                          # kW per (l/min · K)

SOURCE_FITTED, SOURCE_TABLE, SOURCE_DEFAULTS = "fitted model", "table", "defaults"


def _seg(xs: list[float], x: float) -> tuple[int, float]:
    """(i, w): x between xs[i] and xs[i+1] at weight w; outside the range extrapolated from the end segment by at most
    half a segment (no far extrapolation)."""
    if len(xs) == 1:
        return 0, 0.0
    i = min(len(xs) - 2, max(0, bisect.bisect_right(xs, x) - 1))
    w = (x - xs[i]) / (xs[i + 1] - xs[i])
    return i, max(-0.5, min(1.5, w))


def _interp(xs: list[float], ys: list[float], x: float) -> float:
    """Linear in x through the points (xs rising), extrapolated from the end segments."""
    if len(xs) == 1:
        return ys[0] * x / xs[0] if xs[0] else ys[0]
    i = min(len(xs) - 2, max(0, bisect.bisect_right(xs, x) - 1))
    return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / (xs[i + 1] - xs[i])


def _interp_d(xs: list[float], ys: list[float], x: float) -> tuple[float, float]:
    """_interp and its slope dy/dx at x."""
    if len(xs) == 1:
        k = ys[0] / xs[0] if xs[0] else 0.0
        return k * x if xs[0] else ys[0], k
    i = min(len(xs) - 2, max(0, bisect.bisect_right(xs, x) - 1))
    k = (ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i])
    return ys[i] + k * (x - xs[i]), k


def _limit_at(rows: list[dict] | None, reading: float | None, key: str) -> float | None:
    """A frequency-limit value at a reading: the nearest grid point at or above it (frequency_limits.max_hz_at's rule)."""
    if not rows or reading is None or not math.isfinite(reading):
        return None
    pts = [(r["outdoor_c"], r[key]) for r in rows if isinstance(r.get(key), (int, float))]
    if not pts:
        return None
    warmer = [p for p in pts if p[0] >= reading]
    return float((warmer[0] if warmer else pts[-1])[1])


def hz_range(limits: list[dict] | None) -> tuple[float, float]:
    """The grid's frequencies: the lowest minimum to the highest maximum of the Model's limits (else the default)."""
    lo = [r["min_hz"] for r in limits or [] if isinstance(r.get("min_hz"), (int, float))]
    hi = [r["max_hz"] for r in limits or [] if isinstance(r.get("max_hz"), (int, float))]
    a = min(lo) if lo else HZ_RANGE_DEFAULT[0]
    b = max(hi) if hi else HZ_RANGE_DEFAULT[1]
    return (float(a), float(b)) if b > a + 5 else HZ_RANGE_DEFAULT


# ------------------------------------------------------------------------------------------------ the common part
class _Unit:
    """The interface every source gives: heat(hz) at an air and outlet, hz and electricity for a heat, the COP, the
    minimum and maximum output. ``limits``: the Model's frequency limits (frequency_limits.resolve rows) or None."""
    source = ""
    limits: list[dict] | None = None

    def __deepcopy__(self, memo):              # Params.as_dict deep-copies: the unit is shared, read-only
        return self

    def min_hz(self, reading: float | None) -> float:
        """The minimum stable frequency at the reading (else the minimum frequency; no reading: the lowest of them)."""
        if reading is None:
            for k in ("min_stable_hz", "min_hz"):
                v = [r[k] for r in self.limits or [] if isinstance(r.get(k), (int, float))]
                if v:
                    return float(min(v))
            return float(_UD["min_hz"])
        v = _limit_at(self.limits, reading, "min_stable_hz") or _limit_at(self.limits, reading, "min_hz")
        return v if v else float(_UD["min_hz"])

    def max_hz(self, reading: float | None) -> float | None:
        return _limit_at(self.limits, reading, "max_hz")

    def heat(self, hz: float, air: float, flow: float | None = None, rh: float | None = None) -> float:
        raise NotImplementedError

    def by_heat(self, q: float, air: float, flow: float | None = None, rh=None, irr=None, wind=None
                ) -> tuple[float, float | None]:
        """(Hz, electricity kW or None) for heat q."""
        raise NotImplementedError

    def hz_for(self, q: float, air: float, flow: float | None = None, rh: float | None = None) -> float:
        return max(0.0, self.by_heat(q, air, flow, rh)[0]) if q > 0 else 0.0

    def cop(self, q: float, air: float, flow: float | None = None, rh=None, irr=None, wind=None) -> float:
        q = max(q or 0.0, 0.05)
        e = self.by_heat(q, air, flow, rh, irr, wind)[1]
        return max(COP_RANGE[0], min(COP_RANGE[1], q / e)) if e and e > 0 else COP_RANGE[0]

    def qmin(self, air: float, flow: float | None = None, reading: float | None = None, rh: float | None = None
             ) -> float:
        return self.heat(self.min_hz(air if reading is None else reading), air, flow, rh)

    def qmax(self, air: float, flow: float | None = None, reading: float | None = None, rh: float | None = None
             ) -> float:
        hz = self.max_hz(air if reading is None else reading)
        return max(0.0, self.heat(hz if hz else self.top_hz(), air, flow, rh))

    def top_hz(self) -> float:
        return HZ_RANGE_DEFAULT[1]

    def key(self) -> tuple:
        """Changes when the unit's numbers change (the live heat-per-Hz trim restarts then)."""
        return (self.source,)

    def info(self) -> dict:
        return {"source": self.source}


COP_RANGE = tuple(CFG["heat_pump"]["model_cop_range"])


# ------------------------------------------------------------------------------------------------ the fitted model
def hz_axis(hz_lo: float, hz_hi: float, n: int = GRID_HZ_N, dense_below: float | None = None) -> list[float]:
    """The grid's frequencies: evenly from hz_lo to hz_hi, or (dense_below) half of them below that frequency."""
    if not dense_below or not hz_lo < dense_below < hz_hi or n < 4:
        return [hz_lo + (hz_hi - hz_lo) * k / max(1, n - 1) for k in range(n)]
    a = n // 2
    low = [hz_lo + (dense_below - hz_lo) * k / a for k in range(a)]
    return low + [dense_below + (hz_hi - dense_below) * k / max(1, n - a - 1) for k in range(n - a)]


def build(p_cycle: dict, lpm: float, heat_factor: float, hz_lo: float, hz_hi: float,
          airs=GRID_AIR, rets=GRID_RET, n_hz: int = GRID_HZ_N, rhs=GRID_RH, pump_kw=None,
          hzs: list[float] | None = None) -> dict:
    """Solve the unit model (unit_model.py: the Simple model or the fitted Cycle model) on the grid (in the executor:
    len(rhs)·len(airs)·len(rets)·n_hz solves). Per (humidity, air, return) a column over Hz of [Hz, heat kW (× the
    Unit heat factor), electricity kW (+ the pump)]; points that do not solve (or give no heat) are left out; a column
    keeps only rising heat and ends where the electricity passes the unit's current limit (Simple model: the service
    manual's Total Running Current Control). Returns the stored form."""
    from . import unit_model as RF
    plim = RF.power_limit_kw(p_cycle)
    hzs = list(hzs) if hzs else hz_axis(hz_lo, hz_hi, n_hz, GRID_HZ_DENSE)
    pk = pump_kw(lpm) if pump_kw else 0.0
    t0 = _time.time()
    layers, bad = [], 0
    for rh in rhs:
        cols = []
        for a in airs:
            row = []
            for r in rets:
                col = []
                for hz in hzs:
                    try:
                        pt = RF.heating(p_cycle, hz, r, lpm, a, rh)
                        q, e = pt.heat_kw * heat_factor, pt.power_kw + pk
                    except (ValueError, OverflowError, ZeroDivisionError, TypeError):
                        q = e = None
                    if q is None or e is None or not (math.isfinite(q) and math.isfinite(e)) or q <= 0.05 or e <= 0:
                        bad += 1
                        continue
                    if col and q <= col[-1][1] + 1e-6:     # heat must rise with the frequency
                        bad += 1
                        continue
                    if plim is not None and e - pk > plim and col:   # the current limit: no higher frequency
                        break
                    col.append([round(hz, 2), round(q, 4), round(e, 4)])
                row.append(col)
            cols.append(row)
        layers.append(cols)
    return {"rh": [float(x) for x in rhs], "air": list(airs), "ret": list(rets), "cols": layers, "lpm": round(lpm, 2),
            "heat_factor": heat_factor, "hz": [round(hz_lo, 1), round(hz_hi, 1)], "unsolved": bad,
            "solves": len(rhs) * len(airs) * len(rets) * len(hzs),
            "build_s": round(_time.time() - t0, 2), "built_at": _time.time()}


def usable(d: dict | None) -> bool:
    """A stored grid (humidity layers × air × return) every column of which has at least two points. A grid stored
    before the humidity layers (one "rh" number) is not usable: it is rebuilt."""
    try:
        return (bool(d) and isinstance(d["rh"], list) and len(d["rh"]) == len(d["cols"])
                and all(len(d["air"]) == len(layer) and all(len(row) == len(d["ret"]) for row in layer)
                        for layer in d["cols"])
                and all(len(c) >= 2 for layer in d["cols"] for row in layer for c in row))
    except (KeyError, TypeError):
        return False


class FittedUnit(_Unit):
    source = SOURCE_FITTED

    def __init__(self, d: dict, limits: list[dict] | None = None, version: str = "") -> None:
        self.d, self.limits, self.version = d, limits, version
        self.rh, self.air, self.ret, self.lpm = list(d["rh"]), list(d["air"]), list(d["ret"]), float(d["lpm"])
        # per humidity layer, air and return: the column's Hz, heat and electricity lists
        self.c = [[[(tuple(p[0] for p in col), tuple(p[1] for p in col), tuple(p[2] for p in col)) for col in row]
                   for row in layer] for layer in d["cols"]]

    def top_hz(self) -> float:
        return float(self.d["hz"][1])

    @staticmethod
    def _axis(xs: list[float], x: float) -> tuple[tuple[int, float], ...]:
        """(index, weight) pairs for x on one axis (one point: that point; humidity is clamped, not extrapolated)."""
        if len(xs) == 1:
            return ((0, 1.0),)
        i, w = _seg(xs, x)
        return ((i, 1.0 - w), (i + 1, w))

    def _corners(self, air: float, ret: float, rh: float | None = None):
        h = RH_DEFAULT if rh is None else rh
        hs = self._axis(self.rh, min(max(self.rh), max(min(self.rh), h)))
        return tuple((self.c[k][i][j], wk * wi * wj) for k, wk in hs for i, wi in self._axis(self.air, air)
                     for j, wj in self._axis(self.ret, ret))

    def _heat_ret(self, hz: float, air: float, ret: float, rh: float | None = None) -> float:
        return sum(w * _interp(h, q, hz) for (h, q, _e), w in self._corners(air, ret, rh) if w)

    def heat(self, hz: float, air: float, flow: float | None = None, rh: float | None = None) -> float:
        if hz <= 0:
            return 0.0
        f = REF_FLOW if flow is None else flow
        mc = CW * max(0.5, self.lpm)
        ret, q = f - 3.0, 0.0
        for _ in range(4):                       # the return water from the outlet and the heat
            q = max(0.0, self._heat_ret(hz, air, ret, rh))
            ret = f - q / mc
        return q

    def by_heat(self, q, air, flow=None, rh=None, irr=None, wind=None):
        """The frequency at which the corners' heat (weighted at one frequency, as heat() does) is q, and the
        electricity at that frequency. Combining the corners at one frequency rather than at one heat follows the
        cycle model more closely: the electricity at a fixed heat is convex in the air and the water, so averaging it
        over the corners overstates it (on the user's unit +0.5 % → +0.3 %, 9 Dec)."""
        f = REF_FLOW if flow is None else flow
        ret = f - q / (CW * max(0.5, self.lpm))
        cs = [c for c in self._corners(air, ret, rh) if c[1]]
        hz = sum(w * _interp(qq, h, q) for (h, qq, _e), w in cs)       # start: the corners at one heat
        for _ in range(BY_HEAT_ITER):                                   # Newton on heat(hz) = q
            qh = dq = 0.0
            for (h, qq, _e), w in cs:
                y, k = _interp_d(h, qq, hz)
                qh, dq = qh + w * y, dq + w * k
            if dq <= 1e-9:
                break
            step = (qh - q) / dq
            hz -= step
            if abs(step) < 0.01:
                break
        e = sum(w * _interp(h, ee, hz) for (h, _q, ee), w in cs)
        return hz, (e if e > 0 else None)

    def hz_for_elec(self, e: float, air: float, ret: float, rh: float | None = None) -> float:
        """The model's frequency for an electricity at this air, return water and humidity (the diagnostic below)."""
        return sum(w * _interp(ee, h, e) for (h, _q, ee), w in self._corners(air, ret, rh) if w)

    def key(self) -> tuple:
        return (self.source, self.d.get("built_at"))

    def info(self) -> dict:
        return {"source": self.source, "fitted_model": self.version, "built_at": self.d.get("built_at"),
                "build_s": self.d.get("build_s"), "solves": self.d.get("solves"), "unsolved": self.d.get("unsolved"),
                "heat_factor": self.d.get("heat_factor"), "lpm": self.lpm, "hz": self.d.get("hz"), "rh": self.rh}


# ------------------------------------------------------------------------------------------------ the reference table
class TableUnit(_Unit):
    source = SOURCE_TABLE

    def __init__(self, table: dict, limits: list[dict] | None = None, air_shift=None, cop_part: float | None = None
                 ) -> None:
        self.table, self.limits = table, limits
        self.cop_part = float(_UD["cop_part"]) if cop_part is None else cop_part
        self.air_shift = air_shift or (lambda irr, wind: 0.0)   # the air at the unit for the COP (model.local_air)

    def _kw_per_hz(self, air: float, flow: float) -> float:
        from . import reference_tables as RT
        cap = RT.capacity_kw(self.table, air, flow) or RT.max_capacity_kw(self.table, air, flow)
        hz = self.max_hz(air) or HZ_RANGE_DEFAULT[1]
        return max(0.03, (cap or 0.0) / hz)

    def heat(self, hz, air, flow=None, rh=None):
        return max(0.0, hz) * self._kw_per_hz(air, REF_FLOW if flow is None else flow)

    def by_heat(self, q, air, flow=None, rh=None, irr=None, wind=None):
        from .model import base_cop, t_eff
        f = REF_FLOW if flow is None else flow
        hz = q / self._kw_per_hz(air, f)
        sc = base_cop(self.table, t_eff(air + self.air_shift(None, wind), rh), f, q)
        if sc is None:
            return hz, _DEFAULTS.by_heat(q, air, f)[1]
        c, q_ref = sc
        c *= 1.0 + self.cop_part * max(0.0, 1.0 - q / max(0.1, q_ref))   # the tables' low-output gain
        return hz, q / max(0.5, c)

    def qmax(self, air, flow=None, reading=None, rh=None):
        from . import reference_tables as RT
        hz = self.max_hz(air if reading is None else reading)
        if hz:
            return self.heat(hz, air, flow)
        return max(0.0, RT.max_capacity_kw(self.table, air, float(_U["table_flow_max_c"]) if flow is None else flow))


# ------------------------------------------------------------------------------------------------ the code defaults
class DefaultUnit(_Unit):
    """The former code defaults (settings.yaml unit_defaults; keyword arguments replace them, e.g. in tests): heat =
    hz_c + Hz·(hz_kw0 + hz_kw1·T), COP = k·Carnot + d·frost zone + m, fixed minimum / maximum output lines."""
    source = SOURCE_DEFAULTS

    def __init__(self, limits: list[dict] | None = None, **numbers) -> None:
        unknown = set(numbers) - set(_UD)
        if unknown:
            raise TypeError(f"unknown unit numbers: {sorted(unknown)}")
        self.limits, self.v = limits, {**_UD, **numbers}

    def _kw(self, air: float) -> float:
        return max(0.03, self.v["hz_kw0"] + self.v["hz_kw1"] * air)

    def heat(self, hz, air, flow=None, rh=None):
        return max(0.0, self.v["hz_c"] + hz * self._kw(air)) if hz > 0 else 0.0

    def by_heat(self, q, air, flow=None, rh=None, irr=None, wind=None):
        from .model import cop_carnot, defrost_zone
        v = self.v
        f = REF_FLOW if flow is None else flow
        c = v["cop_k"] * cop_carnot(f, air) + v["cop_defrost"] * defrost_zone(air) + v["cop_m"]
        c = max(COP_RANGE[0], min(COP_RANGE[1], c))
        return max(0.0, (q - v["hz_c"]) / self._kw(air)), q / c

    def qmin(self, air, flow=None, reading=None, rh=None):
        if self.limits:
            return super().qmin(air, flow, reading, rh)
        return self.v["qmin"] + self.v["qmin_out"] * air

    def qmax(self, air, flow=None, reading=None, rh=None):
        if self.limits and self.max_hz(air if reading is None else reading):
            return super().qmax(air, flow, reading, rh)
        return max(self.qmin(air, flow, reading, rh), self.v["qmax0"] + self.v["qmax1"] * air)

    def key(self) -> tuple:
        return (self.source, tuple(sorted(self.v.items())))




# ------------------------------------------------------------------------------------------------ drift diagnostic
FF_MIN_ROWS = int(_U["freq_factor_min_rows"])
FF_MIN_DAYS = int(_U["freq_factor_min_days"])


def frequency_factor(unit: _Unit, rows: list[dict]) -> dict:
    """The Unit frequency factor (F1), a diagnostic only: the median of the measured frequency ÷ the fitted model's
    frequency at the measured electricity, over steady running rows (frequency_limits.steady_rows: no start, stop,
    defrost or hot water) with outlet, inlet and electricity. 1.0: the unit runs at the frequency the model expects;
    a drift away from it says the model or the unit changed. Not used by the plan or the steering. Rows: the own
    5-minute history as dicts (measured_history.FIELDS)."""
    from .frequency_limits import steady_rows
    if not isinstance(unit, FittedUnit):
        return {"value": None, "status": f"no fitted model ({unit.source})"}
    by_ts = {r.get("ts"): r for r in rows}
    ratios, days = [], set()
    for s in steady_rows(rows):
        r = by_ts.get(s["ts"]) or {}
        e, ret, out = r.get("elec"), r.get("inlet"), r.get("out")
        if not all(isinstance(v, (int, float)) for v in (e, ret, out)) or e < 0.1:
            continue
        hz_m = unit.hz_for_elec(e, out, ret, r.get("rh"))
        if hz_m > 5:
            ratios.append(s["hz"] / hz_m)
            days.add(int(s["ts"] // 86400))
    if len(ratios) < FF_MIN_ROWS or len(days) < FF_MIN_DAYS:
        return {"value": None, "rows": len(ratios), "days": len(days),
                "status": f"learning ({len(days)} of {FF_MIN_DAYS} days, {len(ratios)} rows)"}
    ratios.sort()
    m = ratios[len(ratios) // 2]
    return {"value": round(m, 4), "rows": len(ratios), "days": len(days), "status": "diagnostic (not used)",
            "p10": round(ratios[len(ratios) // 10], 4), "p90": round(ratios[9 * len(ratios) // 10], 4)}


_DEFAULTS = DefaultUnit()


def defaults() -> DefaultUnit:
    return _DEFAULTS
