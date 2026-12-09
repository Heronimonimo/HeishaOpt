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
import threading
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


# Other refrigerants: the same forms, fitted by tools/modelbuild/props.py (CoolProp). A parameter set picks its
# refrigerant with "_fluid" (default R32); heating() / cooling() switch the property set for the calling thread.
_R290 = {   # tools/modelbuild/props.py, CoolProp 8.1.0 (2026-12-09): max error 0.05 kJ/kg saturated, 0.35 kJ/kg h(p,s)
    "P1": {
        "lnp": (70.0, [-0.745582805789, 2.137599443069, -0.583208181867, 0.17902131442, -0.049097928727, 0.013922977384, -0.003442909093, 0.001194890278]),
        "hl": (70.0, [200.005680946581, 175.04886922882, 17.974048020169, 5.28717966742, 3.210421868914, -1.194312770418, -2.139910493693, 3.56388865817]),
        "hv": (70.0, [574.85820742512, 77.230061404327, -9.538877983041, -6.793599117835, -4.792326627129, 1.830353970166, 2.989658515826, -5.41668163162]),
        "sv": (70.0, [2.372361586157, -0.076022902069, 0.05918631095, -0.043563655842, -0.003583464552, 0.002556647918, 0.008375845376, -0.014152824203]),
        "lnrho": (70.0, [2.337093488673, 2.064280130826, -0.450362346188, 0.208481719412, -0.016821120637, 0.001863207793, -0.024385760838, 0.037458347891]),
        "tsat": (2.418544650023958, [26.941910423624, 96.276283167333, 31.143052328255, 7.683150681533, -0.337888972514, -3.230453232313, -3.120589591877, -1.103901214263]),
    },
    "hps": [583.514563600673, 280.28687208053, 87.411127005448, 5.297844925584, -9.762662997869, 157.636472402572, 79.968491539578, -3.293966818221, 4.649593361281, -77.423983228266, -23.914845660257, -0.300083192575, 21.411677397244, 3.180536224724, -2.384178079053],
    "tph": [73.896567709704, 26.488847227991, -0.879603097068, 0.109386388653, 0.025193255565, 10.916109597973, -2.323945865912, 0.398748850491, -0.125019309798, -0.110997194681, -0.089369441271, 0.058341046301, 0.105500132123, 0.002991532743, -0.018562618397],
    "s0": 2.6, "h0": 720.0, "cpv": 1.712, "m_ref": 0.00943,
}
FLUIDS: dict[str, dict] = {
    "R32": {"P1": _P1, "hps": _HPS, "tph": _TPH, "s0": 2.0, "h0": 500.0, "cpv": 1.1, "m_ref": 0.012},
    "R290": _R290,
}
_R32 = FLUIDS["R32"]
_TL = threading.local()


# One physical model for all hardware: shared physics parameters, per hardware type its constants from the service
# manual (refrigerant "_fluid", displacement V, fan power fan700) and fitted sizes as "name@hw" entries (e.g. "uae@TC").
# The registry is filled through register_hardware() only (it keeps the per-p cache consistent).
HARDWARE: dict[str, dict] = {}
HW_BASE: dict = {}      # hw → base hw: a close variant inherits the base's "name@base" parameters unless it has its own
_HWC: dict = {}
_HW_VER = [0]


def register_hardware(name: str, constants: dict, base: str | None = None) -> None:
    """Add or replace a hardware type: its constants and optionally the base type whose fitted sizes it inherits."""
    HARDWARE[name] = dict(constants)
    if base:
        HW_BASE[name] = base
    else:
        HW_BASE.pop(name, None)
    _HW_VER[0] += 1
    _HWC.clear()


def for_hw(p: dict, hw: str | None) -> dict:
    """The parameters of one hardware type: the shared set, its "name@hw" entries and its constants (cached per p)."""
    if not hw:
        return p
    c = _HWC.get(hw)
    if c is not None and c[0] is p and c[2] == _HW_VER[0]:
        return c[1]
    q = {k: v for k, v in p.items() if "@" not in k}
    for h in ([HW_BASE[hw]] if hw in HW_BASE else []) + [hw]:
        suf = "@" + h
        for k, v in p.items():
            if k.endswith(suf):
                q[k[:-len(suf)]] = v
    q.update(HARDWARE.get(hw, {}))
    if "hex_area" in q and "kplate" in q:      # the plate exchanger from its spec: one coefficient × the type's area
        q["uaw"] = q["kplate"] * q["hex_area"]
    _HWC[hw] = (p, q, _HW_VER[0])
    return q


def use_fluid(name: str | None) -> None:
    """Switch the property set of the calling thread (heating(), cooling() and comp_eff() use p["_fluid"] and restore it)."""
    _TL.f = FLUIDS[name or "R32"]


def _with_fluid(fn):
    """Run fn with the property set of its parameter set p["_fluid"] and restore the caller's set afterwards."""
    import functools

    @functools.wraps(fn)
    def run(p, *a, **k):
        prev = getattr(_TL, "f", _R32)
        _TL.f = FLUIDS[p.get("_fluid") or "R32"]
        try:
            return fn(p, *a, **k)
        finally:
            _TL.f = prev
    return run


def _F() -> dict:
    return getattr(_TL, "f", _R32)


V_REF = 2.4e-5   # m³/rev: the J's displacement, the reference of the refrigerant-side scales below


def _mref(p: dict) -> float:
    """kg/s: the reference refrigerant mass flow of the machine: the fluid's (the latent heat of R32 at 0.012 kg/s) times
    the displacement relative to the J. Pipes, valves and the plate exchanger's refrigerant side are sized with the
    compressor, so their pressure drop (dps) and film coefficient (uar) scale with the machine's own flow, not the J's."""
    return _F()["m_ref"] * p.get("V", V_REF) / V_REF


def _poly(key: str, x: float) -> float:
    sc, c = _F()["P1"][key] if key != "wet" else _WET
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
    f = _F()
    return _2d(f["hps"], p, s - f["s0"])


def t_ph(p: float, h: float) -> float:
    """Superheated R32 temperature (°C) at p MPa and enthalpy h kJ/kg: the discharge temperature."""
    f = _F()
    return _2d(f["tph"], p, (h - f["h0"]) / 50.0)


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
    "ev0":    (1.0, 1.0, 1.0, 0.05),                  # η_vol's constant factor (suction gas heated in the cylinder; 1: none)
    "kfr":    (0.0, 0.0, 0.0, 0.2),                   # frost on a coil below 0 °C: share of the latent driving force lost (0: none)
    "kice":   (0.0, 0.0, 0.0, 0.2),                   # ice state (0..1, since the last defrost): coil conductance ÷ (1 + kice·ice)
    "uax":    (0.6, 0.6, 0.6, 0.1),                   # the coil's UA ∝ airflow^uax (0.6: fin-tube correlations; 0.4-0.8)
    "fx0":    (0.0, 0.0, 0.0, 0.1),                   # share of 520 rpm that moves no air (fan curve offset; research)
    "nw":     (0.7, 0.7, 0.7, 0.1),                   # water-side flow exponent of the plate exchanger (research; 8 Dec flow steps)
    "khx":    (0.0, 0.0, 0.0, 0.05),                  # exchanger-outlet sensor pulled toward the condensing temperature (8 Dec: +0.017 K/Hz)
    "kinv2":  (0.0, 0.0, 0.0, 0.02),                  # 1/kW: inverter loss growing with load, kinv2·P² (research; literature: losses ∝ current²)
    "prun":   (0.0, 0.0, 0.0, 0.01),                  # kW drawn while the compressor runs beyond the compressor and fan (PFC/inverter idle, control board, valve coils)
    "gmc":    (0.0, 0.0, 0.0, 0.05),                  # share of the off-period microclimate δ (air at the unit − weather station, from wind) that holds while running
    "rc":     (0.0, 0.0, 0.0, 0.05),                  # recirculation: share of the coil's cold exhaust air drawn back into its intake (0: free-standing; a badly placed unit 0.1-0.3)
    "bwc":    (0.0, 0.0, 0.0, 0.005),                 # a water sensor's coupling to the compressor compartment (share of (compartment − water))
    "tcr":    (0.0, 0.0, 0.0, 2.0),                   # K: the compartment's rise above the outdoor air while running
    "dps":    (0.0, 0.0, 0.0, 0.5),                   # K: the suction line's and 4-way valve's saturation-temperature drop between the evaporator and the compressor at 0.012 kg/s (∝ m²)
    "paf":    (0.0, 0.0, 0.0, 0.01),                  # kW anti-freeze heater on the expansion vessel: on while the unit's own outdoor sensor < 3 °C, off > 4 °C, compressor on or off (measured ~0.029)
    "pref":   (0.0, 0.0, 0.0, 0.01),                  # kW fixed running loss whose heat the refrigerant carries (refrigerant-cooled inverter heat sink)
    "hzo":    (0.0, 0.0, 0.0, 0.5),                   # Hz: the compressor's true speed above the reported frequency (0: as reported)
    "hzs":    (1.0, 1.0, 1.0, 0.05),                  # the compressor's effective speed per reported Hz (displacement relative to the series; 1: as the series)
    "e1":     (0.0, 0.0, 0.0, 0.05),                  # η falls by e1·ln(r/3) (asymmetric: the peak shifts to lower ratios for e1 > 0)
    "k4w":    (0.0, 0.0, 0.0, 0.002),                 # kW/K: heat exchange in the 4-way valve between the discharge and suction gas (0: none)
    "pcold":  (0.0, 0.0, 0.0, 0.02),                  # kW: heaters switched on in frost (base-pan, ...), fading in from +2 to −2 °C air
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
    "dto":    (0.0, 0.0, 0.0, 0.05),                  # K: the inlet/outlet sensors' offset in the measured ΔT (measurement side)
    "two":    (0.0, 0.0, 0.0, 0.1),              # K: inlet and outlet sensors both reading this much high (an absolute shift)
    "dpo":    (0.0, 0.0, 0.0, 0.01),             # MPa: the high-pressure transducer's offset (±1-2 % of 0-5 MPa: ±0.05-0.1)
    # start-up (5-minute data with the minutes since the compressor started, row["run"]): heat lags the steady value by
    # su_a·e^(−run/su_tau) (the unit's own water and metal warm first), the discharge pipe warms with dis_tau; 0: off
    "su_a":   (0.0, 0.0, 0.0, 0.05),             # kW of heat missing right after a start
    "su_tau": (15.0, 15.0, 15.0, 1.0),           # min
    "dis_tau": (0.0, 0.0, 0.0, 2.0),             # min (0: the discharge counts only after DIS_AFTER_MIN)
    "nr":     (0.8, 0.8, 0.8, 0.1),              # the refrigerant side's UA ∝ ṁ^nr (0.8 forced convection; ~0 film condensation)
    "shh":    (0.0, 0.0, 0.0, 0.5),                   # K: superheat rises by this from 40 Hz to 20 Hz (the valve's control at low load)
    "sbh":    (0.0, 0.0, 0.0, 0.05),                  # the liquid's subcooling share grows by this per 20 Hz below 40 (part load)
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


def sub_at(p: dict, hz: float) -> float:
    """The liquid's position between return and condensing temperature (0: at the return, fully subcooled) at a
    frequency: sub at 40 Hz, sbh less per 20 Hz lower (more liquid held in the condenser at part load)."""
    return max(0.0, min(1.0, p["sub"] - p.get("sbh", 0.0) * (40.0 - hz) / 20.0))


def sh_at(p: dict, hz: float) -> float:
    """Suction superheat (K) at a frequency: sh at 40 Hz, + shh per 20 Hz lower."""
    return p["sh"] + p.get("shh", 0.0) * (40.0 - hz) / 20.0


def _compressor(p: dict, hz: float, tc: float, te: float, tl: float, fan: float, t_air: float):
    """The compressor with the 4-way valve's internal heat exchange (k4w, kW/K between the discharge and the suction
    gas in the valve body): the suction gas reaches the compressor warmer (more superheat, less density, a hotter
    discharge) and the discharge gas gives that heat back before the condenser. Returns the condenser-inlet enthalpy
    and, last, the compressor's own discharge enthalpy (for the discharge sensor)."""
    sh0 = sh_at(p, hz)
    out = _compressor_at(p, hz, tc, te, tl, fan, t_air, sh0)
    k4 = p.get("k4w", 0.0)
    if k4 <= 0:
        return out + (out[4],)
    dq = 0.0
    for _ in range(3):
        m, h2, pc = out[3], out[4], out[5]
        dq = k4 * max(0.0, t_ph(pc, h2) - (te + sh0 + dq / max(1e-6, m * _F()["cpv"])))
        out = _compressor_at(p, hz, tc, te, tl, fan, t_air, sh0 + dq / max(1e-6, out[3] * _F()["cpv"]))
    power, qe, qc, m, h2, pc, pe, p_inv = out
    hl = h_l(tl)
    h1c = h_v(te) + _F()["cpv"] * sh0                        # the coil's outlet: the evaporator's heat is set before the valve
    h2c = h2 - dq / max(1e-6, m)                     # the gas leaves the valve for the condenser cooler by dq
    return power, m * (h1c - hl), m * (h2c - hl), m, h2c, pc, pe, p_inv, h2


def _compressor_at(p: dict, hz: float, tc: float, te: float, tl: float, fan: float, t_air: float, sh: float):
    pc, pe = psat(tc), psat(te)
    rho = rho_v(te) * (te + 273.15) / (te + sh + 273.15)
    r = pc / pe
    leak = lambda pcx: max(0.0, min(0.9, p.get("kl", 0.0) * (pcx - pe) / max(0.1, hz / 40.0) ** p.get("klx", 1.0)))
    m_disp = p["V"] * hz * rho * p.get("ev0", 1.0) * max(0.05, 1 - p["kv"] * (r ** (1 / 1.2) - 1))
    m = m_disp * (1 - leak(pc))
    pc = pc + p["dpd"] * m * m                     # the compressor discharges above the condenser
    r = pc / pe
    m_disp = p["V"] * hz * rho * p.get("ev0", 1.0) * max(0.05, 1 - p["kv"] * (r ** (1 / 1.2) - 1))
    m = m_disp * (1 - leak(pc))                    # delivered: the leaked gas was compressed too, and is lost
    h1 = h_v(te) + _F()["cpv"] * sh
    s1 = s_v(te) + _F()["cpv"] * math.log((te + sh + 273.15) / (te + 273.15))
    eff = (p["eta"] - p.get("e1", 0.0) * math.log(r / 3.0) - p["e2"] * math.log(r / 3.0) ** 2) * (1 - p["es"] * (hz / 40.0 - 1) ** 2)
    x = hz / 40.0
    pcomp = m_disp * (h_ps(pc, s1) - h1) / max(0.2, eff) + p.get("kf1", 0.0) * x + p.get("kf2", 0.0) * x * x
    p_inv = p["kinv"] * pcomp / max(1e-6, 1 - p["kinv"]) + p.get("kinv2", 0.0) * pcomp * pcomp   # + a share growing with load (I²R)
    h2 = h1 + (pcomp + p.get("pref", 0.0)) / max(1e-6, m)   # the motor sits in the discharge gas: all input into the
    #   refrigerant, plus a fixed running loss cooled by the refrigerant (pref: inverter heat sink, PFC, drivers)
    h2 = max(h1 + 1.0, h2 - p["ksh"] * max(0.0, t_ph(pc, h2) - t_air) / max(1e-6, m))   # ... less the housing's loss
    hl = h_l(tl)
    power = (pcomp + p_inv + STANDBY_KW + p.get("prun", 0.0) + p.get("pref", 0.0) + p["fan700"] * (fan / 700.0) ** 3
             + p.get("pcold", 0.0) * max(0.0, min(1.0, (2.0 - t_air) / 4.0)))   # heaters in frost (base pan, ...)
    return power, m * (h1 - hl), m * (h2 - hl), m, h2, pc, pe, p_inv


@_with_fluid
def comp_eff(p: dict, hz: float, te: float, tc: float, t_suc: float) -> tuple[float, float]:
    """The compressor at its ports (a datasheet point, driven by its inverter): (volumetric efficiency, overall
    efficiency = isentropic work ÷ electrical input of the inverter, motor and compressor)."""
    pe, pc = psat(te), psat(tc)
    r = pc / pe
    rho = rho_v(te) * (te + 273.15) / (t_suc + 273.15)
    h1 = h_v(te) + _F()["cpv"] * (t_suc - te)
    s1 = s_v(te) + _F()["cpv"] * math.log((t_suc + 273.15) / (te + 273.15))
    m_geo = p["V"] * hz * rho
    m_disp = m_geo * p.get("ev0", 1.0) * max(0.05, 1 - p["kv"] * (r ** (1 / 1.2) - 1))
    m = m_disp * (1 - max(0.0, min(0.9, p.get("kl", 0.0) * (pc - pe) / max(0.1, hz / 40.0) ** p.get("klx", 1.0))))
    eff = (p["eta"] - p.get("e1", 0.0) * math.log(r / 3.0) - p["e2"] * math.log(r / 3.0) ** 2) * (1 - p["es"] * (hz / 40.0 - 1) ** 2)
    w_is = h_ps(pc, s1) - h1
    x = hz / 40.0
    pcomp = m_disp * w_is / max(0.2, eff) + p.get("kf1", 0.0) * x + p.get("kf2", 0.0) * x * x
    return m / m_geo, m * w_is * (1 - p["kinv"]) / pcomp


def _ua_water(p: dict, lpm: float, m: float, frac: float = 1.0) -> float:
    hw = p["uaw"] * (max(1.0, lpm) / 15.0) ** p.get("nw", 0.7)   # water side of the plate exchanger ∝ flow^nw
    hr = p["uar"] * frac * (max(1e-4, m) / _mref(p)) ** p.get("nr", 0.8)
    return 1.0 / (1.0 / hw + 1.0 / hr)


def _lmtd(a: float, b: float) -> float:
    a, b = max(0.05, a), max(0.05, b)
    return a if abs(a - b) < 1e-6 else (a - b) / math.log(a / b)


AIR_520 = 39.8 / 60.0      # m³/s at 520 rpm (J: heating; 51.0 m³/min at 650 rpm cooling); other hardware: p["air520"]
                           # (its manual's airflow per rpm, e.g. the T-CAP J's two fans: 69.2 m³/min at 440/480 rpm)


def coil_g(p: dict, fan: float, t_air: float) -> float:
    """kW/K between the inlet air and the evaporating refrigerant: the fixed uae, or from the airflow (uac > 0)."""
    if p.get("uac", 0.0) <= 0:
        return p["uae"]
    x = max(0.2, fan / 520.0)
    x0 = p.get("fx0", 0.0)                       # airflow offset: V̇ ∝ (rpm − x0·520) / (1 − x0) (fan against system resistance)
    if x0 > 0:
        x = max(0.05, (x - x0) / (1.0 - x0))
    c_air = p.get("air520", AIR_520) * x * 1.2754 * 273.15 / (t_air + 273.15) * 1.006   # kW/K: ρ(T)·cp·V̇
    return c_air * (1.0 - math.exp(-p["uac"] * x ** p.get("uax", 0.6) / c_air))


def _coil_te(t_air: float, rh: float | None, qe: float, uae: float, flat: float, kfr: float = 0.0) -> float:
    """The evaporating temperature: dry coil, raised by condensation's latent heat (flat) on a wet coil; on a coil
    below 0 °C the moisture freezes instead and the ice (insulating, blocking the air) lowers it (kfr: the share of the
    latent driving force lost to frost, ramping in over the first 2 K below 0)."""
    dry = t_air - qe / uae
    if rh is None:
        return dry
    wet = t_of_hsat(h_air(t_air, rh) - CPA * qe / uae)
    lat = max(0.0, wet - dry)
    ice = max(0.0, min(1.0, -dry / 2.0)) if kfr > 0 else 0.0
    return dry + (flat * (1.0 - ice) - kfr * ice) * lat


def _heat_eval(p, hz, t_ret, lpm, t_air, rh, fan, ice, mc, tc, te, m_prev, need_form=False):
    """One evaluation of the heating cycle at (tc, te): the point, the condenser step (K, 0 at the solution; with
    need_form the plate-area balance need − 1 instead, for the Newton solver), the coil's evaporating temperature for
    this duty (= te at the solution) and the mass flow."""
    tl = min(tc, t_ret + sub_at(p, hz) * (tc - t_ret))
    dts = p.get("dps", 0.0) * (m_prev / _mref(p)) ** 2 if p.get("dps", 0.0) > 0 else 0.0   # suction line + 4-way valve
    power, qe, qc, m, h2, pc, pe, p_inv, h2d = _compressor(p, max(1.0, hz * p.get("hzs", 1.0) + p.get("hzo", 0.0)), tc, te - dts, tl, fan, t_air)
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
    out = Point(power, q_w, t_ret + q_w / mc, tc, te, tl, tdis if h2d == h2 else t_ph(pc, h2d), pc, pe, m, p_inv)
    g = coil_g(p, fan, t_air) / (1.0 + p.get("kice", 0.0) * max(0.0, min(3.0, ice)))   # ice on the coil (0..1; the coil-ice research form up to 3)
    t_in = t_air
    if p.get("rc", 0.0) > 0:                   # a share of the cold exhaust air drawn back in (placement)
        x = max(0.2, fan / 520.0)
        t_in = t_air - p["rc"] * qe / (p.get("air520", AIR_520) * x * 1.2754 * 273.15 / (t_air + 273.15) * 1.006)
    te_coil = _coil_te(t_in, rh, qe, g, p["flat"], p.get("kfr", 0.0))
    if need_form:
        return out, need - 1.0, te_coil, m
    return out, step, te_coil, m


SOLVER_TOL = 1e-3      # K, the Newton solver's tolerance on tc and te
SOLVER_MAX = 30


@_with_fluid
def heating(p: dict, hz: float, t_ret: float, lpm: float, t_air: float, rh: float | None = None,
            fan: float | None = None, it: int = 10, ice: float = 0.0) -> Point:
    """The cycle at a frequency, a return temperature, a pump flow (l/min) and the air at the unit."""
    fan = fan or fan_of(hz, t_air)
    mc = max(0.5, lpm) * CW
    tc, te = t_ret + 5.0, t_air - 5.0
    out = None
    m_prev = 0.010
    lo_tc, hi_tc, lo_te, hi_te = t_ret + 0.3, 70.0, -45.0, t_air - 0.1
    newton = bool(p.get("_newton"))       # p["_newton"]: damped Newton after a few relaxation steps (converged; as fitted)
    for _ in range(min(it, 6) if newton else it):
        tc = min(hi_tc, max(lo_tc, tc))
        te = max(lo_te, min(hi_te, te))
        out, step, te_coil, m_prev = _heat_eval(p, hz, t_ret, lpm, t_air, rh, fan, ice, mc, tc, te, m_prev)
        tc = tc + max(-3.0, min(3.0, 0.7 * step))
        te = 0.5 * te + 0.5 * te_coil
    if not newton:
        return out
    # damped Newton on F(tc, te) = (need − 1, te_coil − te): the plate area the duties need, the coil's balance
    def F(a, b):                               # no shared state: solves may run in parallel threads
        o, st, tco, mm = _heat_eval(p, hz, t_ret, lpm, t_air, rh, fan, ice, mc, a, b, m_prev, need_form=True)
        return o, st, tco - b, mm
    tc = min(hi_tc, max(lo_tc, tc)); te = max(lo_te, min(hi_te, te))
    return _newton(F, tc, te, lo_tc, hi_tc, lo_te, hi_te)


def _newton(F, tc, te, lo_tc, hi_tc, lo_te, hi_te):
    out, f1, f2, m_prev = F(tc, te)
    for _ in range(SOLVER_MAX):
        h = 0.01
        _, a1, a2, _ = F(tc + h, te)
        _, b1, b2, _ = F(tc, te + h)
        j11, j21, j12, j22 = (a1 - f1) / h, (a2 - f2) / h, (b1 - f1) / h, (b2 - f2) / h
        det = j11 * j22 - j12 * j21
        if abs(det) < 1e-12:
            break
        dtc = -(f1 * j22 - f2 * j12) / det
        dte = -(j11 * f2 - j21 * f1) / det
        lam, n0 = 1.0, f1 * f1 + f2 * f2
        while True:                            # backtracking: accept a step that lowers |F|
            ntc = min(hi_tc, max(lo_tc, tc + lam * dtc)); nte = max(lo_te, min(hi_te, te + lam * dte))
            o, g1, g2, mm = F(ntc, nte)
            if g1 * g1 + g2 * g2 < n0 or lam < 0.05:
                break
            lam *= 0.5
        moved = max(abs(ntc - tc), abs(nte - te))
        tc, te, out, f1, f2, m_prev = ntc, nte, o, g1, g2, mm
        if moved < SOLVER_TOL and abs(f1) < 1e-4 and abs(f2) < SOLVER_TOL:
            break
    return out


@_with_fluid
def cooling(p: dict, hz: float, t_ret: float, lpm: float, t_air: float, fan: float | None = None, it: int = 14) -> Point:
    """The reversed cycle (cooling): the plate exchanger evaporates (the water cools), the outdoor coil condenses (dry,
    to the air). Same compressor and parameters as heating; the liquid leaves the coil between the air and the
    condensing temperature (sub). heat_kw is the cooling delivered to the water (positive); outlet the cooled water."""
    fan = fan or 650.0
    mc = max(0.5, lpm) * CW
    te, tc = t_ret - 6.0, t_air + 8.0
    out = None
    m_prev = 0.010
    for _ in range(it):
        te = max(-20.0, min(t_ret - 0.2, te))
        tc = max(t_air + 0.5, min(70.0, tc))
        tl = t_air + p["sub"] * (tc - t_air)
        dts = p.get("dps", 0.0) * (m_prev / _mref(p)) ** 2 if p.get("dps", 0.0) > 0 else 0.0
        power, qe, qc, m, h2, pc, pe, p_inv, h2d = _compressor(p, max(1.0, hz * p.get("hzs", 1.0) + p.get("hzo", 0.0)), tc, te - dts, tl, fan, t_air)
        m_prev = m
        eps = 1.0 - math.exp(-_ua_water(p, lpm, m) / mc)          # evaporating refrigerant: one temperature
        q_w = max(0.0, qe - p.get("kwl", 0.0) * max(0.0, t_air - (t_ret - 0.5 * qe / mc)))   # less the warm air's gain
        out = Point(power, q_w, t_ret - q_w / mc, tc, te, tl, t_ph(pc, h2d), pc, pe, m, p_inv)
        te = 0.5 * te + 0.5 * (t_ret - qe / max(1e-6, eps * mc))
        tc = 0.5 * tc + 0.5 * (t_air + qc / max(1e-6, coil_g(p, fan, t_air)))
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
def dto_eff(p: dict, row: dict) -> float:
    """K: the outlet reading high while running: a fixed part (dto) plus a coupling to the unit's compartment
    (bwc × ((air + tcr) − water)): a sensor picking up the warm compressor compartment reads the water too warm,
    more so the colder the water (cooling) than when it is warm (heating)."""
    w = 0.5 * ((row.get("flow") or 0.0) + (row.get("inlet") or 0.0)) - p.get("two", 0.0)
    return p.get("dto", 0.0) + p.get("bwc", 0.0) * ((row.get("out") or 0.0) + p.get("tcr", 0.0) - w)


def q_sigma(row: dict, meas: bool = False) -> float:
    """kW: the measured heat's uncertainty. W["q"], or with meas (a fit option) from its parts: ΔT ±0.15 K at the flow,
    flow ±0.3 l/min at the ΔT, 5 % meter scale error."""
    if not meas:
        return W["q"]
    lpm = max(1.0, row.get("lpm") or 0.0)
    dt = abs((row.get("flow") or 0.0) - (row.get("inlet") or 0.0))
    q = abs(row.get("q") or 0.0)
    if row.get("qs_t") is not None:              # per row: the readings' steps (dithered or stuck), a systematic part, 3 % gain
        return max(0.03, math.sqrt((lpm * CW * row["qs_t"]) ** 2 + (dt * CW * row["qs_f"]) ** 2 + (0.03 * q) ** 2))
    return max(0.1, math.sqrt((lpm * CW * 0.15) ** 2 + (dt * CW * 0.3) ** 2 + (0.05 * q) ** 2))


DIS_AFTER_MIN = 60.0   # the discharge temperature counts only after this long running (the shell warms up for an hour)


def residuals(p: dict, row: dict, aux_kw: float, kf: float = 1.0, q_sigma_meas: bool = False,
              cool_sensors: bool = False) -> list[float]:
    """Weighted residuals of one steady period: row has f (Hz), pel (kW, the S0 meter), q (kW), flow (outlet °C),
    inlet (°C), out (°C, the air at the unit), lpm, and optionally rh, fan, php (kPa gauge), pipe, eva, ipipe, hex,
    dis, ipm, run (minutes running). aux_kw: what the S0 meter sees besides the outdoor unit (the pump). kf: the flow
    sensor's calibration in that period (true flow = measured × kf; HeishaMon's heat is the measured flow × ΔT, so it
    reads the true heat ÷ kf). On the developer's unit the measured heat per Hz stepped −9 % in mid-2024 with the
    refrigerant side (pressures, temperatures, electricity) unchanged: a measurement drift, fitted per period.
    q_sigma_meas: the heat residual's noise from the measurement (q_sigma) instead of W["q"]; cool_sensors: cooling rows
    also fit the refrigerant sensors (pressure, coil pipe, liquid line, discharge). Both are fit options (FitOptions)."""
    p = for_hw(p, row.get("hw"))
    if p.get("gmc", 0.0) and row.get("dmc") is not None:   # the air at the unit: weather station + gmc × microclimate δ
        row = dict(row, out=row["out"] + p["gmc"] * row["dmc"])
    if row.get("mode") == "cool":                     # a cooling period: the reversed cycle, measured cooling (positive)
        kf_ = kf
        pt = cooling(p, row["f"], row["inlet"] - p.get("two", 0.0), row["lpm"] * kf_, row["out"], row.get("fan"))
        q_meas = pt.heat_kw / kf_ - dto_eff(p, row) * row["lpm"] * CW      # the outlet reading high shrinks the cooling ΔT
        r = [(pt.power_kw + aux_kw - row["pel"]) / W["p"], (q_meas - row["q"]) / q_sigma(row, q_sigma_meas),
             (pt.outlet + p.get("two", 0.0) - row["flow"]) / W["o"]]
        if cool_sensors:                              # the sensors in their cooling roles
            g = lambda k, fn: fn(row[k]) if row.get(k) is not None else 0.0
            r += [g("php", lambda v: (tsat(pt.p_dis) - tsat(v / 1000.0 + G + p.get("dpo", 0.0))) / W["tc"]),   # discharge pressure
                  g("pipe", lambda v: (pt.t_cond + p["offe"] - v) / W["te"]),          # coil pipe: condensing in the coil
                  g("ipipe", lambda v: (pt.t_evap + p["offl"] - v) / W["liq"]),        # liquid line: evaporating in the plate
                  g("dis", lambda v: (pt.t_dis - p.get("offd", 0.0) - v) / W["dis"])]   # discharge gas
        return r + [0.0] * (10 - len(r))
    frac = row.get("frac", 1.0)                       # the share of the period the compressor ran (5-minute data)
    aux_kw = aux_kw + p.get("paf", 0.0) * row.get("afh", 0.0)   # the expansion vessel's anti-freeze heater (share on)
    if frac <= 0.0:                                    # compressor off the whole period: only standby + pump
        return [(STANDBY_KW + aux_kw - row["pel"]) / W["p"]] + [0.0] * 9
    if frac < 1.0:                                     # started or stopped within it: the running share of a run at
        pt = heating(p, row["f"], row["inlet"] - p.get("two", 0.0), row["lpm"] * kf, row["out"], row.get("rh"), row.get("fan"), ice=row.get("ice") or 0.0)   # f = the
        pw = frac * pt.power_kw + (1 - frac) * STANDBY_KW + aux_kw                                          # running Hz
        q_res = (frac * pt.heat_kw / kf - row["q"]) / q_sigma(row, q_sigma_meas) if row.get("q_ok", True) else 0.0
        return [(pw - row["pel"]) / W["p"], q_res] + [0.0] * 8   # temperatures mix on and off: not used
    pt = heating(p, row["f"], row["inlet"] - p.get("two", 0.0), row["lpm"] * kf, row["out"], row.get("rh"), row.get("fan"), ice=row.get("ice") or 0.0)
    q_meas = pt.heat_kw / kf + dto_eff(p, row) * row["lpm"] * CW     # what the sensors' ΔT makes of it
    run = row.get("run")
    if run is not None and p.get("su_a", 0.0) > 0:
        q_meas -= p["su_a"] * math.exp(-run / max(1.0, p.get("su_tau", 15.0)))
    q_res = (q_meas - row["q"]) / q_sigma(row, q_sigma_meas) if row.get("q_ok", True) else 0.0   # heat: only with a known flow zero
    r = [(pt.power_kw + aux_kw - row["pel"]) / W["p"], q_res, (pt.outlet + p.get("two", 0.0) - row["flow"]) / W["o"]]
    opt = (("php", lambda v: (tsat(pt.p_dis) - tsat(v / 1000.0 + G + p.get("dpo", 0.0))) / W["tc"]),
           ("pipe", lambda v: (pt.t_evap + p["offe"] - v) / W["te"]),
           ("ipipe", lambda v: (pt.t_liquid + p["offl"] - v) / W["liq"]),
           ("hex", lambda v: (pt.outlet + p["offh"] + p.get("khx", 0.0) * (pt.t_cond - pt.outlet) - v) / W["hex"]),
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
