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
water target (heatpump/live.py). The outdoor points stay where the true curve puts them.

HeishaMon's four values (#52): Z1_Heat_Curve_Target_High_Temp is the water at Z1_Heat_Curve_Outside_Low_Temp (the
cold point), Target_Low the water at Outside_High (the warm point): Panasonic's high water temperature at the low
outdoor temperature. (The HeishaMon integration's entity names say the opposite; its own curve card pairs them this
way, and a unit on its compensation curve reads 48 °C / −11 °C and 35 °C / +5 °C.) In direct mode Target_High holds
the direct water target, which the steering owns: the cold point's water then goes to Target_Low, where the fallback
rules installed before 2026.12.0b33 look for it, and the warm point's water is not written. ``oriented`` reads any four
values the same way.

The fallback rules hold the curve themselves (``rules_points``): in direct mode every water target they send lands in
Target_High, so a curve read back from the four values crept to the cold point's water within hours (#52)."""
from __future__ import annotations

from dataclasses import dataclass
import math

from ..config import CFG
from .rounding import rnd
from .unit_view import cw                    # the heating liquid: kW per (l/min · K)

_H = CFG["heat_curve"]
COLD_FLOOR_C = _H["cold_floor_c"]          # °C: the cold point never below this
FLOOR_MARGIN_K = _H["floor_margin_k"]      # K above room + Heat_Delta
WATER_MIN_C = 20.0                         # °C: the lowest water temperature the heat pump takes
MIN_MOVE_K = _H["min_move_k"]              # K: a point is written only when it moves this much
DEFAULT_HEAT_DELTA = _H["default_heat_delta_k"]   # K: Heat_Delta when HeishaMon does not report it
DEFAULT_LPM = _H["default_flow_lpm"]       # l/min: the flow rate before one was seen while running


@dataclass
class Curve:
    t_cold: float           # °C: the cold point's outdoor temperature (HeishaMon's Outside_Low)
    w_cold: float           # °C: water there and below (the higher water temperature; HeishaMon's Target_High)
    t_warm: float           # °C: the warm point's outdoor temperature (Outside_High)
    w_warm: float           # °C: water there and above (the floor; Target_Low)

    def as_dict(self, direct: bool = False) -> dict:
        """HeishaMon's four values (the keys of ENTITY_SUFFIX). Direct mode: Target_High is the direct water target (not
        written), the cold point's water goes to Target_Low for the fallback rules, the warm point's is left out."""
        if direct:
            return {"outside_low": self.t_cold, "target_low": self.w_cold, "outside_high": self.t_warm}
        return {"outside_low": self.t_cold, "target_high": self.w_cold,
                "outside_high": self.t_warm, "target_low": self.w_warm}

    def water_at(self, t_out: float) -> float:
        """The water temperature at an outdoor temperature: flat beyond the two points, a straight line between."""
        if t_out <= self.t_cold or self.t_warm <= self.t_cold:
            return self.w_cold
        if t_out >= self.t_warm:
            return self.w_warm
        return self.w_cold + (self.w_warm - self.w_cold) * (t_out - self.t_cold) / (self.t_warm - self.t_cold)


def oriented(values: dict) -> Curve | None:
    """HeishaMon's four values as a curve, whatever their names say: the higher water temperature at the lower outdoor
    temperature (as the fallback rules read them). None when one is missing."""
    try:
        o = [float(values[k]) for k in ("outside_low", "outside_high")]
        w = [float(values[k]) for k in ("target_low", "target_high")]
    except (KeyError, TypeError, ValueError):
        return None
    return Curve(min(o), max(w), max(o), min(w))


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
    scale (+ water_offset: the water sensors' offset in K, minus the buffer delta the heat pump adds itself)."""
    if heat_loss is None or heat_loss <= 0 or u is None or u <= 0 or n is None or room is None:
        return None
    t_cold = max(COLD_FLOOR_C, float(coldest if coldest is not None else COLD_FLOOR_C))
    floor = room + (DEFAULT_HEAT_DELTA if heat_delta is None else heat_delta) + FLOOR_MARGIN_K
    f = lambda t: needed_flow(t, heat_loss, gain, room, u, n, lpm)
    w_cold = f(t_cold)
    wo = float(water_offset or 0.0)
    target_high = max(WATER_MIN_C, float(round(floor + wo)))
    if w_cold <= floor:                                       # mild house or climate: flat at the floor
        return Curve(float(math.floor(t_cold)), target_high, float(math.floor(t_cold)) + 1, target_high)
    lo, hi = t_cold, t_cold + 60.0                            # the needed flow falls as it gets warmer
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) > floor else (lo, mid)
    return Curve(float(math.floor(t_cold)), max(target_high, float(math.ceil(w_cold + wo - 1e-9))), float(round(hi)),
                 target_high)


def rules_points(heat_loss: float, gain: float, room: float, u: float, n: float, lpm: float,
                 heat_delta: float | None = None, water_offset: float = 0.0) -> list[tuple[float, float]] | None:
    """The curve for the fallback rules on HeishaMon: [(outdoor, water), ...] on the heat pump's raw scale, linear
    between the points, flat beyond. From COLD_FLOOR_C whatever the weather history holds (rules installed in autumn
    must do in a frost), with a point half way: the needed flow bends, one straight line is up to 2 K short."""
    c = compute(COLD_FLOOR_C, heat_loss, gain, room, u, n, lpm, heat_delta, water_offset)
    if c is None:
        return None
    if c.w_cold <= c.w_warm or c.t_warm - c.t_cold < 4:       # flat at the floor
        return [(c.t_cold, c.w_warm)]
    wo = float(water_offset or 0.0)
    f = lambda t: rnd(max(c.w_warm, needed_flow(t, heat_loss, gain, room, u, n, lpm) + wo), "temperature")
    mid = float(round((c.t_cold + c.t_warm) / 2))
    return [(c.t_cold, f(c.t_cold)), (mid, f(mid)), (c.t_warm, c.w_warm)]


def changes(new: Curve, cur: dict, direct: bool = False) -> dict:
    """The points to write (HeishaMon's names; as_dict): those that moved at least MIN_MOVE_K from the heat pump's
    values (unknown: written)."""
    out = {}
    for k, v in new.as_dict(direct).items():
        c = cur.get(k)
        if c is None or abs(float(c) - v) >= MIN_MOVE_K:
            out[k] = v
    return out


# the HeishaMon integration's entities (number.<prefix>z1_heat_curve_<key>_temp), one per HeishaMon value. Their
# names ("Target water temperature at highest outside temperature" for Target_High) pair them the wrong way round:
# Target_High is the water at Outside_Low (see the module docstring, #52)
ENTITY_SUFFIX = {k: f"z1_heat_curve_{k}_temp" for k in ("target_high", "target_low", "outside_high", "outside_low")}
