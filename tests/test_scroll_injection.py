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

# ------------------------------------------------------------------ 1. J / T-CAP J / L unchanged (recorded 2026-12-09)
GOLDEN = {
    'fitted|J|h|25': [0.6823335682356954, 3.362725485513649, 32.85041554607539, 2.333304819683259, 92.44012247512617, 0.011041529765385218],
    'fitted|J|h|55': [1.8794512421743108, 4.99043054222256, 37.69037217034063, -10.879299673557087, 152.84177638199947, 0.014345275839977918],
    'fitted|J|h|75': [3.311828110324959, 5.965056113127356, 42.08659644101215, -18.398485869015, 240.80008779207571, 0.014128241946703337],
    'fitted|J|c|45': [1.5882347112855564, 5.0279320758638635, 41.257788415947154, 8.194174822364968, 108.0965285201467, 0.020161358089217714],
    'fitted|TC|h|25': [1.3081392284551003, 5.799800573396244, 34.73315106274299, 0.8681674147195854, 97.2903790854798, 0.018339799124666902],
    'fitted|TC|h|55': [3.7768850160214043, 9.07643078738362, 39.5317772898773, -12.282546602492436, 166.99841197249467, 0.024183310517839503],
    'fitted|TC|h|75': [6.983286631026458, 11.569675378308505, 43.56347275657351, -19.75090138809403, 280.0946857781183, 0.02410876183686888],
    'fitted|TC|c|45': [3.4571892739584165, 8.017125068210293, 45.76421942449211, 5.949905337442406, 134.18469384352792, 0.032305776752192955],
    'fitted|L|h|25': [0.6313300486520437, 3.5594730552427616, 33.54538152450284, 2.367027405658182, 51.601846826487325, 0.010502138019332979],
    'fitted|L|h|55': [1.6917615314959826, 5.20334359202421, 38.66332762035192, -10.910309745430569, 70.70037198827202, 0.014747993753902665],
    'fitted|L|h|75': [2.8081386407903626, 5.907383203736026, 43.062023204959154, -18.473927238496884, 97.9584305441704, 0.015325855379044084],
    'fitted|L|c|45': [1.4711592574108032, 5.78383445853769, 41.12139325817065, 7.555622076025909, 62.38721751219131, 0.02015150897997195],
    'fitted|WDG09LE5|h|25': [0.6316137612178907, 3.5794214585278, 33.56360602640983, 2.5599790370082154, 51.52040267779426, 0.010562251635931835],
    'fitted|WDG09LE5|h|55': [1.692843274942712, 5.230380742436694, 38.68273521119566, -10.709601829546086, 70.50441009286212, 0.014835775034489658],
    'fitted|WDG09LE5|h|75': [2.805743476166082, 5.931063871997761, 43.07835015350413, -18.2769638023704, 97.4428426936898, 0.015421563982389246],
    'fitted|WDG09LE5|c|45': [1.452169508863695, 5.8042133731174435, 40.38312769921916, 7.540665054463382, 61.508766886869985, 0.0201803127622862],
    'variants|J|h|25': [0.6865671252955228, 3.452869221783081, 32.776388735312295, 2.227574737350708, 95.55699044519876, 0.011369371241290074],
    'variants|J|h|55': [1.90536815869525, 5.149663138631167, 37.914058919834545, -11.027298226364287, 156.66222057028975, 0.01489131525238449],
    'variants|J|h|75': [3.309651571896936, 6.075364429636965, 42.146813557234154, -18.52014539741829, 243.46602617281275, 0.014615332596775511],
    'variants|J|c|45': [1.6313361795105112, 5.3721370772057115, 41.91220080873687, 7.952533152592798, 109.09850227537214, 0.021529840322363585],
    'variants|TC|h|25': [1.3239790714464676, 6.125439264901824, 34.679699381928536, 0.5345019428113066, 96.9163008919079, 0.01955034697636509],
    'variants|TC|h|55': [3.897331810013624, 9.585454449124873, 40.03315142450943, -12.644186246134739, 167.2001932420244, 0.025836012733331987],
    'variants|TC|h|75': [7.150481097408813, 12.08872574072831, 43.79393135697296, -20.061327015706283, 278.31227965077926, 0.025686829541473177],
    'variants|TC|c|45': [3.660848050992448, 8.776731223012353, 47.09928326922564, 5.412786787188524, 134.94553972746039, 0.03544912277128104],
    'variants|L|h|25': [0.6339609646802112, 3.566841027194277, 33.62683652050576, 2.355469107837619, 53.640537685978764, 0.010508038904913801],
    'variants|L|h|55': [1.6971165751269537, 5.264501065335754, 38.66032421017407, -10.961904363137101, 72.59077493129044, 0.014921611753434065],
    'variants|L|h|75': [2.804485373065959, 5.960414258340967, 43.09471791995017, -18.528304830509555, 99.8783331230653, 0.015515034958814134],
    'variants|L|c|45': [1.4900369310615749, 5.948027032373018, 41.40272848240578, 7.4391473825856025, 63.7679224221778, 0.020655547274459004],
    'variants|WDG09LE5|h|25': [0.6338196832213744, 3.587724254895253, 33.6165475411123, 2.5482388747610294, 53.49367354049336, 0.010571643291097894],
    'variants|WDG09LE5|h|55': [1.6978087960422512, 5.2934690716318595, 38.66527908289374, -10.759512262074276, 72.3391555059815, 0.015016501381363886],
    'variants|WDG09LE5|h|75': [2.8024581458735436, 5.986452579961021, 43.11247063270611, -18.329972293877432, 99.32392276667893, 0.015618055886291528],
    'variants|WDG09LE5|c|45': [1.47046952644177, 5.97012212479486, 40.647377746577774, 7.422961685817139, 62.864995825831095, 0.020687983222620897],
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
