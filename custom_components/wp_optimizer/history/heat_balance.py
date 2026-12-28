"""The heat balance (the panel's What it learned): the house's heat demand over a day against the most the heat pump can
give, per outdoor temperature. Pure; fit_run.LocalFit gathers what it reads and runs it in the executor."""
from __future__ import annotations

import functools
import math
from typing import NamedTuple

import numpy as np

from ..config import CFG
from ..models.capacity import alt_reading, plan_limit
from ..models.house_model import WIND_REF, Params, flow_for, local_air, sun_kw, unit_of
from ..models.rounding import rnd
from ..plan.step_physics import qmax_at
from . import climate

_S = CFG["heat_balance"]
WINDY = _S["windy_kmh"]
SUNNY = _S["sunny_wm2"]
WATER_STEP = _S["water_step_c"]            # °C: the search for the warmest room reads the fitted model this far apart
WATER_FROM = float(_S["room_range_c"][0])          # °C: ... from the coldest room on
_LOW, _HIGH = _S["outdoor_range_c"]
OUTDOOR = range(_LOW, _HIGH + 1)                   # °C, the panel's points
_LOW, _HIGH = _S["room_range_c"]
ROOMS = [k / 10.0 for k in range(_LOW * 10, _HIGH * 10 + 1)]         # °C, the rooms tried for the warmest it holds
_LOW, _HIGH = _S["crossing_range_c"]
CROSSING = [k / 10.0 for k in range(_HIGH * 10, _LOW * 10 - 1, -1)]    # °C outdoors, from warm to cold


class Inputs(NamedTuple):
    """What the balance reads."""
    p: Params
    s: object                              # the plan's Settings
    target: float                          # °C, the comfort target
    steps: list | None                     # the compressor's maximum-frequency steps
    learned: bool                          # the fitted model's heat at the frequency limit; else the output settings
    alt: bool                              # the alternative sensor is in use ...
    alt_line: tuple[float, float]          # ... and reads with this offset and slope
    climate: dict | None


def balance(inputs: Inputs) -> dict:
    """Demand: the house model's steady heat to hold the comfort target, no sun, the mean internal heat gain, at the
    reference wind (WIND_REF km/h); as a band from a calm sunny day (SUNNY) to a windy grey day (WINDY, no sun).
    Maximum: the learned capacity at the frequency limit of the expected heat-pump reading, without and with the
    alternative sensor (calm reference wind; the fitted model's heat at that frequency), else the output settings;
    and what the emitters give at the maximum water temperature. Below `short_below` (°C) the demand is more than the
    heat pump without the alternative sensor gives over a day, or needs hotter water than Max flow temperature; below
    `short_below_alt` the same with it; `short_below_hp`: by the heat pump alone (with the sensor when it is in use)."""
    b, alt, clim = _Balance(inputs), inputs.alt, inputs.climate
    return {"target": inputs.target, "wind_kmh": [WIND_REF, WINDY], "sun_wm2": SUNNY,
            "radiators_kw": _kw(b.emitters()), "flow_max": inputs.s.flow_max,
            "capacity": "fitted model" if inputs.learned else "settings",
            "short_below": b.short_below(False), "short_below_alt": b.short_below(True) if alt else None,
            "short_below_hp": b.short_below(alt, water=False),
            "short_below_range": [b.short_below(False, 0.0, SUNNY), b.short_below(False, WINDY)],
            "short_below_alt_range": [b.short_below(True, 0.0, SUNNY), b.short_below(True, WINDY)] if alt else None,
            # per °C: typical day (reference wind, no sun), windy grey day (worst), the maximum without and with the
            # alternative sensor, calm sunny day (best)
            "points": [[t, _kw(b.demand(t, WIND_REF)), _kw(b.demand(t, WINDY)), _kw(b.most(t, False)),
                        _kw(b.most(t, True) if alt else None), _kw(b.demand(t, 0.0, SUNNY))] for t in OUTDOOR],
            # per °C: the warmest room held over a day, typical / windy grey (worst) / calm sunny (best), with the
            # alternative sensor when it is in use
            "max_room": [[t, b.warmest_room(t, alt), b.warmest_room(t, alt, WINDY),
                          b.warmest_room(t, alt, 0.0, SUNNY)] for t in OUTDOOR],
            # per °C: days per year with that daily mean outdoor temperature here, and the share of winters with a day
            # that cold or colder (None: not fetched yet)
            "climate": [[t, climate.days_per_year(clim, t), climate.winter_chance(clim, t)] for t in OUTDOOR]
            if clim else None,
            "climate_years": len((clim or {}).get("winter_min") or []) or (clim or {}).get("years")}


def _kw(v: float | None) -> float | None:
    return None if v is None else rnd(v, "power_kw")


class _Balance:
    """The heat pump's heat comes from one table, worked out at once: every outdoor temperature by WATER_STEP of water,
    linear in between. Asking for every room took 8 s on a Home Assistant Green (#80)."""

    def __init__(self, inputs: Inputs):
        self.inputs, self.p, self.s = inputs, inputs.p, inputs.s
        self.most = functools.lru_cache(maxsize=None)(self._most)
        self._table = functools.lru_cache(maxsize=None)(self._table)

    def demand(self, t: float, wind: float, sun: float = 0.0, room: float | None = None) -> float:
        """kW to hold the room (None: the comfort target) at outdoor t."""
        p, room = self.p, self.inputs.target if room is None else room
        return max(0.0, (p.heat_loss + p.heat_loss_wind * wind) * (room - t) - p.internal_heat_gain
                   - sun_kw(p, sun, sun))

    def _most(self, t: float, alt: bool) -> float | None:
        """The most kW at outdoor t, with the alternative sensor or without, at the water the demand takes; None: not
        known."""
        if not self.inputs.learned:
            air = self._air(t)
            return None if alt else qmax_at(self.p, self.s, air, None, air)
        water = flow_for(self.p, self.demand(t, WIND_REF), self.inputs.target)
        heat = self._heat(t, alt, water)
        return max(heat, self.most(t, False) or 0.0) if alt and heat is not None else heat

    def most_at(self, t: float, alt: bool, water: float) -> float | None:
        """The same at this water temperature (at most Max flow temperature)."""
        if not self.inputs.learned:
            return self.most(t, alt)
        heat = self._heat(t, alt, water)
        return max(heat, self.most_at(t, False, water) or 0.0) if alt and heat is not None else heat

    def _air(self, t: float) -> float:
        """The air at the unit (the model's), its reading without the alternative sensor."""
        return t + local_air(self.p, 0.0, WIND_REF)

    def _heat(self, t: float, alt: bool, water: float) -> float | None:
        """The heat pump's kW at the frequency limit and this water temperature (at most Max flow temperature)."""
        table = self._table(alt)
        if table is None:
            return None
        row = table[round((CROSSING[0] - t) * 10)]
        place = max(0.0, (min(self.s.flow_max, water) - WATER_FROM) / WATER_STEP)
        node = min(math.floor(place), len(row) - 2)
        return row[node] + (place - node) * (row[node + 1] - row[node])

    def _table(self, alt: bool) -> list[list[float]] | None:
        """_heat() at every outdoor temperature of CROSSING, by WATER_STEP from WATER_FROM; None: no limits known."""
        air = [self._air(t) for t in CROSSING]
        hz = [plan_limit(self.inputs.steps, alt_reading(t, *self.inputs.alt_line) if alt else a)
              for t, a in zip(CROSSING, air)]
        if None in hz:
            return None
        water = np.arange(WATER_FROM, self.s.flow_max + 2 * WATER_STEP, WATER_STEP)
        return unit_of(self.p).heat(np.array(hz)[:, None], np.array(air)[:, None], water).tolist()

    def too_hot(self, heat: float, room: float, water: float | None = None) -> bool:
        """The emitters need hotter water than Max flow temperature for this heat (water: what they need, if known)."""
        if self.p.emitter_u <= 0 or heat <= 0:
            return False
        return (flow_for(self.p, heat, room) if water is None else water) > self.s.flow_max + 1e-6

    def emitters(self) -> float | None:
        """The most the emitters give at Max flow temperature; None: not known."""
        p, room = self.p, self.inputs.target
        if p.emitter_u <= 0:
            return None
        low, high = 0.0, p.emitter_u * max(0.0, self.s.flow_max - room) ** p.emitter_n
        for _ in range(30):
            middle = 0.5 * (low + high)
            low, high = (low, middle) if self.too_hot(middle, room) else (middle, high)
        return low

    def short_below(self, alt: bool, wind: float = WIND_REF, sun: float = 0.0, water: bool = True) -> float | None:
        """°C outdoors below which the demand is more than the most (water: or needs too hot water); None: never."""
        for k, t in enumerate(CROSSING):
            most = self.most(t, alt)
            if most is None:
                return None
            need = self.demand(t, wind, sun)
            if need > most or (water and self.too_hot(need, self.inputs.target)):
                return rnd(t + 0.05 if k else t, "temperature")
        return None

    def warmest_room(self, t: float, alt: bool, wind: float = WIND_REF, sun: float = 0.0) -> float | None:
        """The warmest room (24 h mean, one of ROOMS) the heat pump holds at outdoor t: the demand at that room within
        the most it can give at the water it then needs, and that water within Max flow temperature. None: not known."""
        warmest = ROOMS[0]
        for room in ROOMS:
            need = self.demand(t, wind, sun, room)
            water = flow_for(self.p, need, room)
            if self.too_hot(need, room, water):
                break
            most = self.most_at(t, alt, water)
            if most is None:
                return None
            if need > most:
                break
            warmest = room
        return warmest
