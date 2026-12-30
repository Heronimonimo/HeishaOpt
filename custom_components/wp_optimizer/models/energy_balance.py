"""The house's energy balance per period from the fitted House model (the panel's energy-flow schematic). Pure Python.

The House model (models/house_model.py: room_step) says, per hour, with T the room and T_out the outdoor temperature:
    heat in   = emitters (the heating water's heat into the house) + second heat source + sun (g·I + gs·I_slow)
                + internal heat gains (q0 + its daily profile) + Other heat sources
    heat out  = transmission H·(T − T_out) + wind Hw·wind·(T − T_out)
    stored    = heat in − heat out
The stored heat goes into the room air and furnishings (C·dT/dt) and into the walls and floors (the building-mass node,
Cm = Hm·MASS_TAU_H): `stored_air` is C × the room's change over the period, `stored_mass` the rest (for measured hours
it also holds what the model does not explain). `stored_kwh` is the heat in the house relative to the comfort target:
C·(T − target) + Cm·(T_mass − target). Every term is rounded first and `stored` is the sum of the rounded terms, so the
balance closes exactly as shown: in = out + stored.

The house as a heat store (`store_levels`): empty at the lower hard limit, full at the upper one, with the free band
in between, all in kWh of the whole house (C + Cm) at one temperature; the content is `stored_kwh` on that scale.

The heat pump side of a period (`hardware`): air = heat − electricity (the energy taken from the outdoor air), COP =
heat ÷ electricity; from measured (corrected) or planned heat and electricity, never a model of its own."""
from __future__ import annotations

from .house_model import MASS_TAU_H, Params, internal_heat_gain_profile, sun_kw
from .rounding import rnd

IN_KEYS = ("emit_kw", "boiler_kw", "sun_kw", "internal_kw", "other_kw")   # heat into the house (internal may be < 0)
OUT_KEYS = ("trans_kw", "wind_kw")                                       # heat out of the house


def mass_capacity(p: Params) -> float:
    """kWh/K of the walls and floors (the building-mass node): Hm × its time constant; 0 for a one-node house."""
    return max(0.0, p.mass_coupling) * MASS_TAU_H


def house_heat(p: Params, room: float, mass: float | None) -> float:
    """kWh in the house above 0 °C, walls and floors (at mass; None: a one-node house) included: only differences mean
    something."""
    return p.thermal_mass * room + (0.0 if mass is None else mass_capacity(p) * mass)


def store_levels(p: Params, stored_kwh: float | None, target: float | None, tmin: float | None,
                 tmax: float | None) -> dict | None:
    """The house as a heat store, kWh from the lowest room temperature: {kwh (content), cap (at the highest), at (at the
    target)}. stored_kwh is relative to `target` (house_balance). None without the limits."""
    if stored_kwh is None or target is None or tmin is None or tmax is None or tmax <= tmin:
        return None
    c = p.thermal_mass + mass_capacity(p)
    if c <= 0:
        return None
    at = lambda t: rnd(c * (t - tmin), "energy_kwh")
    return {"kwh": rnd(stored_kwh + c * (target - tmin), "energy_kwh"), "cap": at(tmax), "at": at(target)}


def house_balance(p: Params, *, room: float, t_out: float, wind: float | None, irr: float | None,
                  irr_slow: float | None = None, hour: float | None = None, q_emit: float = 0.0,
                  q_boiler: float = 0.0, q_other: float = 0.0, room_change_kh: float | None = None,
                  t_mass: float | None = None, target: float | None = None) -> dict:
    """The house's energy flows (kW) over one period at mean room temperature `room` (°C). q_emit: the heat into the
    house from the heat pump's water (measured or planned), q_boiler: the second heat source's, q_other: the Other heat
    sources'. room_change_kh: the room's change per hour (K/h) for the split of the stored heat (None: no split).
    t_mass, target: for the heat in the house relative to the target (stored_kwh; None: not given)."""
    w = 0.0 if wind is None else max(0.0, wind)
    dt = room - t_out
    r = {
        "emit_kw": rnd(max(0.0, q_emit), "power_kw"),
        "boiler_kw": rnd(max(0.0, q_boiler), "power_kw"),
        "sun_kw": rnd(max(0.0, sun_kw(p, irr or 0.0, irr_slow)), "power_kw"),
        "internal_kw": rnd(p.internal_heat_gain + internal_heat_gain_profile(p, hour), "power_kw"),
        "other_kw": rnd(max(0.0, q_other), "power_kw"),
        "trans_kw": rnd(p.heat_loss * dt, "power_kw"),
        "wind_kw": rnd(p.heat_loss_wind * w * dt, "power_kw"),
    }
    r["stored_kw"] = rnd(sum(r[k] for k in IN_KEYS) - sum(r[k] for k in OUT_KEYS), "power_kw")
    if room_change_kh is not None:
        r["stored_air_kw"] = rnd(p.thermal_mass * room_change_kh, "power_kw")
        r["stored_mass_kw"] = rnd(r["stored_kw"] - r["stored_air_kw"], "power_kw")
    if target is not None:
        tm = room if t_mass is None else t_mass
        r["stored_kwh"] = rnd(p.thermal_mass * (room - target) + mass_capacity(p) * (tm - target), "energy_kwh")
    return r


def hardware(heat: float | None, elec: float | None) -> dict:
    """The heat pump's split: heat (kW into the water) = electricity + air (from the outdoor air); COP. Air and COP
    only while it heats (heat > 0 and electricity > 0); air below 0 (a COP under 1, e.g. an hour with a defrost) is
    shown as it is."""
    on = heat is not None and elec is not None and heat > 0 and elec > 0
    return {"heat_kw": rnd(heat, "power_kw"), "elec_kw": rnd(elec, "power_kw"),
            "air_kw": rnd(heat - elec, "power_kw") if on else None,
            "cop": rnd(heat / elec, "cop") if on else None}


def mean_rows(rows: list[dict], keys: tuple) -> dict:
    """The mean of each key over the rows (None where no row has it)."""
    out = {}
    for k in keys:
        v = [r[k] for r in rows if r.get(k) is not None]
        out[k] = sum(v) / len(v) if v else None
    return out
