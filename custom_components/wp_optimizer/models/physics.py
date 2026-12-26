"""Physical constants (physics.yaml, next to this file) and the moist-air formulas built on them: the one definition
for the integration and the model build (tools load it with core.load_module('models.physics')). Pure Python."""
from __future__ import annotations

import math
import os

from ..config import load as _load

PHYS: dict = _load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "physics.yaml"))

CP_WATER = float(PHYS["water"]["cp_kj_per_kg_k"])                 # kJ/(kg·K)
CW = CP_WATER * float(PHYS["water"]["density_kg_per_l"]) / 60.0    # kW per (l/min · K): heat = CW · flow · ΔT
_GLYCOL = [(float(p), float(r)) for p, r in PHYS["glycol"]["propylene_pct_ratio"]]
_LIQUID = {"k": 1.0}                                               # the heating liquid now (set_liquid): 1 for water


def glycol_ratio(pct: float) -> float:
    """Heat per litre per K of propylene glycol at pct % by volume, relative to water (physics.yaml glycol)."""
    p = min(max(float(pct), _GLYCOL[0][0]), _GLYCOL[-1][0])
    for (p0, r0), (p1, r1) in zip(_GLYCOL, _GLYCOL[1:]):
        if p <= p1:
            return r0 + (r1 - r0) * (p - p0) / (p1 - p0)
    return _GLYCOL[-1][1]


def set_liquid(k: float) -> None:
    """The heating liquid's factor on CW (1: water; glycol_ratio for glycol): set by the coordinator (one heat pump per
    Home Assistant: single_config_entry), read by every flow × ΔT through cw()."""
    _LIQUID["k"] = float(k) if k and k > 0 else 1.0


def liquid_k() -> float:
    return _LIQUID["k"]


def cw() -> float:
    """kW per (l/min · K) of the heating liquid now: heat = cw() · flow · ΔT (CW for water)."""
    return CW * _LIQUID["k"]
P_ATM = float(PHYS["air"]["pressure_pa"])                          # Pa
P_ATM_MPA = P_ATM / 1e6
CP_AIR = float(PHYS["air"]["cp_dry_j_per_kg_k"])                   # J/(kg·K)
CP_VAP = float(PHYS["air"]["cp_vapour_j_per_kg_k"])                # J/(kg·K)
EPS = float(PHYS["air"]["molar_mass_ratio"])
PSYCHRO_A = float(PHYS["air"]["psychrometer_coefficient_per_k"])   # 1/K
H_VAP = float(PHYS["water_phase"]["latent_vaporisation_j_per_kg"])  # J/kg
H_FUS = float(PHYS["water_phase"]["latent_fusion_j_per_kg"])        # J/kg
_MW = tuple(float(x) for x in PHYS["water_phase"]["magnus_over_water"])
_MI = tuple(float(x) for x in PHYS["water_phase"]["magnus_over_ice"])
T0_K = float(PHYS["temperature"]["zero_celsius_k"])


def psat(t: float) -> float:
    """Saturation vapour pressure (Pa) over water (t ≥ 0 °C) or ice (t < 0 °C)."""
    a, b, c = _MW if t >= 0 else _MI
    return a * math.exp(b * t / (c + t))


def dpsat(t: float, p: float | None = None) -> float:
    """d psat / dt (Pa/K) at t; p: psat(t) when already known."""
    a, b, c = _MW if t >= 0 else _MI
    return (psat(t) if p is None else p) * b * c / (c + t) ** 2


def humidity_ratio(pv: float, p: float = P_ATM) -> float:
    """kg water per kg dry air at vapour pressure pv (Pa)."""
    return EPS * pv / (p - pv)


def h_air(t: float, w: float) -> float:
    """Moist-air enthalpy, J per kg dry air, at t °C and humidity ratio w."""
    return CP_AIR * t + w * (H_VAP + CP_VAP * t)


def cop_line(t_out: float, cop_7: float, cop_m7: float) -> float:
    """An airco's or electric heater's COP at this outdoor temperature: linear through −7 and +7 °C, at least 1."""
    return max(1.0, cop_m7 + (cop_7 - cop_m7) * (t_out + 7.0) / 14.0)
