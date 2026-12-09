"""Thermal models of the house and the heat pump, fitted on hourly statistics.

Pure Python (no numpy) so it runs anywhere and can be tested outside Home Assistant.

House (air node + building-mass node, with wind and sun), per hour k:
    C·dT/dt = (H + Hw·wind)·(T_out − T) + Q + g·I + gs·I_slow + q0 + Hm·(T_m − T)
    T_m: the temperature of walls and floors, the room temperature smoothed with MASS_TAU_H (12 h)
C is the air and furnishings (the fast part); the structure exchanges heat with the room air through
Hm (Cm = Hm·τ). A long pre-heat warms the walls too, so it stores less in the room than a single node says.
I_slow is the irradiance smoothed with a 3 h time constant (SUN_TAU_H): sun warms the room
quickly, but part of that heat goes into the building mass and comes back later.
Heat pump COP:
    COP = k·COP_carnot(T_flow, T_out) + d·defrost_zone(T_out) + m   (fallback without a service-manual table)
    with a table: COP = series table(min(t_eff, A), T_flow, q) · exp(s·(t_eff − A))⁺ · env(sun, wind) · (1 + a·max(0, 1 − q/q_ref)),
    t_eff the wet-bulb effective temperature (base_cop, local_air, part_load)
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
import bisect
import functools
import math
import time

from . import reference_tables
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
    mass_coupling: float = _D["mass_coupling"]    # Hm, kW/K between the room air and the building mass (0: one node)
    off_drop: float = _D["off_drop"]              # K the room reading drops extra within ~1 h after the heat stops
    water_mass: float = _D["water_mass"]          # kWh/K: the heating water (and radiator steel); 0: no water node
    gain_c1: float = _D["gain_c1"]                # kW: the internal gains' daily profile (gain_profile): 24 h cos ...
    gain_s1: float = _D["gain_s1"]                # ... 24 h sin
    gain_c2: float = _D["gain_c2"]                # ... 12 h cos
    gain_s2: float = _D["gain_s2"]                # ... 12 h sin
    cop_k: float = _D["cop_k"]                    # fraction of Carnot
    cop_defrost: float = _D["cop_defrost"]        # COP change in the defrost zone
    cop_m: float = _D["cop_m"]
    emitter_u: float = _D["emitter_u"]            # kW per K^n
    emitter_n: float = _D["emitter_n"]            # radiators ≈ 1.3, underfloor ≈ 1.1, fancoils ≈ 1.0 (set, not fitted)
    qmin: float = _D["qmin"]                      # kW heat at lowest frequency, 0 °C outdoor
    qmin_out: float = _D["qmin_out"]              # kW per K outdoor
    qmax0: float = _D["qmax0"]                    # kW heat at 0 °C outdoor
    qmax1: float = _D["qmax1"]                    # kW per K outdoor
    cop_part: float = _D["cop_part"]              # table COP bonus at low compressor speed
    hz_kw0: float = _D["hz_kw0"]                  # kW heat per Hz at 0 °C outdoor (heat = hz_c + Hz·(hz_kw0 + hz_kw1·T_out))
    hz_kw1: float = _D["hz_kw1"]                  # change of kW per Hz per K outdoor
    hz_c: float = _D["hz_c"]                      # kW heat offset of that line (heat per Hz falls as the speed rises)
    air_offset: float = _D["air_offset"]          # K: air at the outdoor unit − station (its own reading, alternative sensor off)
    air_sun: float = _D["air_sun"]                # K per 100 W/m² irradiance
    air_wind: float = _D["air_wind"]              # K per 10 km/h wind above WIND_REF
    alt_offset: float = _D["alt_offset"]          # K: the reading with the alternative sensor on − station
    alt_sun: float = _D["alt_sun"]
    alt_wind: float = _D["alt_wind"]
    # not a setting: the heat pump's ΔT (outlet − inlet, K) at heat q (kW) for the pump flow it runs at, as
    # [[q, ΔT], ...] rising in q (pumping.loop_dt_table). Set: the water node is the loop's mean temperature and the
    # outlet reads ΔT/2 above it while the heat pump heats (falls to about the loop's mean when it stops); None:
    # the outlet is the water node (before 0.28)
    loop_dt: list | None = None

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
    wet-bulb difference against the rating humidity. It holds at every temperature: the evaporator gets
    the latent heat whether the moisture condenses or freezes on the coil (freezing releases even more);
    the defrosts that ice needs later are a separate, small cost (not priced, see defrost.py). A fade-out
    below a frost line (on the outdoor or the estimated coil temperature) predicted worse in every test."""
    if rh is None or t_out is None:
        return t_out
    return t_out + wet_bulb(t_out, rh) - wet_bulb(t_out, RH_RATED)


def part_load(p: Params, q: float, q_ref: float) -> float:
    """Low-output gain on the table COP: 1 + cop_part · max(0, 1 − q / q_ref), q_ref the output of the series'
    smallest table point at that condition (about 5 kW for the J monobloc). The tables have no points below
    it; at lower output the heat pump does better (smaller temperature differences in both heat exchangers).
    The gain did not depend on the outdoor temperature (tested), so it is one number."""
    return 1.0 + p.cop_part * max(0.0, 1.0 - q / max(0.1, q_ref))


COP_ANCHOR = _HP["cop_anchor_c"]           # °C t_eff: above this the table is read here and scaled by ...
COP_SLOPE = _HP["cop_slope_per_k"]         # ... exp(slope·(t_eff − anchor)) ...
COP_SLOPE_CAP = _HP["cop_slope_cap_c"]     # ... up to this t_eff (no extrapolation beyond the measured range)
WIND_REF = _HP["air_wind_ref_kmh"]         # km/h: the wind at which the local-air wind shift is 0


def base_cop(table: dict, te: float, flow: float, q: float) -> tuple[float, float] | None:
    """(COP, q_ref) of the series table at the effective temperature te. Below the anchor the table itself;
    above it the table at the anchor times exp(COP_SLOPE·(te − anchor)). The table's 7 and 25 °C rows are
    rating and summer full-load points, steep from 2 to 7 °C (6.9 %/K) and flat after (0.6 %/K); a heat pump
    at winter part load gains the same 4.6 %/K over the whole range (measured: three seasons 4.5-4.7 %/K,
    about 1.6 × the Carnot slope, normal for an inverter unit). Walk-forward the daily electricity error fell
    3.9 → 3.1 % and 4.6 → 3.9 % in two winters, the hour-to-hour error 9-15 % in every period."""
    sc = reference_tables.series_cop(table, min(te, COP_ANCHOR), flow, q)
    if sc is None or te <= COP_ANCHOR:
        return sc
    return sc[0] * math.exp(COP_SLOPE * (min(te, COP_SLOPE_CAP) - COP_ANCHOR)), sc[1]


def local_air(p: Params, irr: float | None, wind: float | None, alt: bool = False) -> float:
    """K to add to the station temperature for the air at the outdoor unit (alt False: what its own sensor reads,
    the air it draws in) or for the heat pump's reading with the alternative sensor on (alt True). Learned on the
    fit window from the heat pump's outdoor reading (fit.fit_local_air): measured here +0.3-0.5 K, +0.2-0.4 K per
    100 W/m² sun, −0.5-0.8 K per 10 km/h wind; the sensor on reads about 5 K lower. Both are in the forecast.
    Unknown: no sun, WIND_REF."""
    w = WIND_REF if wind is None else wind            # unknown: neutral
    if alt:
        return p.alt_offset + p.alt_sun * (irr or 0.0) / 100.0 + p.alt_wind * (w - WIND_REF) / 10.0
    return p.air_offset + p.air_sun * (irr or 0.0) / 100.0 + p.air_wind * (w - WIND_REF) / 10.0


def table_cop(p: Params, table: dict, t_out: float, rh: float | None, flow: float, q: float,
              irr: float | None = None, wind: float | None = None) -> float | None:
    """COP from the service-manual tables for heat q: the series COP (reference_tables.series_cop; above the smallest
    model's point the larger models' points of the same machine) at the wet-bulb effective outdoor
    temperature of the air at the outdoor unit (station + local_air: sun, wind, the spot) with the temperature
    shape of base_cop, times the fitted low-output gain. None outside the tables."""
    # the air the unit draws in: the spot and the wind, not the sun. The sun warms the heat pump's own outdoor sensor (so
    # the frequency limit, which goes by that reading, keeps it), not the air through the coil: with the sun shift the
    # electricity on sunny hours came out 3-6 % above the model, without it 1-4 %, and the daily error 2.63 → 2.60 %
    # and 3.16 → 3.10 % (winter 24/25, this season); without the wind shift as well it was clearly worse (3.0, 3.8 %)
    sc = base_cop(table, t_eff(t_out + local_air(p, None, wind), rh), flow, q)
    if sc is None:
        return None
    c, q_ref = sc
    return c * part_load(p, q, q_ref)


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


def water_reading(p: Params, outlet: float, inlet: float | None, q: float | None = None) -> float:
    """The heating water's mean temperature (the water node) from the readings: with Params.loop_dt the mean of
    outlet and inlet (the outlet less half the ΔT at heat q without an inlet reading), else the outlet."""
    if not p.loop_dt:
        return outlet
    if inlet is not None and math.isfinite(inlet):
        return 0.5 * (outlet + inlet)
    return outlet - outlet_rise(p, q or 0.0)


def flow_for(p: Params, q: float, t_room: float) -> float:
    """Flow (outlet) temperature needed to deliver q kW into the house: the water's mean the radiators need for
    q, plus half the heat pump's ΔT (outlet_rise)."""
    if q <= 0:
        return t_room
    return t_room + (q / max(1e-6, p.emitter_u)) ** (1.0 / max(0.5, p.emitter_n)) + outlet_rise(p, q)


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


MASS_TAU_H = CFG["house"]["mass_tau_h"]    # h: time constant of the building mass (Cm / Hm)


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


def local_hour(ts: float) -> float:
    """Hour of the day (local time, with fraction) of a timestamp."""
    lt = time.localtime(ts)
    return lt.tm_hour + lt.tm_min / 60.0 + lt.tm_sec / 3600.0


def gain_profile(p: Params, hour: float | None) -> float:
    """kW the internal gains differ from their mean at this local hour: people, cooking, appliances, the night. Two
    harmonics (24 and 12 h), fitted with the house. Walk-forward on five periods (with the heat via the radiators):
    the room error 3/6 h ahead 0.114/0.136 → 0.112/0.130 K. None: no profile."""
    if hour is None:
        return 0.0
    a = 2.0 * math.pi * hour / 24.0
    return p.gain_c1 * math.cos(a) + p.gain_s1 * math.sin(a) + p.gain_c2 * math.cos(2 * a) + p.gain_s2 * math.sin(2 * a)


def room_step(p: Params, t: float, q: float, t_out: float, wind: float, irr: float, dt_h: float,
              irr_slow: float | None = None, t_mass: float | None = None, hour: float | None = None) -> float:
    """irr_slow: smoothed irradiance (smooth_irr); None means steady state (= irr). t_mass: the building-mass
    temperature (mass_step); None means steady state (= t, no exchange). hour: the local hour in the middle of the
    step, for the internal gains' daily profile (None: none). q: the heat into the room (with the water node the
    radiators' output, model.water_step)."""
    h = p.heat_loss + p.heat_loss_wind * wind
    m = 0.0 if t_mass is None else p.mass_coupling * (t_mass - t)
    return t + dt_h * (h * (t_out - t) + q + sun_kw(p, irr, irr_slow) + p.internal_gain + gain_profile(p, hour) + m) / p.thermal_mass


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


WATER_MASS_DEFAULT = _D["water_mass"] or 0.16   # kWh/K: the water node's capacity before a fit finds it


def water_mass(p: Params) -> float:
    """The water node's heat capacity in use (kWh/K): the fitted one, else the default (never 'the water follows at
    once': the house fit, the plan and the live node all carry the water the same way)."""
    return p.water_mass if p.water_mass > 0 else WATER_MASS_DEFAULT


def water_step(p: Params, x: float, q_in: float, dt_h: float) -> tuple[float, float]:
    """The heating water as a node: heat q_in (heat pump + boiler) goes into the water (water_mass, kWh/K), the
    radiators give emit(x) to the room. x: water excess over the room (water − room, K; water_reading) at the start. Returns (x at
    the end, the radiators' mean heat to the room over the step, kW). Integrated in WATER_SUBSTEPS pieces, each
    exact for the emitter law linearised at its start: the energy balance holds exactly. The capacity: water_mass(p)
    (the default before a fit finds it; before 0.28 a missing one let the water follow at once).
    Measured here: about 0.16 kWh/K, flow time constant ~25 min at minimum load (starts after an off block, the
    return temperature after a stop); after a stop the water gives most of its heat to the rooms within ~40 min."""
    C = water_mass(p)
    n = max(1, WATER_SUBSTEPS)
    h = dt_h / n
    e_sum = 0.0
    for _ in range(n):
        xe = max(x, 0.3)
        e0 = emit(p, x)
        g = p.emitter_n * p.emitter_u * xe ** (p.emitter_n - 1.0)      # d emit / d x
        xs = x + (q_in - e0) / g
        x2 = xs + (x - xs) * math.exp(-g * h / C)
        if x2 < 0:
            x2 = 0.0
        e_sum += q_in * h - C * (x2 - x)
        x = x2
    return x, e_sum / dt_h
