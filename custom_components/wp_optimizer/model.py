"""Thermal models of the house and the heat pump, fitted on hourly statistics.

Pure Python (no numpy) so it runs anywhere and can be tested outside Home Assistant.

House (1R1C with wind and sun), per hour k:
    C·dT/dt = (H + Hw·wind)·(T_out − T) + Q + g·I + gs·I_slow + q0
I_slow is the irradiance smoothed with a 3 h time constant (SUN_TAU_H): sun warms the room
quickly, but part of that heat goes into the building mass and comes back later.
Heat pump COP:
    COP = k·COP_carnot(T_flow, T_out) + d·defrost_zone(T_out) + m   (fallback without a service-manual table)
    with a table: COP = table(t_eff, T_flow) · (1 + a·max(0, (45 − Hz)/45)), t_eff the wet-bulb effective temperature
Emitters (radiators, underfloor, fancoils), exponent n set (not fitted), U fitted:
    Q = U · (T_flow − T_room)^n
Capacity: Q_max from the service-manual table (or settings). Q_min, the heat output at the
lowest compressor frequency, is learned from hours that ran steadily at that frequency:
    Q_min(T_out) = qmin + qmin_out·T_out
Start-up: heat and electricity as a fraction of steady state per 5 min after a compressor
start, learned from the 5-minute statistics.
The fits themselves are in fit.py; this module holds the parameters and the model the plan uses.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import functools
import math

from . import hp_tables
from .config import CFG
from .linalg import _ok

_HP, _D = CFG["heat_pump"], CFG["model_defaults"]


# ----------------------------------------------------------------- parameters
@dataclass
class Params:
    """Model parameters used by the optimiser (all editable in HA)."""
    # initial values: settings.yaml, model_defaults
    heat_loss: float = _D["heat_loss"]            # H, kW/K
    heat_loss_wind: float = _D["heat_loss_wind"]  # Hw, kW/K per km/h
    thermal_mass: float = _D["thermal_mass"]      # C, kWh/K
    sun_gain: float = _D["sun_gain"]              # g, kW per W/m² (immediate)
    sun_gain_slow: float = _D["sun_gain_slow"]    # gs, kW per W/m² of the 3 h smoothed irradiance
    internal_gain: float = _D["internal_gain"]    # q0, kW
    cop_k: float = _D["cop_k"]                    # fraction of Carnot
    cop_defrost: float = _D["cop_defrost"]        # COP change in the defrost zone
    cop_m: float = _D["cop_m"]
    emitter_u: float = _D["emitter_u"]            # kW per K^n
    emitter_n: float = _D["emitter_n"]            # radiators ≈ 1.3, underfloor ≈ 1.1, fancoils ≈ 1.0 (set, not fitted)
    qmin: float = _D["qmin"]                      # kW heat at lowest frequency, 0 °C outdoor
    qmin_out: float = _D["qmin_out"]              # kW per K outdoor
    qmax0: float = _D["qmax0"]                    # kW heat at 0 °C outdoor
    qmax1: float = _D["qmax1"]                    # kW per K outdoor
    cop_part: float = _D["cop_part"]              # table COP bonus at low compressor speed (cop_source "table")
    hz_kw0: float = _D["hz_kw0"]                  # kW heat per Hz at 0 °C outdoor (heat = hz_c + Hz·(hz_kw0 + hz_kw1·T_out))
    hz_kw1: float = _D["hz_kw1"]                  # change of kW per Hz per K outdoor
    hz_c: float = _D["hz_c"]                      # kW heat offset of that line (heat per Hz falls as the speed rises)

    def as_dict(self) -> dict:
        return asdict(self)


def cop_carnot(t_flow: float, t_out: float) -> float:
    tc = t_flow + 273.15 + 3.0       # condensing a few K above flow
    te = t_out + 273.15 - 5.0        # evaporating a few K below ambient
    return tc / max(3.0, tc - te)


FROST_ZONE = tuple(_HP["frost_zone"])      # °C: full frost penalty at and below the first, none from the second
COP_RANGE = tuple(_HP["model_cop_range"])  # the fitted COP model is clamped to this


def defrost_zone(t_out: float) -> float:
    """Frost penalty weight: 1 at and below +1 °C, fading to 0 at +7 °C (FROST_ZONE). It stays 1 in hard frost:
    measured COP keeps falling below 0 °C, also outside defrost hours (frost on the coil, higher
    compressor speed)."""
    return max(0.0, min(1.0, 1.0 - (t_out - FROST_ZONE[0]) / (FROST_ZONE[1] - FROST_ZONE[0])))


def cop(p: Params, t_flow: float, t_out: float) -> float:
    v = p.cop_k * cop_carnot(t_flow, t_out) + p.cop_defrost * defrost_zone(t_out) + p.cop_m
    return min(COP_RANGE[1], max(COP_RANGE[0], v))


def heat_at(p: Params, hz: float, t_out: float, corr: float = 1.0) -> float:
    """Heat output (kW) at a compressor frequency: hz_c + Hz·(hz_kw0 + hz_kw1·T_out), times a
    measured correction. The offset makes the heat per Hz fall as the speed rises (measured this
    season: about 4 % more than a line through zero at 19-22 Hz, 10 % less above 40 Hz)."""
    return (p.hz_c + hz * max(0.03, p.hz_kw0 + p.hz_kw1 * t_out)) * max(0.5, corr)


def hz_at(p: Params, q: float, t_out: float, corr: float = 1.0) -> float:
    """Compressor frequency for q kW heat: the inverse of heat_at."""
    return max(0.0, (q / max(0.5, corr) - p.hz_c) / max(0.03, p.hz_kw0 + p.hz_kw1 * t_out))


RH_RATED = _HP["rh_rated"]                 # % RH of the table's rating points: A7(6) and A2(1) °C dry (wet-bulb)
FROST_LINE = tuple(_HP["frost_line"])      # °C: no humidity effect at and below the first, full from the second


def _e_sat(t: float) -> float:
    """Saturation vapour pressure over water, hPa (Magnus)."""
    return 6.112 * math.exp(17.62 * t / (243.12 + t))


def wet_bulb(t: float, rh: float, p_hpa: float = 1013.25) -> float:
    """Wet-bulb temperature (°C) from dry-bulb and relative humidity: the psychrometric equation
    e = e_sat(Tw) − γ·p·(T − Tw), solved by bisection (Stull's closed form is 0.5 K off near 0 °C)."""
    e = min(100.0, max(1.0, rh)) / 100.0 * _e_sat(t)
    lo, hi = t - 40.0, t
    for _ in range(40):
        tw = (lo + hi) / 2
        if _e_sat(tw) - 0.00066 * (1 + 0.00115 * tw) * p_hpa * (t - tw) > e:
            hi = tw
        else:
            lo = tw
    return (lo + hi) / 2


@functools.lru_cache(maxsize=4096)
def t_eff(t_out: float, rh: float | None) -> float:
    """Outdoor temperature the COP table is read at. A wet evaporator works on the air's enthalpy
    (wet-bulb), so air more humid than the table's rating behaves as warmer air: the shift is the
    wet-bulb difference against the rating humidity. Below the frost line the moisture freezes and
    the defrosts give the gain back (measured), so the shift fades out between 3 and 1 °C."""
    if rh is None or t_out is None:
        return t_out
    w = min(1.0, max(0.0, (t_out - FROST_LINE[0]) / (FROST_LINE[1] - FROST_LINE[0])))
    if w <= 0.0:
        return t_out
    return t_out + w * (wet_bulb(t_out, rh) - wet_bulb(t_out, RH_RATED))


def part_load(p: Params, q: float, q_ref: float) -> float:
    """Low-output gain on the table COP: 1 + cop_part · max(0, 1 − q / q_ref), q_ref the output of the series'
    smallest table point at that condition (about 5 kW for the J monobloc). The tables have no points below
    it; at lower output the heat pump does better (smaller temperature differences in both heat exchangers).
    The gain did not depend on the outdoor temperature (tested), so it is one number."""
    return 1.0 + p.cop_part * max(0.0, 1.0 - q / max(0.1, q_ref))


def table_cop(p: Params, table: dict, t_out: float, rh: float | None, flow: float, q: float) -> float | None:
    """COP from the service-manual tables for heat q: the series COP (hp_tables.series_cop; above the smallest
    model's point the larger models' points of the same machine) at the wet-bulb effective outdoor
    temperature, times the fitted low-output gain. None outside the tables."""
    sc = hp_tables.series_cop(table, t_eff(t_out, rh), flow, q)
    if sc is None:
        return None
    c, q_ref = sc
    return c * part_load(p, q, q_ref)


def flow_for(p: Params, q: float, t_room: float) -> float:
    """Flow temperature needed to deliver q kW into the house."""
    if q <= 0:
        return t_room
    return t_room + (q / max(1e-6, p.emitter_u)) ** (1.0 / max(0.5, p.emitter_n))


QMIN_FLOOR_KW = _HP["qmin_floor_kw"]       # the minimum heat output is never taken below this


def qmin_at(p: Params, t_out: float) -> float:
    return max(QMIN_FLOOR_KW, p.qmin + p.qmin_out * t_out)


def qmax(p: Params, t_out: float) -> float:
    return max(p.qmin, p.qmax0 + p.qmax1 * t_out)


SUN_TAU_H = CFG["house"]["sun_tau_h"]      # time constant of the smoothed irradiance, h


def smooth_irr(prev: float | None, irr: float, dt_h: float, tau_h: float = SUN_TAU_H) -> float:
    """One step of the exponential smoothing of irradiance (None: start at the current value)."""
    if prev is None:
        return irr
    return prev + (1.0 - math.exp(-max(0.0, dt_h) / tau_h)) * (irr - prev)


def smooth_irr_rows(rows: list[dict]) -> list[float]:
    """Smoothed irradiance per row (rows sorted by ts); missing values count as 0, gaps decay."""
    out, f, ts = [], None, None
    for r in rows:
        irr = r.get("irr") if _ok(r.get("irr")) else 0.0
        f = smooth_irr(f, irr, (r["ts"] - ts) / 3600 if ts is not None else 1.0)
        ts = r["ts"]
        out.append(f)
    return out


def sun_kw(p: Params, irr: float, irr_slow: float | None = None) -> float:
    return p.sun_gain * irr + p.sun_gain_slow * (irr if irr_slow is None else irr_slow)


def room_step(p: Params, t: float, q: float, t_out: float, wind: float, irr: float, dt_h: float,
              irr_slow: float | None = None) -> float:
    """irr_slow: smoothed irradiance (smooth_irr); None means steady state (= irr)."""
    h = p.heat_loss + p.heat_loss_wind * wind
    return t + dt_h * (h * (t_out - t) + q + sun_kw(p, irr, irr_slow) + p.internal_gain) / p.thermal_mass
