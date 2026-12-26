"""The heat pump as the plan and the steering see it: heat per Hz, the electricity (COP), the minimum and the maximum
output. The one source is the Model's unit map (map_file.MapUnit, ADR-0009); this module holds the interface they share
and its constants.

The minimum output is the heat at the Model's minimum stable frequency (frequency limits, else its minimum frequency,
else the lowest frequency of the map); the maximum the heat at the frequency limit for the reading (the heat pump's own
outdoor reading: with the alternative sensor its colder value) or, without limits, the highest frequency of the map.
Every lookup takes the outlet (flow) temperature; without one REF_FLOW. No Home Assistant."""
from __future__ import annotations

import copy
import math

import numpy as np

from ..config import CFG
from .physics import CW as CW, cw as cw  # kW per (l/min · K) (physics.yaml): CW water, cw() the liquid now
from .capacity import plan_reading
from .frequency_limits import step_at

_U = CFG["unit_map"]
RH_DEFAULT = float(_U["rh_default"])       # % RH for a lookup without the outdoor humidity
REF_FLOW = float(_U["ref_flow_c"])         # °C outlet when a caller has none
DEFAULT_LPM = float(_U["default_lpm"])     # l/min when the pump's usual flow is unknown
COP_RANGE = tuple(CFG["heat_pump"]["model_cop_range"])


def cop_of(q, power):
    """The COP of heat q (kW) for this electricity (kW; None or NaN, not known: the lowest), within COP_RANGE; for
    numbers or arrays."""
    cop = np.maximum(q, 0.05) / (math.nan if power is None else power)
    cop = np.minimum(COP_RANGE[1], np.fmax(COP_RANGE[0], cop))      # fmax: NaN gives the lowest
    return cop if np.ndim(cop) else float(cop)


def _limit_at(rows: list[dict] | None, reading: float | None, key: str) -> float | None:
    """A frequency-limit value at a reading: the nearest grid point at or above it (conservative: the
    maximum steps down between grid points, so the warmer one's is never above the true one)."""
    if not rows or reading is None or not math.isfinite(reading):
        return None
    pts = [(r["outdoor_c"], r[key]) for r in rows if isinstance(r.get(key), (int, float))]
    if not pts:
        return None
    warmer = [p for p in pts if p[0] >= reading]
    return float((warmer[0] if warmer else pts[-1])[1])


# ------------------------------------------------------------------------------------------------ the common part
class _Unit:
    """The interface every source gives: heat(hz) at an air and outlet, hz and electricity for a heat, the COP, the
    minimum and maximum output. heat, by_heat, hz_for, cop and qmin take numbers, or arrays that broadcast together,
    and give the same back (an electricity that is not known is None, in an array NaN).
    ``limits``: the Model's frequency limits (frequency_limits.resolve rows) or None;
    ``steps``: the compressor's maximum-frequency steps [(up_to_c or None, max_hz)] (fitting.freq_steps) or None.
    The loaded map is shared and never changed: bound() gives a view with this heat pump's limits, steps and flow."""
    source = ""
    limits: list[dict] | None = None
    steps: list | None = None

    def bound(self, limits: list[dict] | None = None, steps: list | None = None, lpm: float | None = None):
        """A view of these numbers with the frequency limits, the maximum-frequency steps and the usual flow in use
        (a shallow copy: the map's values are shared, the original stays as loaded)."""
        u = copy.copy(self)
        u.limits, u.steps = limits, steps
        if lpm is not None:
            u.lpm = float(lpm)
        return u

    def __deepcopy__(self, memo):              # Params.as_dict deep-copies: the unit is shared, read-only
        return self

    def min_hz(self, reading: float | None) -> float:
        """The minimum stable frequency at the reading (else the minimum frequency; no reading: the lowest of them).
        The reading is judged as the plan's limits are (capacity.plan_reading: 0.5 K warmer, whole degrees)."""
        if np.ndim(reading):
            return np.array([self.min_hz(r) for r in reading])
        if reading is None:
            for k in ("min_stable_hz", "min_hz"):
                v = [r[k] for r in self.limits or [] if isinstance(r.get(k), (int, float))]
                if v:
                    return float(min(v))
            return self.bottom_hz()
        r = plan_reading(reading)
        v = _limit_at(self.limits, r, "min_stable_hz") or _limit_at(self.limits, r, "min_hz")
        return v if v else self.bottom_hz()

    def max_hz(self, reading: float | None) -> float | None:
        """The maximum frequency at the reading: the compressor's steps when known (as the live steering and the
        plan's capacity use them), else the grid rows' nearest warmer point; the reading judged as the plan's limits are
        (capacity.plan_reading: 0.5 K warmer, whole degrees; the same rule as capacity.plan_limit)."""
        r = plan_reading(reading)
        if self.steps and r is not None:
            v = step_at(self.steps, r)
            if v is not None:
                return float(v)
        return _limit_at(self.limits, r, "max_hz")

    def heat(self, hz: float, air: float, flow: float | None = None, rh: float | None = None) -> float:
        raise NotImplementedError

    def by_heat(self, q: float, air: float, flow: float | None = None, rh=None, irr=None, wind=None
                ) -> tuple[float, float | None]:
        """(Hz, electricity kW or None) for heat q."""
        raise NotImplementedError

    def hz_for(self, q: float, air: float, flow: float | None = None, rh: float | None = None) -> float:
        hz = np.where(np.asarray(q) > 0, np.maximum(0.0, self.by_heat(q, air, flow, rh)[0]), 0.0)
        return hz if hz.ndim else float(hz)

    def cop(self, q: float, air: float, flow: float | None = None, rh=None, irr=None, wind=None) -> float:
        return cop_of(q, self.by_heat(np.maximum(q, 0.05), air, flow, rh, irr, wind)[1])

    def qmin(self, air: float, flow: float | None = None, reading: float | None = None, rh: float | None = None
             ) -> float:
        return self.heat(self.min_hz(air if reading is None else reading), air, flow, rh)

    def qmax(self, air: float, flow: float | None = None, reading: float | None = None, rh: float | None = None
             ) -> float:
        hz = self.max_hz(air if reading is None else reading)
        return max(0.0, self.heat(hz if hz else self.top_hz(), air, flow, rh))

    def top_hz(self) -> float:
        """The highest frequency the numbers cover (the maximum without frequency limits)."""
        raise NotImplementedError

    def bottom_hz(self) -> float:
        """The lowest frequency the numbers cover (the minimum without frequency limits)."""
        raise NotImplementedError

    def key(self) -> tuple:
        """Changes when the unit's numbers change (the live heat-per-Hz trim restarts then)."""
        return (self.source,)

    def info(self) -> dict:
        return {"source": self.source}
