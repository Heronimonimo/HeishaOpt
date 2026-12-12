"""The scroll compressor with vapour injection through an economiser (cycle_model: scroll_compressor and
injection_present, Series constants of the M Series; the M Series' hardware files).

1. The rotary path is unchanged: J, T-CAP J and L give the results recorded before the scroll path was added (a frozen
   parameter set, the shipped hardware files), and the scroll/injection parameters change nothing for them
   (bit-identical in one process).
2. The scroll without injection: no clearance re-expansion (volumetric_loss has no effect), the efficiency's ratio
   terms centred on the built-in ratio.
3. Injection: off above the air threshold (bit-identical to the plain scroll there), on in the cold: more mass flow
   through the condenser, more heat, more power; at the same cycle temperatures the discharge about as before (vapour,
   not liquid, injection) and a better COP; energy balance closes; the injected share
   follows the economiser's balance and grows with its effectiveness; the ramp is continuous."""
import importlib, math, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
RF = importlib.import_module("wpo.cycle_model")
HC = importlib.import_module("wpo.hardware_config")
HC.register_all()
assert HC.validate() == [], HC.validate()

# ------------------------------------------------------------------ 1. J / T-CAP J / L unchanged (recorded 2026-12-09;
# re-recorded 2026-12-12 with the constants of physics.yaml: water 4.186 not 4.18, the atmosphere 0.101325 MPa)
GOLDEN = {
    'fitted|J|h|25': [0.6908607640701967, 3.370199225338975, 32.8457160603321, 2.3352595005615204, 93.77479989392424, 0.011035530597056859],
    'fitted|J|h|55': [1.9100370660772354, 5.02156372385372, 37.68747582277362, -10.880769746468935, 155.16422806132604, 0.014349010371788238],
    'fitted|J|h|75': [3.375945383563312, 6.046661998706075, 42.094100721527376, -18.41715985193497, 233.15757944864728, 0.014206409962236275],
    'fitted|J|c|45': [1.5943483556153568, 5.034335628384571, 41.278812101947835, 8.194487595844826, 108.38596691290778, 0.020184084887868967],
    'fitted|TC|h|25': [1.3320012294528747, 5.809352342540449, 34.713854037210346, 0.8846599142583695, 99.3447702605593, 0.01828169619303538],
    'fitted|TC|h|55': [3.8590643767486963, 9.148415397828723, 39.51978286259924, -12.275843751042787, 169.97573334409878, 0.024146952286835943],
    'fitted|TC|h|75': [7.143914372177187, 11.758526854801422, 43.57877960741023, -19.777938668919067, 260.54220583363536, 0.024248732885074543],
    'fitted|TC|c|45': [3.383797050752001, 8.06921552086664, 45.73801780738976, 5.92059412971615, 130.8247503857734, 0.03250966808068409],
    'fitted|L|h|25': [0.6785684011075814, 3.5720400993506938, 33.506637582798575, 2.4076334649886015, 56.019121101087656, 0.01038632289331125],
    'fitted|L|h|55': [1.8762297578451004, 5.335563655931634, 38.61874500376547, -10.86715896420943, 79.82178658538946, 0.014561766047714555],
    'fitted|L|h|75': [3.1379576619999923, 6.186858982435757, 43.02922190418658, -18.43622144772342, 110.78785646058626, 0.015148176198305545],
    'fitted|L|c|45': [1.6920806938128772, 5.678801277746953, 41.28966062361063, 7.634699316389693, 72.27301875792996, 0.019784668784416957],
    'fitted|WDG09LE5|h|25': [0.6794078818348435, 3.591842741337677, 33.52414361638465, 2.598832376152044, 55.9701009812973, 0.010444197386460498],
    'fitted|WDG09LE5|h|55': [1.8787437306904564, 5.36311613978389, 38.637425303951126, -10.668511101729075, 79.66087649228045, 0.014646395933787948],
    'fitted|WDG09LE5|h|75': [3.136897359442968, 6.211178895472584, 43.04507432394187, -18.2410681918003, 110.27128123900891, 0.01524127524165712],
    'fitted|WDG09LE5|c|45': [1.6809268776574373, 5.695433671517908, 40.54570864761476, 7.622377678160927, 71.77205730772991, 0.01980039546439523],
    'variants|J|h|25': [0.6970201273892497, 3.461855949385475, 32.78366240490507, 2.2289180015543613, 97.27152510306541, 0.011362330166791234],
    'variants|J|h|55': [1.9424127268234759, 5.188112537948919, 37.91646961980779, -11.029364566398437, 159.38400217204256, 0.014899942548732106],
    'variants|J|h|75': [3.389921667453975, 6.178690603134868, 42.15860680394051, -18.544316043253502, 235.53297171077529, 0.014715309556820334],
    'variants|J|c|45': [1.6365270038202162, 5.3812975495972095, 41.93648420348357, 7.951212804789201, 109.28395010600534, 0.021563475654586],
    'variants|TC|h|25': [1.3503470793463996, 6.146066631211314, 34.58437951011662, 0.5444363257221749, 98.99653545297967, 0.01952241600110701],
    'variants|TC|h|55': [3.99218381581082, 9.678001357667304, 40.03131568660196, -12.641479356218461, 170.2734998763116, 0.025835250762912855],
    'variants|TC|h|75': [7.355892431684136, 12.337012579135894, 43.807037416894055, -20.098722190954568, 260.17657048007794, 0.02589307769316015],
    'variants|TC|c|45': [3.5502592597988376, 8.833819265262996, 47.02968447090544, 5.380714773455525, 130.5739647489938, 0.03567029435918221],
    'variants|L|h|25': [0.6829675092777076, 3.5755677496633633, 33.67600575325564, 2.400799091013851, 58.38436840255019, 0.010376283041603191],
    'variants|L|h|55': [1.8880163399977707, 5.395418302602774, 38.647368190508175, -10.913751235399207, 82.22706344821869, 0.014709493000645647],
    'variants|L|h|75': [3.1395910861976555, 6.238042338020989, 43.056698291871356, -18.484110149684216, 113.2094799210187, 0.015309274377346112],
    'variants|L|c|45': [1.7201217979380619, 5.8272704745875865, 41.56044729595092, 7.529506854451052, 74.06796700778271, 0.020236379652847986],
    'variants|WDG09LE5|h|25': [0.6833818708292448, 3.5962759592345526, 33.65728159269979, 2.591629325484876, 58.268726932897394, 0.010437376950265094],
    'variants|WDG09LE5|h|55': [1.891079080828886, 5.424883046483792, 38.677527020392944, -10.713964327535681, 82.05578460052038, 0.014799114340735593],
    'variants|WDG09LE5|h|75': [3.1391104916952353, 6.264811324614485, 43.07383217952626, -18.287894427954058, 112.6551814070583, 0.015409270321073762],
    'variants|WDG09LE5|c|45': [1.709040274729645, 5.844854732885502, 40.79991957858402, 7.516498456616901, 73.57078206148033, 0.020253326012126562],
}
PARAMS = {
    '_newton': True,
    'antifreeze_heater_kw': 0.0,
    'coil_airflow_exponent': 1.261375,
    'coil_conductance_kw_per_k': 0.367148,
    'coil_latent_share': 1.0,
    'coil_ua_kw_per_k': 0.681725,
    'compartment_rise_k': 0.0,
    'compressor_displacement_m3': 2.4e-05,
    'compressor_efficiency': 0.893,
    'compressor_leakage_share': 0.086,
    'compressor_leakage_speed_exponent': 0.546779,
    'compressor_shell_loss_kw_per_k': 0.0,
    'delta_t_sensor_offset_k': 0.0,
    'discharge_pressure_drop_coefficient': 502.565658,
    'discharge_sensor_offset_k': 3.0,
    'discharge_time_constant_min': 0.0,
    'efficiency_ratio_curvature': 0.3,
    'efficiency_ratio_slope': 0.057,
    'efficiency_speed_curvature': 0.0,
    'exhaust_recirculation_share': 0.0,
    'fan_dead_share': 0.0,
    'fan_power_700rpm_kw': 0.103,
    'friction_constant_kw': 0.0,
    'friction_viscous_kw': 0.0,
    'frost_heaters_kw': 0.0,
    'frost_latent_loss_share': 0.0,
    'hex_outlet_sensor_condensing_pull': 0.0,
    'hex_outlet_sensor_offset_k': -1.9,
    'high_pressure_sensor_offset_mpa': 0.0,
    'ice_conductance_loss': 0.269128,
    'inside_pipe_sensor_offset_k': 0.0,
    'inverter_loss_quadratic_per_kw': 0.0,
    'inverter_loss_share': 0.028816,
    'ipm_rise_k': 12.0,
    'ipm_rise_k_per_w': 0.03,
    'liquid_subcooling_share': 0.300916,
    'microclimate_running_share': 0.0,
    'outside_pipe_sensor_offset_k': 0.0,
    'pin_volumetric_to_rated': 0.0,
    'plate_hex_gas_zone_share': 1.0,
    'plate_hex_liquid_zone_share': 1.0,
    'plate_hex_refrigerant_flow_exponent': 0.8,
    'plate_hex_refrigerant_ua_kw_per_k': 6.410817,
    'plate_hex_water_flow_exponent': 0.7,
    'plate_hex_water_ua_kw_per_k': 7.7,
    'rated_volumetric_efficiency': 0.0,
    'refrigerant_cooled_loss_kw': 0.0,
    'reversing_valve_exchange_kw_per_k': 0.003055,
    'running_base_power_kw': 0.0,
    'speed_offset_hz': 0.0,
    'speed_scale': 1.044152,
    'startup_heat_deficit_kw': 0.0,
    'startup_time_constant_min': 15.0,
    'subcooler_bypass_cold_rise': 0.0,
    'subcooler_bypass_share': 0.0,
    'subcooler_effectiveness': 0.5,
    'subcooler_present': 0.0,
    'subcooling_rise_low_speed_share': 0.0,
    'suction_pressure_drop_k': 2.842851,
    'suction_superheat_k': 0.986735,
    'superheat_rise_low_speed_k': 0.0,
    'volumetric_efficiency_factor': 1.0,
    'volumetric_loss': 0.0,
    'water_sensor_compartment_coupling': 0.0,
    'water_sensors_offset_k': 0.0,
    'water_side_loss_kw_per_k': 0.005,
}
p = dict(PARAMS)
SETS = {"fitted": p,
        "variants": {**p, "reversing_valve_exchange_kw_per_k": 0.004, "suction_pressure_drop_k": 2.0,
                     "subcooler_bypass_share": 0.1, "subcooler_bypass_cold_rise": 0.05, "subcooler_effectiveness": 0.6,
                     "pin_volumetric_to_rated": 1.0, "compressor_leakage_speed_exponent": 0.6, "_newton": False}}
INJ = {"scroll_builtin_ratio": 2.4, "injection_pressure_factor": 1.1, "economiser_effectiveness": 0.9,
       "injection_on_below_air_c": 30.0, "injection_on_above_ratio": 1.5}
POINTS = ((25, 30.0, 15.0, 7.0, 85.0), (55, 35.0, 20.0, -7.0, 90.0), (75, 40.0, 25.0, -15.0, None))
worst = 0.0
for sname, ps in SETS.items():
    for hw in ("J", "TC", "L", "WDG09LE5"):
        q, qi = RF.for_hw(ps, hw), RF.for_hw({**ps, **INJ}, hw)
        assert q.get("scroll_compressor", 0.0) == 0 and q.get("injection_present", 0.0) == 0, hw
        for hz, ret, lpm, air, rh in POINTS:
            pt = RF.heating(q, hz, ret, lpm, air, rh)
            assert pt == RF.heating(qi, hz, ret, lpm, air, rh), (sname, hw, hz)
            got = [pt.power_kw, pt.heat_kw, pt.t_cond, pt.t_evap, pt.t_dis, pt.m]
            for a, b in zip(got, GOLDEN[f"{sname}|{hw}|h|{hz}"]):   # libm may differ in the last bits across platforms
                worst = max(worst, abs(a - b) / max(1e-9, abs(b)))
        pt = RF.cooling(q, 45, 12.0, 20.0, 30.0)
        assert pt == RF.cooling(qi, 45, 12.0, 20.0, 30.0), (sname, hw)
        for a, b in zip([pt.power_kw, pt.heat_kw, pt.t_cond, pt.t_evap, pt.t_dis, pt.m], GOLDEN[f"{sname}|{hw}|c|45"]):
            worst = max(worst, abs(a - b) / max(1e-9, abs(b)))
assert worst < 1e-9, worst
print(f"rotary path: J/TC/L as recorded (largest relative difference {worst:.1e}); scroll parameters change nothing")

# ------------------------------------------------------------------ 2. the M Series and the plain scroll
series, models = HC.load_series(), HC.load_models()
assert "M" in series and {"WXG09ME8", "WXG12ME8", "WXG16ME8", "WXG09ME5", "WXG12ME5"} <= set(models)
m = RF.for_hw(p, "M")
assert m["scroll_compressor"] == 1 and m["injection_present"] == 1 and m["_fluid"] == "R290"
assert RF.for_hw(p, "WXG16ME8")["plate_hex_area_m2"] > RF.for_hw(p, "WXG12ME8")["plate_hex_area_m2"]
noinj = {**p, "injection_on_below_air_c": -60.0}                    # injection never on
s0 = RF.for_hw(noinj, "M")
a = RF.heating(s0, 50, 35.0, 20.0, 2.0, 85.0)
b = RF.heating(RF.for_hw({**noinj, "volumetric_loss": 0.2}, "M"), 50, 35.0, 20.0, 2.0, 85.0)
assert a == b                                                         # a scroll: no clearance re-expansion
r = RF.for_hw({**noinj, "efficiency_ratio_curvature": 0.5}, "M")
pts = {br: RF.heating({**r, "scroll_builtin_ratio": br}, 50, 35.0, 20.0, 2.0, 85.0) for br in (2.0, 3.0, 6.0)}
ratio = pts[3.0].p_dis / pts[3.0].p_suc
best = min(pts, key=lambda br: abs(math.log(ratio / br)))
assert all(pts[best].power_kw <= pts[br].power_kw + 1e-9 for br in pts), (ratio, {k: v.power_kw for k, v in pts.items()})
assert RF.injection_share(s0, -20.0, 8.0) == 0.0
print(f"plain scroll: {a.heat_kw:.2f} kW heat, {a.power_kw:.2f} kW at 50 Hz, 2 °C; ratio {ratio:.2f}: least power at built-in ratio {best}")

# ------------------------------------------------------------------ 3. injection
inj = {**p, "injection_on_below_air_c": 0.0, "injection_pressure_factor": 1.0, "economiser_effectiveness": 0.8}
q = RF.for_hw(inj, "M")
assert RF.injection_share(q, 5.0, 3.0) == 0.0 and RF.injection_share(q, -5.0, 3.0) == 1.0
assert abs(RF.injection_share(q, 0.0, 3.0) - 0.5) < 1e-12
assert abs(RF.injection_share(RF.for_hw({**inj, "injection_on_above_ratio": 4.0}, "M"), 10.0, 4.0) - 0.5) < 1e-12
for air in (7.0, 3.0):                                                # injection off: the plain scroll exactly
    assert RF.heating(q, 50, 35.0, 20.0, air, 85.0) == RF.heating(s0, 50, 35.0, 20.0, air, 85.0), air
for hz, air in ((30, -5.0), (45, -10.0), (55, -15.0)):
    off, on = RF.heating(s0, hz, 40.0, 20.0, air, 85.0), RF.heating(q, hz, 40.0, 20.0, air, 85.0)
    assert on.m > off.m and on.heat_kw > off.heat_kw and on.power_kw > off.power_kw, (hz, air, off, on)
    print(f"{hz} Hz {air:+.0f} °C: heat {off.heat_kw:.2f} → {on.heat_kw:.2f} kW, power {off.power_kw:.2f} → "
          f"{on.power_kw:.2f} kW, discharge {off.t_dis:.1f} → {on.t_dis:.1f} °C, flow {off.m * 1000:.1f} → {on.m * 1000:.1f} g/s")

# the compressor alone: energy balance (condenser = evaporator + work into the gas) and the economiser's balance
RF.use_fluid("R290")
tc, te, tl, hz = 45.0, -12.0, 38.0, 60.0
q = {**q, "discharge_pressure_drop_coefficient": 0.0}                     # the injection pressure from the condensing pressure exactly
out = RF._scroll_at(q, hz, tc, te, tl, 500.0, -10.0, 3.0)
power, qe, qc, m_t, h2, pc, pe, p_inv, m_s, h_sub = out
work = power - p_inv - RF.STANDBY_KW - q["fan_power_700rpm_kw"] * (500.0 / 700.0) ** 3
loss = q["compressor_shell_loss_kw_per_k"]
assert m_t > m_s and h_sub < RF.h_l(tl)
pi = q["injection_pressure_factor"] * math.sqrt(pe * pc)
x = m_t / m_s - 1
h_inj = RF.h_v(RF.tsat(pi)) + RF._F()["cpv"] * RF.INJ_SH_K
assert abs(x * (h_inj - RF.h_l(tl)) - (RF.h_l(tl) - h_sub)) < 1e-9            # injected vapour's heat = main liquid's cooling
assert abs(x - q["economiser_effectiveness"] * (RF.h_l(tl) - RF.h_l(RF.tsat(pi))) / (h_inj - RF.h_l(tl))) < 1e-9
gap = qe + work - qc
off_ = RF._scroll_at({**s0, "discharge_pressure_drop_coefficient": 0.0}, hz, tc, te, tl, 500.0, -10.0, 3.0)
assert abs(RF.t_ph(pc, h2) - RF.t_ph(off_[5], off_[4])) < 3.0               # vapour injection: the discharge about as before
assert qc / power > off_[2] / off_[0]                                        # and a better COP at the same cycle temperatures
assert -1e-9 <= gap < 0.2 * work if loss > 0 else abs(gap) < 1e-9, (qe, work, qc)   # the shell's loss leaves the gas
x_lo = RF._scroll_at({**q, "economiser_effectiveness": 0.4}, hz, tc, te, tl, 500.0, -10.0, 3.0)
assert x_lo[3] < m_t and x_lo[1] < qe                                       # less effective economiser: less injection
# continuity of the ramp: the heat moves smoothly through the threshold
hs = [RF.heating(RF.for_hw({**inj, "injection_on_below_air_c": t}, "M"), 50, 35.0, 20.0, -3.0, 85.0).heat_kw
      for t in (-4.2, -4.0, -3.8, -3.6, -3.4, -3.2, -3.0)]
assert all(b >= a - 1e-6 for a, b in zip(hs, hs[1:])) and max(b - a for a, b in zip(hs, hs[1:])) < 0.2, hs
# the 4-way valve exchange on a scroll: bounded and consistent
k4 = RF.heating(RF.for_hw({**inj, "reversing_valve_exchange_kw_per_k": 0.004}, "M"), 60, 35.0, 20.0, -7.0, 85.0)
assert k4.heat_kw > 0 and math.isfinite(k4.power_kw)
# cooling: the warm air keeps the injection off
c = RF.cooling(RF.for_hw(inj, "M"), 45, 12.0, 20.0, 30.0)
assert c.heat_kw > 0 and c == RF.cooling(s0, 45, 12.0, 20.0, 30.0)
print("scroll + injection ok")
