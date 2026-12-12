"""Power sources may be power sensors (W, kW) or energy meters (Wh, kWh), e.g. HeishaMon S0
pulse counters on a kWh meter. Energy meters are turned into power from their readings."""
from __future__ import annotations

from ..config import CFG

POWER_UNITS = {"W": 0.001, "kW": 1.0, "MW": 1000.0}
ENERGY_UNITS = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}


def unit_kind(unit: str | None) -> tuple[str, float]:
    """('power', factor to kW) or ('energy', factor to kWh). Unknown units count as W."""
    if unit in ENERGY_UNITS:
        return "energy", ENERGY_UNITS[unit]
    return "power", POWER_UNITS.get(unit or "W", 0.001)


class EnergyRate:
    """kW from successive meter readings: Δenergy / Δtime over at least `min_s` seconds.
    A reading that goes down (meter reset) restarts the measurement."""

    def __init__(self, min_s: float = CFG["power"]["rate_min_s"], max_s: float = CFG["power"]["rate_max_s"]) -> None:
        self.min_s, self.max_s = min_s, max_s
        self._ref: tuple[float, float] | None = None
        self.kw: float | None = None

    def update(self, ts: float, kwh: float | None) -> float | None:
        if kwh is None:
            return None                           # unavailable meter: no value, not the last one
        if self._ref is None or kwh < self._ref[1] or ts - self._ref[0] > self.max_s:
            if self._ref is not None and ts - self._ref[0] > self.max_s and kwh >= self._ref[1]:
                self.kw = (kwh - self._ref[1]) / ((ts - self._ref[0]) / 3600)
            self._ref = (ts, kwh)
            return self.kw
        dt = ts - self._ref[0]
        if dt >= self.min_s:                      # also when the reading did not change: then 0 kW
            self.kw = (kwh - self._ref[1]) / (dt / 3600)
            self._ref = (ts, kwh)
        return self.kw
