"""The heat pump's own heating curve (weather compensation), set from the House model after each nightly fit, so the
HeishaMon fallback rules (and the heat pump itself without HeishaOpt) heat about right (refactor step 7).

Two points, a straight line between them, flat beyond (Panasonic's curve):
  * cold point: the coldest outdoor temperature in the local weather history (not below COLD_FLOOR_C), with the flow
    temperature the House model needs there: Q = heat_loss·(T_room − T_out) − internal_heat_gain;
    the water's mean = T_room + (Q/U)^(1/n) (the emitters); flow = mean + ΔT/2 with ΔT = Q / (cp · flow rate);
  * warm point: where that needed flow temperature falls to the floor, T_room + Heat_Delta (HeishaMon TOP23, the heat
    pump's start / stop hysteresis) + FLOOR_MARGIN_K: below the floor the heat pump would never start; flat above it.
Water temperatures in whole degrees (the cold one rounded up), outdoor temperatures in whole degrees. A point is written
only when it moves at least MIN_MOVE_K (EEPROM writes).

The House model works on the true water temperature; the heat pump holds its curve by its own raw outlet reading, which
reads the water sensors' offset (water_offset_k, measured_history.WaterCal) above it. So both water points are written
on the heat pump's raw scale: the true value + the offset (0 with *Correct the water temperatures* off), as the direct
water target (heatpump/live.py). The outdoor points stay where the true curve puts them."""
from __future__ import annotations

from dataclasses import dataclass
import math

from ..config import CFG
from .unit_view import cw                    # the heating liquid: kW per (l/min · K)

_H = CFG["heat_curve"]
COLD_FLOOR_C = _H["cold_floor_c"]          # °C: the cold point never below this
FLOOR_MARGIN_K = _H["floor_margin_k"]      # K above room + Heat_Delta
MIN_MOVE_K = _H["min_move_k"]              # K: a point is written only when it moves this much
DEFAULT_HEAT_DELTA = _H["default_heat_delta_k"]   # K: Heat_Delta when HeishaMon does not report it
DEFAULT_LPM = _H["default_flow_lpm"]       # l/min: the flow rate before one was seen while running


@dataclass
class Curve:
    outside_low: float      # °C: the cold point's outdoor temperature
    target_low: float       # °C: water there (the higher water temperature)
    outside_high: float     # °C: the warm point's outdoor temperature
    target_high: float      # °C: water there and above (the floor)

    def as_dict(self) -> dict:
        return {"outside_low": self.outside_low, "target_low": self.target_low,
                "outside_high": self.outside_high, "target_high": self.target_high}


def needed_flow(t_out: float, heat_loss: float, gain: float, room: float, u: float, n: float, lpm: float) -> float:
    """The flow temperature the house needs at an outdoor temperature (steady state)."""
    q = heat_loss * (room - t_out) - gain
    if q <= 0:
        return room
    mean = room + (q / max(1e-6, u)) ** (1.0 / max(0.5, n))
    dt = q / (cw() * lpm) if lpm and lpm > 0 else 0.0
    return mean + dt / 2.0


def compute(coldest: float | None, heat_loss: float, gain: float, room: float, u: float, n: float, lpm: float,
            heat_delta: float | None = None, water_offset: float = 0.0) -> Curve | None:
    """The curve for these House model values (None when they make no sense), its water points on the heat pump's raw
    scale (+ water_offset, the water sensors' offset in K)."""
    if heat_loss is None or heat_loss <= 0 or u is None or u <= 0 or n is None or room is None:
        return None
    t_cold = max(COLD_FLOOR_C, float(coldest if coldest is not None else COLD_FLOOR_C))
    floor = room + (DEFAULT_HEAT_DELTA if heat_delta is None else heat_delta) + FLOOR_MARGIN_K
    f = lambda t: needed_flow(t, heat_loss, gain, room, u, n, lpm)
    w_cold = f(t_cold)
    wo = float(water_offset or 0.0)
    target_high = float(round(floor + wo))
    if w_cold <= floor:                                       # mild house or climate: flat at the floor
        return Curve(float(math.floor(t_cold)), target_high, float(math.floor(t_cold)) + 1, target_high)
    lo, hi = t_cold, t_cold + 60.0                            # the needed flow falls as it gets warmer
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) > floor else (lo, mid)
    return Curve(float(math.floor(t_cold)), float(math.ceil(w_cold + wo - 1e-9)), float(round(hi)), target_high)


def changes(new: Curve, cur: dict) -> dict:
    """The points to write: those that moved at least MIN_MOVE_K from the heat pump's values (unknown: written)."""
    out = {}
    for k, v in new.as_dict().items():
        c = cur.get(k)
        if c is None or abs(float(c) - v) >= MIN_MOVE_K:
            out[k] = v
    return out


# the HeishaMon integration's entities (number.<prefix>z1_heat_curve_<key>_temp): its own names pair target_low with
# outside_low ("Target water temperature at lowest outside temperature")
ENTITY_SUFFIX = {k: f"z1_heat_curve_{k}_temp" for k in ("target_high", "target_low", "outside_high", "outside_low")}
