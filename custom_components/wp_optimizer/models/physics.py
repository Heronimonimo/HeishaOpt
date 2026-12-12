"""Physical constants (physics.yaml, next to this file) and the moist-air formulas built on them: the one definition
for the integration and the model build (tools load it with core.load_module('models.physics')). Pure Python."""
from __future__ import annotations

import math
import os

from ..config import load as _load

PHYS: dict = _load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "physics.yaml"))

CP_WATER = float(PHYS["water"]["cp_kj_per_kg_k"])                 # kJ/(kg·K)
CW = CP_WATER * float(PHYS["water"]["density_kg_per_l"]) / 60.0    # kW per (l/min · K): heat = CW · flow · ΔT
P_ATM = float(PHYS["air"]["pressure_pa"])                          # Pa
P_ATM_MPA = P_ATM / 1e6
CP_AIR = float(PHYS["air"]["cp_dry_j_per_kg_k"])                   # J/(kg·K)
CP_VAP = float(PHYS["air"]["cp_vapour_j_per_kg_k"])                # J/(kg·K)
RHO_AIR_0C = float(PHYS["air"]["density_0c_kg_per_m3"])            # kg/m³
EPS = float(PHYS["air"]["molar_mass_ratio"])
PSYCHRO_A = float(PHYS["air"]["psychrometer_coefficient_per_k"])   # 1/K
H_VAP = float(PHYS["water_phase"]["latent_vaporisation_j_per_kg"])  # J/kg
H_FUS = float(PHYS["water_phase"]["latent_fusion_j_per_kg"])        # J/kg
_MW = tuple(float(x) for x in PHYS["water_phase"]["magnus_over_water"])
_MI = tuple(float(x) for x in PHYS["water_phase"]["magnus_over_ice"])
T0_K = float(PHYS["temperature"]["zero_celsius_k"])


def kelvin(t_c: float) -> float:
    return t_c + T0_K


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
