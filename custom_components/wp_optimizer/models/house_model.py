"""The House model and the Water loop model (fitted locally) and the heat pump as the plan sees it (its Fitted model).

Pure Python, so it can be tested outside Home Assistant.

House (air node + building-mass node, with wind and sun), per hour k:
    C·dT/dt = (H + Hw·wind)·(T_out − T) + Q + g·I + gs·I_slow + q0 + Hm·(T_m − T)
    T_m: the temperature of walls and floors, the room temperature smoothed with MASS_TAU_H (12 h)
C is the air and furnishings (the fast part); the structure exchanges heat with the room air through
Hm (Cm = Hm·τ). A long pre-heat warms the walls too, so it stores less in the room than a single node says.
I_slow is the irradiance smoothed with a 3 h time constant (SUN_TAU_H): sun warms the room
quickly, but part of that heat goes into the building mass and comes back later.
Heat pump: heat per Hz, the electricity (COP), the minimum and maximum output come from one source per install
(Params.unit: the Model from the fitted model, models/fitted_unit.py); without one there is no plan.
Emitters (radiators, underfloor, fancoils), exponent n set (not fitted), U fitted:
    Q = U · (T_flow − T_room)^n
Capacity: Q_max is the heat at the frequency limit for the reading, Q_min the heat at the minimum stable frequency
(the Model's frequency limits; models/unit_view.py).
Start-up: heat and electricity as a fraction of steady state per 5 min after a compressor
start, learned from the 5-minute statistics.
The fits themselves are in models/fit.py; this module holds the parameters and the model the plan uses.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import bisect
import math
import time
from datetime import datetime

from ..config import CFG
from .linalg import _ok

_HP, _D = CFG["heat_pump"], CFG["model_defaults"]


# ----------------------------------------------------------------- parameters
@dataclass
class Params:
    """Model parameters used by the optimiser (all editable in HA)."""
    # initial values: tuning.yaml, model_defaults
    heat_loss: float = _D["heat_loss"]            # H, kW/K
    heat_loss_wind: float = _D["heat_loss_wind"]  # Hw, kW/K per km/h
    thermal_mass: float = _D["thermal_mass"]      # C, kWh/K
    sun_heat_gain: float = _D["sun_heat_gain"]              # g, kW per W/m² (immediate)
    sun_heat_gain_slow: float = _D["sun_heat_gain_slow"]    # gs, kW per W/m² of the 3 h smoothed irradiance
    internal_heat_gain: float = _D["internal_heat_gain"]    # q0, kW
    mass_coupling: float = _D["mass_coupling"]    # Hm, kW/K between the room air and the building mass (0: one node)
    off_drop: float = _D["off_drop"]              # K the room reading drops extra within ~1 h after the heat stops
    water_mass: float = _D["water_mass"]          # kWh/K: the heating water (and radiator steel); 0: no water node
    # K per kW: the water above its store (a floor's screed) per kW of heat (water_rise)
    water_resistance: float = _D["water_resistance"]
    # not a setting: K the water is warmer while heating than the model says, lately (water_correction.py; 0 in the fits)
    water_shift: float = 0.0
    # kW: the internal heat gains' daily profile (internal_heat_gain_profile): 24 h cos ...
    internal_heat_gain_c1: float = _D["internal_heat_gain_c1"]
    internal_heat_gain_s1: float = _D["internal_heat_gain_s1"]                # ... 24 h sin
    emitter_u: float = _D["emitter_u"]            # kW per K^n
    emitter_n: float = _D["emitter_n"]            # radiators ≈ 1.3, underfloor ≈ 1.1, fancoils ≈ 1.0 (set, not fitted)
    # K: air at the outdoor unit − station (its own reading, alternative sensor off)
    air_offset: float = _D["air_offset"]
    air_sun: float = _D["air_sun"]                # K per 100 W/m² irradiance
    air_wind: float = _D["air_wind"]              # K per 10 km/h wind above WIND_REF
    # not a setting: the heat pump's ΔT (outlet − inlet, K) at heat q (kW) for the pump flow it runs at, as
    # [[q, ΔT], ...] rising in q (pumping.loop_dt_table). Set: the water node is the loop's mean temperature and the
    # outlet reads ΔT/2 above it while the heat pump heats (falls to about the loop's mean when it stops); None:
    # the outlet is the water node (before 0.28)
    loop_dt: list | None = None
    # not a setting: the heat pump's numbers (fitted_unit.FittedUnit); None: not supported or not
    # loaded yet (no plan). Heat per Hz, the electricity, the minimum and maximum output all come from it.
    unit: object | None = None

    def as_dict(self) -> dict:
        return asdict(self)


class NoUnit(LookupError):
    """No fitted model for this heat pump (Model not supported, or its model not loaded yet)."""


def unit_of(p: Params):
    """The heat pump's numbers in use: Params.unit (the fitted model); NoUnit without one."""
    if p.unit is None:
        raise NoUnit("no fitted model for this heat pump")
    return p.unit


def heat_at(p: Params, hz: float, t_out: float, flow: float | None = None, rh: float | None = None) -> float:
    """Heat output (kW) at a compressor frequency and outdoor temperature (and outlet: unit_view.REF_FLOW without one;
    outdoor humidity: unit_view.RH_DEFAULT without one)."""
    return unit_of(p).heat(hz, t_out, flow, rh)


def hz_at(p: Params, q: float, t_out: float, flow: float | None = None, rh: float | None = None) -> float:
    """Compressor frequency for q kW heat: the inverse of heat_at."""
    return unit_of(p).hz_for(q, t_out, flow, rh)


WIND_REF = _HP["air_wind_ref_kmh"]         # km/h: the wind at which the local-air wind shift is 0


def local_air(p: Params, irr: float | None, wind: float | None) -> float:
    """K to add to the station temperature for the air at the outdoor unit (what its own sensor reads, the air it
    draws in), learned from the heat pump's outdoor reading in hours with the alternative sensor off
    (fit.fit_local_air): measured here +0.3-0.5 K, +0.2-0.4 K per 100 W/m² sun, −0.5-0.8 K per 10 km/h wind.
    The reading with the alternative sensor on is the settings' offset + slope (capacity.alt_reading).
    Unknown: no sun, WIND_REF."""
    w = WIND_REF if wind is None else wind            # unknown: neutral
    return p.air_offset + p.air_sun * (irr or 0.0) / 100.0 + p.air_wind * (w - WIND_REF) / 10.0


def unit_air(st) -> float | None:
    """The air at the outdoor unit in a plan step (a plan_types.Step or a plan row): every fitted-model lookup for the step
    is read there (Step.t_air_unit: the forecast + local_air); the house's weather stays the forecast t_out. Without it
    (a step made before the readings were set, an older stored plan) t_out."""
    if isinstance(st, dict):
        v = st.get("t_air_unit")
        return st.get("t_out") if v is None else v
    return st.t_out if st.t_air_unit is None else st.t_air_unit


def outlet_rise(p: Params, q: float) -> float:
    """K the outlet reads above the heating water's mean while the heat pump gives q kW: half its ΔT at the pump
    flow (Params.loop_dt; 0 without it, or without heat). Measured 72 h to 5 Dec: the outlet fell 2.1 K in the
    minute after a stop (ΔT 3.2 K); after it the water followed the loop-mean model within 0.5 K at 0.16 kWh/K,
    the outlet model was 1.6-1.7 K warm for 5 minutes."""
    if q <= 0 or not p.loop_dt:
        return 0.0
    t = p.loop_dt
    if q <= t[0][0]:
        return 0.5 * t[0][1] * q / t[0][0] if t[0][0] > 0 else 0.5 * t[0][1]
    if q >= t[-1][0]:
        return 0.5 * t[-1][1] * q / t[-1][0]          # beyond the table: the last flow
    i = bisect.bisect_left(t, q, key=lambda r: r[0])   # t[i-1][0] < q <= t[i][0]
    (q0, d0), (q1, d1) = t[i - 1], t[i]
    return 0.5 * (d0 + (d1 - d0) * (q - q0) / (q1 - q0))


def into_store(p: Params, q: float) -> float:
    """K the water's mean is above the store that warms the room while q kW goes into it: what the heat needs
    (water_resistance) and the live correction (water_shift); 0 without heat."""
    return p.water_resistance * q + p.water_shift if q > 0 else 0.0


def water_rise(p: Params, q: float) -> float:
    """K the outlet reads above the store that warms the room while q kW goes into the water: half the heat pump's ΔT
    (outlet_rise) and what the heat needs to get from the water into the store (into_store): about 0 with
    radiators, where the water is the store, about 1 K per kW for a screed."""
    return outlet_rise(p, q) + into_store(p, q)


def water_reading(p: Params, outlet: float, inlet: float | None, q: float | None = None) -> float:
    """The temperature of the store that warms the room (the water node) from the readings: with Params.loop_dt the mean
    of outlet and inlet (the outlet less half the ΔT at heat q without an inlet reading), else the outlet; less what
    heat q needs from the water into the store (into_store)."""
    into = into_store(p, q or 0.0)
    if not p.loop_dt:
        return outlet - into
    if inlet is not None and math.isfinite(inlet):
        return 0.5 * (outlet + inlet) - into
    return outlet - outlet_rise(p, q or 0.0) - into


def flow_for(p: Params, q: float, t_room: float) -> float:
    """Flow (outlet) temperature needed to deliver q kW into the house: the water's mean the radiators need for
    q, plus what the outlet is above it (water_rise)."""
    if q <= 0:
        return t_room
    return t_room + (q / max(1e-6, p.emitter_u)) ** (1.0 / max(0.5, p.emitter_n)) + water_rise(p, q)


QMIN_FLOOR_KW = _HP["qmin_floor_kw"]       # the minimum heat output is never taken below this


def qmin_at(p: Params, t_out: float, flow: float | None = None, rh: float | None = None,
            reading: float | None = None) -> float:
    """The minimum heat output: the heat at the Model's minimum stable frequency (unit_view) for the heat pump's own
    outdoor reading (None: t_out), the heat looked up at the air t_out."""
    return max(QMIN_FLOOR_KW, unit_of(p).qmin(t_out, flow, reading, rh))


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
    return p.sun_heat_gain * irr + p.sun_heat_gain_slow * (irr if irr_slow is None else irr_slow)


MASS_TAU_H = CFG["house"]["mass_tau_h"]    # h: time constant of the building mass (Cm / Hm)


WATER_TRACK_H = CFG["house"]["water_track_h"]


def water_track(p: Params, x: float | None, measured: float, q_in: float | None, dt_h: float) -> float:
    """The live water excess (K) the plan starts from: carried on with the heat delivered (water_step) and moved to the
    measured excess with the time constant WATER_TRACK_H. The node is the water and what it heats (a floor's screed):
    after a start the water at the unit is hot long before that is, and after a stop cold before it, so the reading
    alone is not the heat stored (#101). In steady heating both agree. A store slower than WATER_TRACK_H moves at its
    own pace (water_delay_h): its reading is less certain. No earlier value or unknown heat: the reading."""
    if x is None or q_in is None:
        return measured
    carried = water_step(p, x, max(0.0, q_in), dt_h)[0] if dt_h > 0 else x
    return carried + (measured - carried) * (1.0 - math.exp(-max(0.0, dt_h) / max(WATER_TRACK_H, water_delay_h(p))))


def mass_step(t_mass: float | None, t: float, dt_h: float, tau_h: float = MASS_TAU_H) -> float:
    """The building-mass temperature after dt_h with the room at t (None: start at t)."""
    if t_mass is None:
        return t
    return t_mass + (1.0 - math.exp(-max(0.0, dt_h) / tau_h)) * (t - t_mass)


def mass_rows(rows: list[dict]) -> list[float | None]:
    """The building-mass temperature per row (rows sorted by ts): the measured room temperature smoothed
    with MASS_TAU_H; a missing reading holds it, a gap decays toward the next reading."""
    out, f, ts = [], None, None
    for r in rows:
        if _ok(r.get("room")):
            f = mass_step(f, r["room"], (r["ts"] - ts) / 3600 if ts is not None else 1.0)
            ts = r["ts"]
        out.append(f)
    return out


_zone = None                                     # Home Assistant's time zone; None: the system's


def set_zone(zone) -> None:
    """The time zone of local_hour: the system's can be UTC (Docker without TZ)."""
    global _zone
    _zone = zone


def zone():
    return _zone


def local_hour(ts: float) -> float:
    """Hour of the day (local time, with fraction) of a timestamp."""
    if _zone is not None:
        t = datetime.fromtimestamp(ts, _zone)
        return t.hour + t.minute / 60.0 + t.second / 3600.0
    lt = time.localtime(ts)
    return lt.tm_hour + lt.tm_min / 60.0 + lt.tm_sec / 3600.0


def internal_heat_gain_profile(p: Params, hour: float | None) -> float:
    """kW the internal heat gains differ from their mean at this local hour: people, cooking, appliances, the night. Two
    harmonics (24 and 12 h), fitted with the house. Walk-forward on five periods (with the heat via the radiators):
    the room error 3/6 h ahead 0.114/0.136 → 0.112/0.130 K. None: no profile."""
    if hour is None:
        return 0.0
    a = 2.0 * math.pi * hour / 24.0
    return (p.internal_heat_gain_c1 * math.cos(a) + p.internal_heat_gain_s1 * math.sin(a))


def room_step(p: Params, t: float, q: float, t_out: float, wind: float, irr: float, dt_h: float,
              irr_slow: float | None = None, t_mass: float | None = None, hour: float | None = None) -> float:
    """irr_slow: smoothed irradiance (smooth_irr); None means steady state (= irr). t_mass: the building-mass
    temperature (mass_step); None means steady state (= t, no exchange). hour: the local hour in the middle of the
    step, for the internal heat gains' daily profile (None: none). q: the heat into the room (with the water node the
    radiators' output, model.water_step)."""
    h = p.heat_loss + p.heat_loss_wind * wind
    m = 0.0 if t_mass is None else p.mass_coupling * (t_mass - t)
    return t + dt_h * (h * (t_out - t) + q + sun_kw(p, irr, irr_slow) + p.internal_heat_gain
                       + internal_heat_gain_profile(p, hour) + m) / p.thermal_mass


OFF_DROP_TAU_H = CFG["house"]["off_drop_tau_h"]
OFF_DROP_RECOVER_H = CFG["house"]["off_drop_recover_h"]


def drop_step(delta: float, off: bool, p: Params, dt_h: float) -> float:
    """The extra drop of the room reading after the heat stops (≤ 0): towards −off_drop while off (time constant
    OFF_DROP_TAU_H), back towards 0 while heating (OFF_DROP_RECOVER_H). The warm air and the fancoil's air flow
    fall away first when the heat stops: on 28 Nov-3 Dec the room fell ~0.25 K faster in the first hour than the
    house model, and came back over hours, not at once. The model's room (physics) is the reading minus delta."""
    if p.off_drop <= 0:
        return 0.0
    tgt, tau = (-p.off_drop, OFF_DROP_TAU_H) if off else (0.0, OFF_DROP_RECOVER_H)
    return delta + (tgt - delta) * (1.0 - math.exp(-max(0.0, dt_h) / tau))


WATER_SUBSTEPS = CFG["house"]["water_substeps"]


def emit(p: Params, x: float) -> float:
    """Heat the radiators give the room (kW) at water excess x = water − room (K; the water's mean temperature,
    water_reading): the emitter law."""
    return p.emitter_u * x ** p.emitter_n if x > 0 else 0.0


def water_steady(p: Params, q: float) -> float:
    """The water excess (water − room) at which the radiators give q: the steady state of water_step."""
    return (max(0.0, q) / max(1e-6, p.emitter_u)) ** (1.0 / max(0.5, p.emitter_n)) if q > 0 else 0.0


WATER_MASS_DEFAULT = _D["water_mass"]   # kWh/K: the water node's capacity before a fit finds it


def water_mass(p: Params) -> float:
    """The water node's heat capacity in use (kWh/K): the fitted one, else the default (never 'the water follows at
    once': the house fit, the plan and the live node all carry the water the same way)."""
    return p.water_mass if p.water_mass > 0 else WATER_MASS_DEFAULT


# kW: the heat at which water_delay_h is given (mild winter weather)
DELAY_AT_KW = CFG["house"]["delay_at_kw"]
# K: the emitter law is linearised at no less water above the room than this
WATER_EXCESS_MIN_K = CFG["house"]["water_excess_min_k"]


def water_delay_h(p: Params) -> float:
    """h: how fast the store gives its heat to the room (its time constant at DELAY_AT_KW): about 0.5 with radiators,
    several hours with a heavy floor."""
    if p.emitter_u <= 0:
        return 0.0
    x = max(WATER_EXCESS_MIN_K, water_steady(p, DELAY_AT_KW))
    return water_mass(p) / (p.emitter_n * p.emitter_u * x ** (p.emitter_n - 1.0))


def water_step(p: Params, x: float, q_in: float, dt_h: float) -> tuple[float, float]:
    """The heating water as a node: heat q_in (heat pump + boiler) goes into the water (water_mass, kWh/K), the
    radiators give emit(x) to the room. x: water excess over the room (water − room, K; water_reading) at the start.
    Returns (x at the end, the radiators' mean heat to the room over the step, kW). Integrated in WATER_SUBSTEPS pieces,
    each exact for the emitter law linearised at its start: the energy balance holds exactly. The capacity:
    water_mass(p) (the default before a fit finds it; before 0.28 a missing one let the water follow at once). Measured
    here: about 0.16 kWh/K, flow time constant ~25 min at minimum load (starts after an off block, the return
    temperature after a stop); after a stop the water gives most of its heat to the rooms within ~40 min."""
    C = water_mass(p)
    n = max(1, WATER_SUBSTEPS)
    h = dt_h / n
    e_sum = 0.0
    for _ in range(n):
        xe = max(x, WATER_EXCESS_MIN_K)
        e0 = emit(p, x)
        g = p.emitter_n * p.emitter_u * xe ** (p.emitter_n - 1.0)      # d emit / d x
        xs = x + (q_in - e0) / g
        x2 = xs + (x - xs) * math.exp(-g * h / C)
        if x2 < 0:
            x2 = 0.0
        e_sum += q_in * h - C * (x2 - x)
        x = x2
    return x, e_sum / dt_h
