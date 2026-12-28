"""The heat pump from the fitted model that ships with HeishaOpt (ADR-0013): a refrigerant cycle per Model, heat in,
electricity and compressor frequency out. FittedUnit is the unit view (unit_view.py) the plan, the steering and the
learning use.

fitted_model.json: the parameters all Models share (theta: fitted; fixed: assumed, tools/modelbuild/config/fitted.yaml
explains them) and per Model its refrigerant, displacement (disp, cm³;
null: the shared ln_dm), rated flow (rf, l/min) and pressure drop inside the unit (dp, kPa), its fan's air flow (air,
m³/min) and compressor (sc: subcooler, vi: vapour injection). refrigerants.npz: each refrigerant's enthalpies and densities,
per 1 K evaporating (from -50 °C) and condensing temperature (from 10 °C). Both are written by
the model build (tools/modelbuild/fitted), which fits theta with the formula below. It is worked out for many points at once with NumPy alone: the one unknown, the
evaporating temperature, in a fixed number of secant steps.

What the model itself does not know comes from the Model's catalogue entry (catalogue.py): its lowest and highest
frequency, and the electricity at which the heat pump limits its current. No Home Assistant."""
from __future__ import annotations

import functools
import json
import math
import os

import numpy as np

from ..config import CFG
from .physics import CP_AIR, CW, EPS, H_FUS, H_VAP, P_ATM, PHYS, T0_K, cw
from .unit_view import DEFAULT_LPM, REF_FLOW, RH_DEFAULT, _Unit

HERE = os.path.dirname(os.path.abspath(__file__))
_F = CFG["fitted_unit"]
STEPS = _F["steps"]                                # rounds for the evaporating temperature, the last one its result
HZ_STEPS = _F["hz_steps"]                          # the same from a frequency, where the heat is unknown too
SEARCH = _F["search_rounds"]                       # rounds for the heat at the current limit
BLOCK = _F["block"]                                # points at a time: their arrays fit the processor's cache
SOURCE = "fitted model"
MIN_HEAT, MIN_LPM = _F["min_heat_kw"], _F["min_lpm"]          # less is taken as this
START_HZ, START_HZ_FROM, START_HZ_TO = _F["start_hz_per_kw"], *_F["start_hz_range"]
START_KW, START_K, START_K_LOAD = _F["start_kw_per_hz"], _F["start_coil_k"], _F["start_coil_k_per_load"]
START_WET = _F["start_moisture_per_k"]
MOVE_K, SLOPE_LOW, SLOPE_HIGH = _F["max_step_k"], *_F["slope_range"]
HZ_LOW, HZ_HIGH = _F["hz_range"]                   # Hz outside this are held at it
LIMIT_SLOPE, LIMIT_LOW, LIMIT_HIGH = _F["limit_slope"], *_F["limit_slope_range"]
FROST_FROM, FROST_TO, FROST_STEP = _F["moisture_table_c"]     # °C: the table of the air's moisture at the coil
MIN_RATIO = _F["min_ratio"]
AIR_KJ, ICE_KJ, MELT_KJ = CP_AIR / 1000, (H_VAP + H_FUS) / 1000, H_FUS / 1000      # kJ/(kg·K), kJ/kg, kJ/kg
AIR_KG = P_ATM / float(PHYS["air"]["gas_constant_j_per_kg_k"])                     # kg/m³ x K
OVER_WATER, OVER_ICE = (tuple(map(float, PHYS["water_phase"][k])) for k in ("magnus_over_water", "magnus_over_ice"))


def _read(name: str) -> dict:
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


_MODEL = _read("fitted_model.json")    # read at import (Home Assistant imports in an executor)
VERSION = _MODEL["version"]


@functools.lru_cache(maxsize=None)
def _refrigerant(name: str) -> tuple:
    """(highest condensing °C, suction enthalpy, its density, enthalpy at the condenser's end, compression work, pressure
    ratio) of refrigerants.npz."""
    with np.load(os.path.join(HERE, "refrigerants.npz")) as f:
        return tuple(f[f"{name}_{k}"].astype(float) for k in ("top", "h1", "rho", "h3", "wi", "pr"))


def _magnus(over, t):
    return over[0] * np.exp(over[1] * t / (over[2] + t))


def _psat(t):
    """Saturation pressure of water vapour (Pa), below 0 °C over ice."""
    return np.where(t < 0, _magnus(OVER_ICE, t), _magnus(OVER_WATER, t))


def _moisture(pressure):
    """kg water per kg dry air."""
    return EPS * pressure / (P_ATM - pressure)


def _moisture_of(air, rh):
    """... of outdoor air at the relative humidity a weather station reports: over liquid water, also below 0 °C."""
    return _moisture(np.minimum(rh / 100 * _magnus(OVER_WATER, air), _psat(air)))


def _line(table, x):
    """A table read linearly at x (in rows from its start, held at its ends)."""
    x = np.clip(x, 0.0, len(table) - 1.001)
    i = x.astype(np.intp)
    part, low = x - i, table[i]
    return low + (table[i + 1] - low) * (part[..., None] if table.ndim > 1 else part)


def _where(mask, *points):
    """The points (numbers or arrays) where mask is true."""
    return [np.broadcast_to(x, mask.shape)[mask] for x in points]


class FittedUnit(_Unit):
    """One Model. entry: its catalogue entry; lpm: the flow for lookups without one (the pump's usual flow); pump_kw: the
    pump's electricity at a flow; model: other numbers than the shipped ones (the fit). heat() and by_heat() take
    numbers, or arrays that broadcast together. Its tables take a moment to make: do that in the executor. ValueError
    when the fitted model does not have this Model."""
    source = SOURCE

    def __init__(self, entry: dict, lpm: float = DEFAULT_LPM, pump_kw=None,
                 model: dict = _MODEL) -> None:
        self.code = entry["code"]
        if self.code not in model["units"]:
            raise ValueError(f"the fitted model has no {self.code}")
        self.lpm, self.pump_kw = float(lpm), pump_kw or (lambda _l: 0.0)
        self.range, self.most_kw = hz_range(entry), entry.get("current_limit_kw")
        self.p, self.u, self.a = model["theta"], model["units"][self.code], model["fixed"]
        self._tables()

    def _tables(self) -> None:
        """This Model's compressor over evaporating x condensing temperature."""
        p, u, a = self.p, self.u, self.a
        top, h1, rho, h3, work, ratio = _refrigerant(u["ref"])
        self.top, self.h1, self.h3, self.width = float(top), h1, h3, len(h3)
        disp = np.exp(p["ln_dm"]) if u["disp"] is None else u["disp"]
        log = np.log(np.maximum(ratio, MIN_RATIO))
        slope, size_power = a["filling_slope"][u["ref"]]
        filling = np.clip(p["v0"] * np.exp(-slope * (disp / a["filling_size_cm3"]) ** size_power
                                           * (ratio - a["filling_ratio"])), *a["filling_range"])
        over = log - p["ln_pr0"]
        efficiency = p["e0_" + u["ref"]] * (1 + p["sc"] * u["sc"] + p["vi"] * u["vi"]) * np.exp(
            -p["pr_curv"] * over ** 2 - p["pr_cub"] * np.maximum(over, 0) ** 3
            - (a["size_cm3"] / disp - 1) * (p["k0"] + p["k1"] * (log - a["size_ln_ratio"])))
        # per point: the work per kg without the frequency's losses, and the Hz per kg/s
        self.compressor = np.stack((work / efficiency, 1 / (rho[:, None] * disp * 1e-6 * filling)), -1).reshape(-1, 2)
        coil = np.arange(FROST_FROM, FROST_TO, FROST_STEP)
        # the air's moisture at the coil, and the share of what it leaves there that freezes
        self.coil = np.stack((_moisture(_psat(coil)), 1 / (1 + np.exp((coil - a["freezes_at_c"]) / a["freezes_within_k"]))), -1)

    # ------------------------------------------------------------------------------------------------ the cycle
    def _at(self, evap, cond):
        """(enthalpy at the suction, at the condenser's end, work per kg, Hz per kg/s) at these temperatures."""
        y = np.clip(cond - self.a["cond_from_c"], 0.0, self.width - 1.001)
        j = y.astype(np.intp)
        y -= j
        x = np.clip(evap - self.a["evap_from_c"], 0.0, len(self.h1) - 1.001)
        i = x.astype(np.intp)
        x -= i
        k, table, part = i * self.width + j, self.compressor, y[..., None]
        low, high = table[k], table[k + self.width]
        low += (table[k + 1] - low) * part
        high += (table[k + self.width + 1] - high) * part
        low += (high - low) * x[..., None]
        suction, end = self.h1[i], self.h3[j]
        return suction + (self.h1[i + 1] - suction) * x, end + (self.h3[j + 1] - end) * y, low[..., 0], low[..., 1]

    def _water_k(self, lpm):
        """kW/K from the refrigerant to the water."""
        return lpm * cw() * (1 - np.exp(-np.exp(self.p["ln_uac"]) * np.sqrt(lpm * self.u["rf"]) / (lpm * CW)))

    def _air_side(self, q, air):
        """(the fan's speed, the air through the coil that counts, kg/s) at heat q."""
        fan = np.clip(q / (self.a["fan_load"] * self.u["air"]), *self.a["fan_load_range"]) ** self.p["n_air"]
        return fan, ((1 - np.exp(-np.exp(self.p["ln_ntu_e"]) / np.sqrt(fan))) * fan
                     * self.u["air"] / 60 * AIR_KG / (T0_K + air))

    def _next_evap(self, evap, last, kg_s, taken, air, air_k, moisture):
        """The evaporating temperature nearer to where the coil takes from the air what the refrigerant takes up (kg_s x
        taken): a secant step. last: the one before; with it, what this step leaves for the next, and the ice (kg/s)."""
        at_coil = _line(self.coil, (evap - FROST_FROM) / FROST_STEP)[..., 0]
        wet = np.maximum(moisture - at_coil, 0.0)
        off = kg_s * taken - air_k * (AIR_KJ * (air - evap) + ICE_KJ * wet)
        if last is None:
            step = -off / (air_k * (AIR_KJ + ICE_KJ * np.where(wet > 0, at_coil * START_WET, 0)))
        else:
            slope = (evap - last[0]) / np.where(off == last[1], 1.0, off - last[1])
            step = -off * np.clip(slope, SLOPE_LOW / air_k, SLOPE_HIGH / air_k)
        found = np.clip(evap + np.clip(step, -MOVE_K, MOVE_K), air - self.a["coil_below_air_k"][1],
                        air - self.a["coil_below_air_k"][0])
        at_coil = _line(self.coil, (found - FROST_FROM) / FROST_STEP)
        return found, (evap, off), air_k * np.maximum(moisture - at_coil[..., 0], 0.0) * at_coil[..., 1]

    def _loss(self, hz):
        """The compressor's work for these frequencies, x the work without their losses."""
        speed = hz / self.a["loss_hz"]
        return 1 + self.p["loss_low"] / speed + self.p["loss_high"] * speed * speed

    def _power(self, compressor, fan):
        return compressor + self.p["elec0"] + self.p["fan"] * self.u["air"] / 1000 * fan ** self.a["fan_power"]

    def _defrosted(self, frost, gross):
        """The share of the heat that is left after the defrosts."""
        return 1 - np.minimum(self.p["kdef"] * frost * MELT_KJ / gross, self.a["defrost_most"])

    def _cycle(self, q, air, ret, lpm, moisture):
        """solve() for one block."""
        cond_k, (fan, air_k) = self._water_k(lpm), self._air_side(q, air)
        gross, hz = q, np.clip(q * START_HZ, START_HZ_FROM, START_HZ_TO)                       # with what the defrosts take
        evap, last = air - START_K - START_K_LOAD * q / air_k, None
        for n in range(STEPS):
            suction, end, work, per_kg = self._at(evap, np.minimum(ret + gross / cond_k, self.top))
            for _ in range(2 if n < STEPS - 1 else 3):              # the losses that go with the frequency
                used = work * self._loss(hz)
                kg_s = gross / (suction - end + used)
                hz = np.clip(kg_s * per_kg, HZ_LOW, HZ_HIGH)
            if n < STEPS - 1:
                evap, last, frost = self._next_evap(evap, last, kg_s, suction - end, air, air_k, moisture)
                gross = q / self._defrosted(frost, gross)
        return self._power(kg_s * used, fan), hz

    def _cycle_at(self, hz, air, out, water_kw, lpm, moisture):
        """solve_hz() for one block: the frequency gives the refrigerant's flow, so the heat comes along."""
        cond_k, loss = self._water_k(lpm), self._loss(hz)
        q = gross = hz * self.u["air"] * START_KW
        evap, last = air - START_K - START_K_LOAD * q / self._air_side(q, air)[1], None
        for n in range(HZ_STEPS):
            fan, air_k = self._air_side(q, air)
            suction, end, work, per_kg = self._at(evap, np.minimum(out - q * water_kw + gross / cond_k, self.top))
            kg_s, used = hz / per_kg, work * loss
            gross = kg_s * (suction - end + used)
            evap, last, frost = self._next_evap(evap, last, kg_s, suction - end, air, air_k, moisture)
            q = gross * self._defrosted(frost, gross)
        return self._power(kg_s * used, fan), q

    def solve(self, q, air, ret, rh, lpm) -> tuple[np.ndarray, np.ndarray]:
        """(electricity kW without the pump, Hz) for heat q at this return temperature, in arrays."""
        return self._blocks(self._cycle, rh, np.maximum(q, MIN_HEAT), air, ret, lpm)

    def solve_hz(self, hz, air, out, rh, lpm, ret=None) -> tuple[np.ndarray, np.ndarray]:
        """(electricity kW without the pump, heat kW) at this frequency and outlet, or this return temperature."""
        fixed = ret is not None
        return self._blocks(self._cycle_at, rh, np.maximum(hz, HZ_LOW), air, ret if fixed else out,
                            0.0 if fixed else 1.0 / (cw() * lpm), lpm)

    def _blocks(self, cycle, rh, *points) -> tuple[np.ndarray, np.ndarray]:
        """cycle for these points (the second one the outdoor air) and the air's moisture, BLOCK at a time."""
        wet = _moisture_of(np.asarray(points[1], float), RH_DEFAULT if rh is None else np.asarray(rh, float))
        points = np.broadcast_arrays(*points, wet)
        shape, flat = points[0].shape, [np.asarray(x, float).reshape(-1) for x in points]
        out = np.empty((2, flat[0].size))
        for i in range(0, flat[0].size, BLOCK):
            out[:, i:i + BLOCK] = cycle(*(x[i:i + BLOCK] for x in flat))
        return out[0].reshape(shape), out[1].reshape(shape)

    def _at_limit(self, q, air, ret_at, rh, lpm):
        """The heat at which the current limit is reached, searched from q on (secant steps in logarithms: the
        electricity rises faster than the heat); ret_at(q): the return temperature."""
        x, last, slope = np.log(q), None, LIMIT_SLOPE
        for _ in range(SEARCH):
            off = np.log(self.solve(np.exp(x), air, ret_at(np.exp(x)), rh, lpm)[0] / self.most_kw)
            if last is not None:
                moved = x - last[0]
                slope = np.clip((off - last[1]) / np.where(moved == 0, 1.0, moved), LIMIT_LOW, LIMIT_HIGH)
            last = x, off
            x = x - np.clip(off / slope, -1.0, 1.0)
        return np.exp(x)

    # ------------------------------------------------------------------------------------------------ the interface
    def heat(self, hz, air, flow=None, rh=None, lpm=None):
        """Heat (kW) at this Hz and outlet, at most what the current limit allows."""
        out, lp = REF_FLOW if flow is None else flow, self.lpm if lpm is None else np.maximum(MIN_LPM, lpm)
        power, q = self.solve_hz(hz, air, out, rh, lp)
        over = power > (self.most_kw or math.inf)
        if over.any():
            q_, air_, out_, rh_, lp_ = _where(over, q, air, out, RH_DEFAULT if rh is None else rh, lp)
            q[over] = np.minimum(q_, self._at_limit(q_, air_, lambda x: out_ - x / (cw() * lp_), rh_, lp_))
        q = np.where(np.asarray(hz) > 0, q, 0.0)
        return q if q.ndim else float(q)

    def by_heat(self, q, air, flow=None, rh=None, lpm=None):
        """(Hz, electricity kW incl. the pump and the electronics) for heat q at the outlet flow. Less heat than the
        lowest frequency gives: that frequency and its electricity, not less (#67). More than the current limit allows:
        the frequency where the limit is reached and its electricity."""
        out, lp = REF_FLOW if flow is None else flow, self.lpm if lpm is None else np.maximum(MIN_LPM, lpm)
        ret = out - np.asarray(q) / (cw() * lp)
        power, hz = self.solve(q, air, ret, rh, lp)
        points, low = (np.maximum(q, MIN_HEAT), air, ret, RH_DEFAULT if rh is None else rh, lp), self.range[0]
        under, over = hz < low, power > (self.most_kw or math.inf)
        if under.any():
            _q, air_, ret_, rh_, lp_ = _where(under, *points)
            power[under], hz[under] = self.solve_hz(low, air_, None, rh_, lp_, ret=ret_)[0], low
        if over.any():
            q_, air_, ret_, rh_, lp_ = _where(over, *points)
            at = self._at_limit(q_, air_, lambda _x: ret_, rh_, lp_)
            power[over], hz[over] = self.most_kw, np.maximum(low, self.solve(at, air_, ret_, rh_, lp_)[1])
        power = power + np.reshape([self.pump_kw(x) for x in np.ravel(lp)], np.shape(lp))
        return (hz, power) if power.ndim else (float(hz), float(power))

    def top_hz(self) -> float:
        return self.range[1]

    def bottom_hz(self) -> float:
        return self.range[0]

    def key(self) -> tuple:
        return (self.source, VERSION, self.code)

    def info(self) -> dict:
        return {"source": self.source, "model_version": VERSION, "lpm": self.lpm, "hz": list(self.range),
                "current_limit_kw": self.most_kw}


def hz_range(entry: dict | None) -> tuple[float, float] | None:
    """(lowest, highest) compressor frequency of a catalogue entry's frequency limits; None without them."""
    known = (entry or {}).get("frequency") or {}
    rows = (known.get("model_rows") or []) + (known.get("series_rows") or [])
    low = [r["min_hz"] for r in rows if isinstance(r.get("min_hz"), (int, float))]
    high = [r["max_hz"] for r in rows + (known.get("max_steps") or []) if isinstance(r.get("max_hz"), (int, float))]
    return (float(min(low)), float(max(high))) if low and high else None
