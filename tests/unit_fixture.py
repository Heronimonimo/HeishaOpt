"""A stand-in heat pump for tests (the former code defaults; the integration itself has only fitted models): heat =
hz_c + Hz·(hz_kw0 + hz_kw1·T), COP = k·Carnot + d·frost zone + m, fixed minimum / maximum output lines without
frequency limits. Keyword arguments replace the numbers."""
from __future__ import annotations

import importlib

import numpy as np

_U = importlib.import_module("wpo.models.unit_view")    # the test sets up the "wpo" package (custom_components/wp_optimizer)
FrequencyLimits = importlib.import_module("wpo.models.frequency_limits").FrequencyLimits
COP_RANGE, REF_FLOW, _Unit = _U.COP_RANGE, _U.REF_FLOW, _U._Unit

NUMBERS = {"cop_k": 0.45, "cop_defrost": -0.4, "cop_m": 0.3, "qmin": 1.2, "qmin_out": 0.0, "qmax0": 5.0,
           "qmax1": 0.08, "cop_part": 0.12, "hz_kw0": 0.14, "hz_kw1": 0.0046, "hz_c": 0.0, "min_hz": 18.0, "top_hz": 90.0}


def _carnot(t_flow, t_out):
    return (t_flow + 273.15) / np.maximum(5.0, t_flow - t_out)


def _frost(t_out):
    return np.maximum(0.0, np.minimum(1.0, 1.0 - (t_out - 1.0) / 6.0))


class DefaultUnit(_Unit):
    source = "test defaults"

    def __init__(self, limits: list[dict] | None = None, steps: list | None = None, **numbers) -> None:
        """limits: Frequency limit rows; steps: the maximum's [(reading up to, Hz), ...] (None: as the rows)."""
        unknown = set(numbers) - set(NUMBERS)
        if unknown:
            raise TypeError(f"unknown unit numbers: {sorted(unknown)}")
        self.v = {**NUMBERS, **numbers}
        if limits:
            steps = steps or [(r["outdoor_c"], r["max_hz"]) for r in limits[:-1]] + [(None, limits[-1]["max_hz"])]
            self.limits = FrequencyLimits(limits, [{"up_to_c": up, "max_hz": hz} for up, hz in steps])

    def _kw(self, air):
        return np.maximum(0.03, self.v["hz_kw0"] + self.v["hz_kw1"] * air)

    def heat(self, hz, air, flow=None, rh=None, lpm=None):
        heat = np.where(np.asarray(hz) > 0, np.maximum(0.0, self.v["hz_c"] + hz * self._kw(air)), 0.0)
        return heat if heat.ndim else float(heat)

    def by_heat(self, q, air, flow=None, rh=None, lpm=None):
        v = self.v
        f = REF_FLOW if flow is None else flow
        c = v["cop_k"] * _carnot(f, air) + v["cop_defrost"] * _frost(air) + v["cop_m"]
        power = q / np.minimum(COP_RANGE[1], np.maximum(COP_RANGE[0], c))
        hz = np.maximum(0.0, (q - v["hz_c"]) / self._kw(air))
        return (hz, power) if np.ndim(power) else (float(hz), float(power))

    def qmin(self, air, flow=None, reading=None, rh=None):
        if self.limits:
            return super().qmin(air, flow, reading, rh)
        return self.v["qmin"] + self.v["qmin_out"] * air

    def qmax(self, air, flow=None, reading=None, rh=None):
        if self.limits and self.max_hz(air if reading is None else reading):
            return super().qmax(air, flow, reading, rh)
        return max(self.qmin(air, flow, reading, rh), self.v["qmax0"] + self.v["qmax1"] * air)

    def top_hz(self) -> float:
        return self.v["top_hz"]

    def bottom_hz(self) -> float:
        return self.v["min_hz"]

    def key(self) -> tuple:
        return (self.source, tuple(sorted(self.v.items())))
