"""The refrigerant side of the heat pump: one physical cycle model of the machine (R32), separate from the water side
(hydraulics.py: pump, circuit) and the house. Inputs: compressor frequency, return water temperature, pump flow, the
air at the outdoor unit (temperature, humidity), fan speed. Outputs: the outdoor unit's electricity (compressor,
inverter, fan, electronics), the heat to the water, the outlet temperature and the cycle's states (condensing,
evaporating, liquid, discharge), so the fit can check them against HeishaMon's sensors.

The cycle, steady state, per point:
- compressor: ṁ = V·Hz·ρ_suction·η_vol(r); work from the isentropic enthalpy rise (R32) ÷ η(r, Hz); a share of the
  input lost in the inverter (to its heat sink, checked against the IPM temperature); the housing loses heat to the
  outdoor air ∝ (T_discharge − T_air); a discharge pressure drop ∝ ṁ² (the pressure sensor sits at the compressor);
- water heat exchanger: a three-zone counterflow plate exchanger (hot gas, condensing, sub-cooled liquid), UA from a
  water side ∝ flow^0.7 and a refrigerant side ∝ ṁ^0.8;
- outdoor coil: dry, or wet below the dew point (enthalpy-driven, at a fitted share of the textbook latent effect);
- superheat as a parameter (the evaporator-outlet sensor checks it).
Sensors as in the service manual's cycle diagram (p. 39): high pressure at the compressor discharge, outside pipe at
the coil inlet, eva outlet at the coil outlet, inside pipe = the liquid line, main hex outlet = the WATER after the
exchanger. Developed and validated against the developer's WH-MDC05J3E5 (docs: the refrigerant model notes).

Pure Python (no numpy): R32 properties are polynomial fits to the NIST WebBook tables (REFPROP), within ~0.1 % on
saturation properties, 0.35 kJ/kg on the isentropic enthalpy and 0.2 K on the discharge temperature for −45..70 °C and
1.0..4.5 MPa."""
from __future__ import annotations

import math
from dataclasses import dataclass

# ---------------------------------------------------------------------------------------------------- R32 properties
_P1 = {   # f(x) = Σ c_k (x / sc)^k : saturation by temperature (°C); tsat by ln(p / MPa)
    "lnp": (70.0, [-0.206902556838, 2.24220787606, -0.607429247693, 0.194410318407, -0.0513277370716,
                   0.0137339705178, -0.00450693282121, 0.00428145890827]),
    "hl": (70.0, [199.965337069, 122.128963157, 13.7444873529, 8.25077662045, -5.27535868589, -1.99844515754,
                  14.6379931903]),
    "hv": (70.0, [515.280574555, 13.1605339088, -21.444653746, -13.5421975504, -11.8488079647, 13.7866886708,
                  8.98584583492, -24.6478274604]),
    "sv": (70.0, [2.15425342057, -0.254127602959, 0.0363914538676, -0.0596308380882, -0.0240918591915,
                  0.0370577195746, 0.0251990408632, -0.0680027666765]),
    "lnrho": (70.0, [3.09534203967, 2.24857873713, -0.425474698318, 0.285299481401, 0.048408280199,
                     -0.111091707864, -0.0844516894408, 0.22302235662]),
    "tsat": (1.9617914488998245, [6.62477880366, 64.3996452277, 15.3901586595, 2.90922415411, 0.298649129336,
                                  -0.266207562763, -0.604252286039, -0.334850471157]),
}
_HPS = [440.628950945, 207.491632229, 5.03120751599, 222.552516864, -113.667469425, 54.768336142, 65.6627843228,
        34.8531284681, -20.7526753731, -17.1151602954, -11.8734375039, -3.89956130357, 3.09092043484, 1.01067408798,
        -0.224070119756]                                   # h (kJ/kg) of superheated vapour from (p MPa, s − 2.0)
_TPH = [-42.4029690782, 45.9269534752, 9.38643632892, -2.58633553807, 0.130762080671, 43.624850702, -16.1832926319,
        1.07541471737, 0.219901369558, -6.66722825748, 2.75819672475, -0.256866158311, 0.702753781094,
        -0.160337903594, -0.0334818692996]                 # T (°C) of superheated vapour from (p MPa, (h − 500) / 50)
_IDX = [(i, j) for i in range(5) for j in range(5 - i)]
_WET = (165.9825683683724, [-5.79240286636, 111.283079487, -138.196223276, 55.8402178439, 254.795750588,
                            -588.056570448, 516.8013209, -166.765895673])   # T (°C) of saturated air from h (kJ/kg)


def _poly(key: str, x: float) -> float:
    sc, c = _P1[key] if key in _P1 else _WET
    u = x / sc
    v = 0.0
    for k in reversed(c):
        v = v * u + k
    return v


def psat(t: float) -> float:
    """R32 saturation pressure (MPa absolute) at t °C."""
    return math.exp(_poly("lnp", t))


def tsat(p: float) -> float:
    """R32 saturation temperature (°C) at p MPa absolute."""
    return _poly("tsat", math.log(p))


def h_l(t: float) -> float:
    return _poly("hl", t)


def h_v(t: float) -> float:
    return _poly("hv", t)


def s_v(t: float) -> float:
    return _poly("sv", t)


def rho_v(t: float) -> float:
    return math.exp(_poly("lnrho", t))


def _2d(c: list, a: float, b: float) -> float:
    return sum(k * a ** i * b ** j for k, (i, j) in zip(c, _IDX))


def h_ps(p: float, s: float) -> float:
    """Superheated R32 enthalpy (kJ/kg) at p MPa and entropy s kJ/kgK: the isentropic discharge."""
    return _2d(_HPS, p, s - 2.0)


def t_ph(p: float, h: float) -> float:
    """Superheated R32 temperature (°C) at p MPa and enthalpy h kJ/kg: the discharge temperature."""
    return _2d(_TPH, p, (h - 500.0) / 50.0)


# ------------------------------------------------------------------------------------------------------ moist air
_PA = 101.325


def _pw(t: float) -> float:
    """Saturation vapour pressure (kPa) over water (t ≥ 0) or ice (Magnus)."""
    if t >= 0:
        return 0.61094 * math.exp(17.625 * t / (t + 243.04))
    return 0.61115 * math.exp(22.452 * t / (t + 272.55))


def h_air(t: float, rh: float) -> float:
    """Moist-air enthalpy (kJ/kg dry air) at t °C and rh %."""
    pv = max(1e-4, min(0.99, rh / 100.0)) * _pw(t)
    w = 0.622 * pv / (_PA - pv)
    return 1.006 * t + w * (2501 + 1.86 * t)


def t_of_hsat(h: float) -> float:
    return _poly("wet", h)


# ------------------------------------------------------------------------------------------------------ parameters
G = 0.101          # MPa: HeishaMon's high pressure is gauge
CW = 4.18 / 60.0   # kW/K per l/min of water
CPV = 1.1          # kJ/kgK superheated R32 vapour (suction)
CPA = 1.02         # kJ/kgK moist air (Lewis ≈ 1)
STANDBY_KW = 0.007  # the unit's electronics, compressor, fan and pump off (measured: 4373 raw samples)

# name: (start, low, high, scale): scale "log" for positive parameters, else the linear step in the fit coordinates.
# A parameter with low == high is pinned. Values pinned here come from the service manual or from periods where they
# can be measured on their own (docs).
PARAMS: dict[str, tuple[float, float, float, object]] = {
    "V":      (2.4e-5, 2.4e-5, 2.4e-5, "log"),   # m³/rev: Panasonic 9KD240 (24.0 cm³), the 05/07/09 J share it
    "kv":     (0.03, 0.0, 0.3, "log"),           # volumetric loss: η_vol = 1 − kv·(r^(1/1.2) − 1)
    "eta":    (0.75, 0.35, 0.98, "log"),         # compressor efficiency at r = 3, 40 Hz
    "e2":     (0.3, 0.0, 1.0, 0.1),              # η falls with ln(r/3)²
    "es":     (0.0, 0.0, 0.6, 0.1),              # η falls with (Hz/40 − 1)² (Li 2013)
    "kinv":   (0.04, 0.0, 0.15, "log"),          # share of the input lost in the inverter (to the IPM heat sink)
    "ksh":    (0.004, 0.0, 0.03, "log"),         # kW/K: the housing's loss to the outdoor air
    "dpd":    (100.0, 0.0, 2000.0, "log"),       # MPa/(kg/s)²: discharge pressure drop (sensor → condenser)
    "uaw":    (3.0, 0.5, 30.0, "log"),           # kW/K: water side of the plate exchanger at 15 l/min
    "uar":    (5.0, 5.0, 5.0, "log"),            # kW/K: refrigerant side at ṁ 0.012 kg/s (pinned: 36 plates)
    "fg":     (0.3, 0.03, 1.0, "log"),           # gas-zone share of the refrigerant-side transfer
    "fl":     (0.4, 0.03, 1.0, "log"),           # liquid-zone share
    "uae":    (0.45, 0.1, 3.0, "log"),           # kW/K: the outdoor coil
    "flat":   (0.35, 0.0, 1.0, 0.2),             # share of the textbook latent (wet coil) effect
    "sub":    (0.3, 0.0, 1.0, 0.2),              # liquid: T_return + sub·(T_cond − T_return)
    "sh":     (1.0, -3.0, 12.0, 1.0),            # K: superheat at the compressor suction
    "fan700": (0.103, 0.103, 0.103, "log"),      # kW: fan at 700 rpm (∝ rpm³; measured: 213 fan-only samples)
    "offe":   (0.0, -1.5, 1.5, 1.0),             # K: outside-pipe sensor
    "offh":   (-1.9, -4.0, 1.0, 0.5),            # K: main-hex-outlet (water) sensor
    "offl":   (0.0, -4.0, 4.0, 0.5),             # K: inside-pipe (liquid) sensor
    "offd":   (3.0, 0.0, 6.0, 1.0),              # K: discharge sensor (on the pipe)
    "ipa":    (12.0, 0.0, 30.0, 2.0),            # K: IPM heat sink over the air without inverter losses
    "ipr":    (0.03, 0.0, 0.5, "log"),           # K/W: IPM heat sink per W of inverter loss
    # speed: leakage back through the clearances (a share of the displaced gas per MPa of lift at 40 Hz, ∝ 1/Hz: the
    # leak per second barely depends on speed) and friction (Coulomb ∝ Hz, viscous ∝ Hz²); pinned 0 until tested
    "kl":     (0.0, 0.0, 0.0, 0.01),
    "klx":    (1.0, 1.0, 1.0, 0.1),              # the leak's speed exponent: share ∝ (40/Hz)^klx (1: a fixed leak per second)
    "kf1":    (0.0, 0.0, 0.0, 0.005),            # kW at 40 Hz: constant-torque friction (bearings, vanes)
    "kf2":    (0.0, 0.0, 0.0, 0.005),            # kW at 40 Hz: viscous friction (oil film), ∝ Hz²
    # the outdoor coil from its airflow (service manual: 39.8 m³/min at 520 rpm, ∝ rpm): conductance = ε·C_air with
    # ε = 1 − exp(−UA/C_air), UA ∝ airflow^0.6; uac = UA at 520 rpm. 0: the fixed conductance uae instead
    "uac":    (0.0, 0.0, 0.0, "log"),
    "dto":    (0.0, 0.0, 0.0, 0.05),
    "two":    (0.0, 0.0, 0.0, 0.1),              # K: inlet and outlet sensors both reading this much high (an absolute shift)
    "dpo":    (0.0, 0.0, 0.0, 0.01),             # MPa: the high-pressure transducer's offset (±1-2 % of 0-5 MPa: ±0.05-0.1)
    # start-up (5-minute data with the minutes since the compressor started, row["run"]): heat lags the steady value by
    # su_a·e^(−run/su_tau) (the unit's own water and metal warm first), the discharge pipe warms with dis_tau; 0: off
    "su_a":   (0.0, 0.0, 0.0, 0.05),             # kW of heat missing right after a start
    "su_tau": (15.0, 15.0, 15.0, 1.0),           # min
    "dis_tau": (0.0, 0.0, 0.0, 2.0),             # min (0: the discharge counts only after DIS_AFTER_MIN)
    "nr":     (0.8, 0.8, 0.8, 0.1),              # the refrigerant side's UA ∝ ṁ^nr (0.8 forced convection; ~0 film condensation)
    "shh":    (0.0, 0.0, 0.0, 0.5),              # K: superheat rises by this from 40 Hz to 20 Hz (the valve's control at low load)             # K: the inlet/outlet sensors' offset in the measured ΔT (measurement side)
    "kwl":    (0.012, 0.0, 0.03, 0.002),         # kW/K: the outdoor unit's water side losing heat to the outdoor air
                                                 # (fitted 12-14 W/K on four of five held-out weeks, 25 in deep frost)
}                                                 # (a monobloc: exchanger, pipes, heater vessel outdoors); pinned 0 for now
NAMES = list(PARAMS)
PRIORS = {"sub": (0.3, 0.15)}                     # soft: counterflow plate exchanger, the liquid leaves near the return
FAN = (336.88, 7.2, -5.05)                         # fan rpm = a + b·Hz + c·T_air when not measured (±16 rpm)


def defaults() -> dict:
    return {k: v[0] for k, v in PARAMS.items()}


def fan_of(hz: float, t_air: float) -> float:
    return FAN[0] + FAN[1] * hz + FAN[2] * t_air


@dataclass
class Point:
    """One steady operating point."""
    power_kw: float        # the outdoor unit and electronics (no pump: hydraulics.py)
    heat_kw: float         # to the water
    outlet: float          # °C
    t_cond: float          # °C, in the condenser
    t_evap: float          # °C, in the coil
    t_liquid: float        # °C, after the condenser
    t_dis: float           # °C, the discharge gas (true)
    p_dis: float           # MPa absolute, at the compressor (the pressure sensor)
    p_suc: float           # MPa absolute, at the compressor suction
    m: float               # kg/s refrigerant
    p_inv: float           # kW lost in the inverter


def sh_at(p: dict, hz: float) -> float:
    """Suction superheat (K) at a frequency: sh at 40 Hz, + shh per 20 Hz lower."""
    return p["sh"] + p.get("shh", 0.0) * (40.0 - hz) / 20.0


def _compressor(p: dict, hz: float, tc: float, te: float, tl: float, fan: float, t_air: float):
    sh = sh_at(p, hz)
    pc, pe = psat(tc), psat(te)
    rho = rho_v(te) * (te + 273.15) / (te + sh + 273.15)
    r = pc / pe
    leak = lambda pcx: max(0.0, min(0.9, p.get("kl", 0.0) * (pcx - pe) / max(0.1, hz / 40.0) ** p.get("klx", 1.0)))
    m_disp = p["V"] * hz * rho * max(0.05, 1 - p["kv"] * (r ** (1 / 1.2) - 1))
    m = m_disp * (1 - leak(pc))
    pc = pc + p["dpd"] * m * m                     # the compressor discharges above the condenser
    r = pc / pe
    m_disp = p["V"] * hz * rho * max(0.05, 1 - p["kv"] * (r ** (1 / 1.2) - 1))
    m = m_disp * (1 - leak(pc))                    # delivered: the leaked gas was compressed too, and is lost
    h1 = h_v(te) + CPV * sh
    s1 = s_v(te) + CPV * math.log((te + sh + 273.15) / (te + 273.15))
    eff = (p["eta"] - p["e2"] * math.log(r / 3.0) ** 2) * (1 - p["es"] * (hz / 40.0 - 1) ** 2)
    x = hz / 40.0
    pcomp = m_disp * (h_ps(pc, s1) - h1) / max(0.2, eff) + p.get("kf1", 0.0) * x + p.get("kf2", 0.0) * x * x
    p_inv = p["kinv"] * pcomp / max(1e-6, 1 - p["kinv"])
    h2 = h1 + pcomp / max(1e-6, m)                 # the motor sits in the discharge gas: all input into the refrigerant
    h2 = max(h1 + 1.0, h2 - p["ksh"] * max(0.0, t_ph(pc, h2) - t_air) / max(1e-6, m))   # ... less the housing's loss
    hl = h_l(tl)
    power = pcomp + p_inv + STANDBY_KW + p["fan700"] * (fan / 700.0) ** 3
    return power, m * (h1 - hl), m * (h2 - hl), m, h2, pc, pe, p_inv


def comp_eff(p: dict, hz: float, te: float, tc: float, t_suc: float) -> tuple[float, float]:
    """The compressor at its ports (a datasheet point, driven by its inverter): (volumetric efficiency, overall
    efficiency = isentropic work ÷ electrical input of the inverter, motor and compressor)."""
    pe, pc = psat(te), psat(tc)
    r = pc / pe
    rho = rho_v(te) * (te + 273.15) / (t_suc + 273.15)
    h1 = h_v(te) + CPV * (t_suc - te)
    s1 = s_v(te) + CPV * math.log((t_suc + 273.15) / (te + 273.15))
    m_geo = p["V"] * hz * rho
    m_disp = m_geo * max(0.05, 1 - p["kv"] * (r ** (1 / 1.2) - 1))
    m = m_disp * (1 - max(0.0, min(0.9, p.get("kl", 0.0) * (pc - pe) / max(0.1, hz / 40.0) ** p.get("klx", 1.0))))
    eff = (p["eta"] - p["e2"] * math.log(r / 3.0) ** 2) * (1 - p["es"] * (hz / 40.0 - 1) ** 2)
    w_is = h_ps(pc, s1) - h1
    x = hz / 40.0
    pcomp = m_disp * w_is / max(0.2, eff) + p.get("kf1", 0.0) * x + p.get("kf2", 0.0) * x * x
    return m / m_geo, m * w_is * (1 - p["kinv"]) / pcomp


def _ua_water(p: dict, lpm: float, m: float, frac: float = 1.0) -> float:
    hw = p["uaw"] * (max(1.0, lpm) / 15.0) ** 0.7
    hr = p["uar"] * frac * (max(1e-4, m) / 0.012) ** p.get("nr", 0.8)
    return 1.0 / (1.0 / hw + 1.0 / hr)


def _lmtd(a: float, b: float) -> float:
    a, b = max(0.05, a), max(0.05, b)
    return a if abs(a - b) < 1e-6 else (a - b) / math.log(a / b)


AIR_520 = 39.8 / 60.0      # m³/s at 520 rpm (heating; 51.0 m³/min at 650 rpm cooling)


def coil_g(p: dict, fan: float, t_air: float) -> float:
    """kW/K between the inlet air and the evaporating refrigerant: the fixed uae, or from the airflow (uac > 0)."""
    if p.get("uac", 0.0) <= 0:
        return p["uae"]
    x = max(0.2, fan / 520.0)
    c_air = AIR_520 * x * 1.2754 * 273.15 / (t_air + 273.15) * 1.006   # kW/K: ρ(T)·cp·V̇
    return c_air * (1.0 - math.exp(-p["uac"] * x ** 0.6 / c_air))


def _coil_te(t_air: float, rh: float | None, qe: float, uae: float, flat: float) -> float:
    dry = t_air - qe / uae
    if rh is None:
        return dry
    wet = t_of_hsat(h_air(t_air, rh) - CPA * qe / uae)
    return dry + flat * max(0.0, wet - dry)


def heating(p: dict, hz: float, t_ret: float, lpm: float, t_air: float, rh: float | None = None,
            fan: float | None = None, it: int = 10) -> Point:
    """The cycle at a frequency, a return temperature, a pump flow (l/min) and the air at the unit."""
    fan = fan or fan_of(hz, t_air)
    mc = max(0.5, lpm) * CW
    tc, te = t_ret + 5.0, t_air - 5.0
    out = None
    for _ in range(it):
        tc = min(70.0, max(t_ret + 0.3, tc))
        te = max(-45.0, min(t_air - 0.1, te))
        tl = min(tc, t_ret + p["sub"] * (tc - t_ret))
        power, qe, qc, m, h2, pc, pe, p_inv = _compressor(p, hz, tc, te, tl, fan, t_air)
        q_sc = m * (h_l(tc) - h_l(tl))
        q_cd = m * (h_v(tc) - h_l(tc))
        q_ds = max(0.0, m * (h2 - h_v(tc)))
        w1 = t_ret + q_sc / mc
        w2 = w1 + q_cd / mc
        w3 = w2 + q_ds / mc
        tdis = t_ph(pc, h2)
        s_sc = q_sc / (_lmtd(tc - w1, tl - t_ret) * _ua_water(p, lpm, m, p["fl"])) if q_sc > 1e-6 else 0.0
        s_cd = q_cd / (_lmtd(tc - w2, tc - w1) * _ua_water(p, lpm, m))
        s_ds = q_ds / (_lmtd(tdis - w3, tc - w2) * _ua_water(p, lpm, m, p["fg"])) if q_ds > 1e-6 else 0.0
        need = s_sc + s_cd + s_ds                  # share of the plate area the three duties need: 1 at the solution
        step = (need - 1.0) * max(0.3, tc - 0.5 * (w1 + w2)) / max(0.2, s_cd + s_ds)
        q_w = max(0.0, qc - p.get("kwl", 0.0) * max(0.0, t_ret + 0.5 * qc / mc - t_air))   # less the water side's loss outdoors
        out = Point(power, q_w, t_ret + q_w / mc, tc, te, tl, tdis, pc, pe, m, p_inv)
        tc = tc + max(-3.0, min(3.0, 0.7 * step))
        te = 0.5 * te + 0.5 * _coil_te(t_air, rh, qe, coil_g(p, fan, t_air), p["flat"])
    return out


def hz_for_heat(p: dict, q: float, t_ret: float, lpm: float, t_air: float, rh: float | None = None,
                fan: float | None = None, lo: float = 8.0, hi: float = 130.0) -> float | None:
    """The frequency that gives heat q (kW); None when even hi does not."""
    qh = heating(p, hi, t_ret, lpm, t_air, rh, fan, 6).heat_kw
    if qh < q:
        return None
    ql = heating(p, lo, t_ret, lpm, t_air, rh, fan, 6).heat_kw
    for _ in range(8):
        mid = min(hi - 0.5, max(lo + 0.5, lo + (q - ql) * (hi - lo) / max(1e-9, qh - ql)))
        qm = heating(p, mid, t_ret, lpm, t_air, rh, fan, 6).heat_kw
        if abs(qm - q) < 0.005:
            return mid
        if qm < q:
            lo, ql = mid, qm
        else:
            hi, qh = mid, qm
    return lo + (q - ql) * (hi - lo) / max(1e-9, qh - ql)


# ------------------------------------------------------------------------------------------------ fit residuals
# Weights: the noise each measurement is trusted to (power: S0, 1 W steps → the most precise and important).
W = {"p": 0.015, "q": 0.25, "o": 0.3, "tc": 0.6, "te": 1.2, "liq": 0.6, "hex": 0.3, "eva": 1.0, "dis": 8.0, "ipm": 1.4}
DIS_AFTER_MIN = 60.0   # the discharge temperature counts only after this long running (the shell warms up for an hour)


def residuals(p: dict, row: dict, aux_kw: float, kf: float = 1.0) -> list[float]:
    """Weighted residuals of one steady period: row has f (Hz), pel (kW, the S0 meter), q (kW), flow (outlet °C),
    inlet (°C), out (°C, the air at the unit), lpm, and optionally rh, fan, php (kPa gauge), pipe, eva, ipipe, hex,
    dis, ipm, run (minutes running). aux_kw: what the S0 meter sees besides the outdoor unit (the pump). kf: the flow
    sensor's calibration in that period (true flow = measured × kf; HeishaMon's heat is the measured flow × ΔT, so it
    reads the true heat ÷ kf). On the developer's unit the measured heat per Hz stepped −9 % in mid-2024 with the
    refrigerant side (pressures, temperatures, electricity) unchanged: a measurement drift, fitted per period."""
    frac = row.get("frac", 1.0)                       # the share of the period the compressor ran (5-minute data)
    if frac <= 0.0:                                    # compressor off the whole period: only standby + pump
        return [(STANDBY_KW + aux_kw - row["pel"]) / W["p"]] + [0.0] * 9
    if frac < 1.0:                                     # started or stopped within it: the running share of a run at
        pt = heating(p, row["f"], row["inlet"] - p.get("two", 0.0), row["lpm"] * kf, row["out"], row.get("rh"), row.get("fan"))   # f = the
        pw = frac * pt.power_kw + (1 - frac) * STANDBY_KW + aux_kw                                          # running Hz
        q_res = (frac * pt.heat_kw / kf - row["q"]) / W["q"] if row.get("q_ok", True) else 0.0
        return [(pw - row["pel"]) / W["p"], q_res] + [0.0] * 8   # temperatures mix on and off: not used
    pt = heating(p, row["f"], row["inlet"] - p.get("two", 0.0), row["lpm"] * kf, row["out"], row.get("rh"), row.get("fan"))
    q_meas = pt.heat_kw / kf + p.get("dto", 0.0) * row["lpm"] * CW   # what the sensors' ΔT makes of it
    run = row.get("run")
    if run is not None and p.get("su_a", 0.0) > 0:
        q_meas -= p["su_a"] * math.exp(-run / max(1.0, p.get("su_tau", 15.0)))
    q_res = (q_meas - row["q"]) / W["q"] if row.get("q_ok", True) else 0.0   # heat: only with a known flow zero
    r = [(pt.power_kw + aux_kw - row["pel"]) / W["p"], q_res, (pt.outlet + p.get("two", 0.0) - row["flow"]) / W["o"]]
    opt = (("php", lambda v: (tsat(pt.p_dis) - tsat(v / 1000.0 + G + p.get("dpo", 0.0))) / W["tc"]),
           ("pipe", lambda v: (pt.t_evap + p["offe"] - v) / W["te"]),
           ("ipipe", lambda v: (pt.t_liquid + p["offl"] - v) / W["liq"]),
           ("hex", lambda v: (pt.outlet + p["offh"] - v) / W["hex"]),
           ("eva", lambda v: (tsat(pt.p_suc) + sh_at(p, row["f"]) + p["offe"] - v) / W["eva"]),
           ("ipm", lambda v: (v - row["out"] - p["ipa"] - p["ipr"] * 1000 * pt.p_inv) / W["ipm"]))
    for key, f in opt:
        v = row.get(key)
        r.append(f(v) if v is not None else 0.0)
    dis = row.get("dis")
    run = row.get("run")
    tau = p.get("dis_tau", 0.0)
    if dis is not None and tau > 0 and run is not None:
        ss = pt.t_dis - p["offd"]
        r.append((ss - (ss - row["out"]) * math.exp(-run / tau) - dis) / W["dis"])
    else:
        r.append((pt.t_dis - p["offd"] - dis) / W["dis"] if dis is not None and (run is None or run >= DIS_AFTER_MIN) else 0.0)
    return r


# ------------------------------------------------------------------------------------------------------- envelope
ENVELOPE_KEYS = ("f", "out", "inlet", "lpm", "rh")


def envelope(rows: list[dict], lo_pct: float = 0.02, hi_pct: float = 0.98) -> dict:
    """The range the model was fitted on (2nd–98th percentile per input)."""
    env = {}
    for k in ENVELOPE_KEYS:
        v = sorted(r[k] for r in rows if r.get(k) is not None)
        if v:
            env[k] = (v[round(lo_pct * (len(v) - 1))], v[round(hi_pct * (len(v) - 1))])
    return env


def inside(env: dict, **x: float) -> bool:
    return all(k not in env or x[k] is None or env[k][0] <= x[k] <= env[k][1] for k in x)
