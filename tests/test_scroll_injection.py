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
    'fitted|J|h|25': [0.6909197671609374, 3.3700669020511103, 32.849044589806795, 2.334562609492286, 93.78702106287896, 0.011034934801337978],
    'fitted|J|h|55': [1.9101817861176023, 5.021658876107037, 37.69065791818698, -10.880831530490516, 155.17562823105953, 0.014348987684963642],
    'fitted|J|h|75': [3.3761879838598157, 6.046816842601274, 42.09636511607024, -18.41709096194221, 233.17300745692987, 0.01420620833056052],
    'fitted|J|c|45': [1.5943125587350189, 5.033819108436663, 41.27788749268165, 8.190011610953107, 108.39082365902865, 0.020182100930128292],
    'fitted|TC|h|25': [1.3321549797967225, 5.8094544600398645, 34.719509596832964, 0.8837219837630049, 99.35593414924972, 0.018281814728625032],
    'fitted|TC|h|55': [3.8594833393714674, 9.14910051190672, 39.52524490166248, -12.27620178894702, 169.98483690086925, 0.024148456698731304],
    'fitted|TC|h|75': [7.144728574669689, 11.759134370670616, 43.582549398029045, -19.777805391842342, 260.5694127179712, 0.024248299968852572],
    'fitted|TC|c|45': [3.3836011371610923, 8.06799125888083, 45.73607352317466, 5.913809193539216, 130.83038880151463, 0.03250484146646155],
    'fitted|L|h|25': [0.678611458148063, 3.571915865972756, 33.510517730357925, 2.4068889529831874, 56.02380535391935, 0.010385946209151497],
    'fitted|L|h|55': [1.8763427121966603, 5.335589196302519, 38.6227478163038, -10.867188386250241, 79.82721214413345, 0.014561684142069974],
    'fitted|L|h|75': [3.1381521545239783, 6.186981326852429, 43.03231458912133, -18.436171989591386, 110.79506553254096, 0.015148117931692894],
    'fitted|L|c|45': [1.6919798025363493, 5.678095920425411, 41.28844629593257, 7.629926592529277, 72.271351866343, 0.01978251765556258],
    'fitted|WDG09LE5|h|25': [0.6794511774364188, 3.591716944071151, 33.52805192583541, 2.5980833062585065, 55.97478580132971, 0.010443816892799279],
    'fitted|WDG09LE5|h|55': [1.8788566624160057, 5.363140835928908, 38.64145300153964, -10.66854373010207, 79.66628014578366, 0.014646313484634051],
    'fitted|WDG09LE5|h|75': [3.137091339626877, 6.211299836722352, 43.048188646815674, -18.241021111520116, 110.27844500165362, 0.015241215793226839],
    'fitted|WDG09LE5|c|45': [1.6808253084940898, 5.694723684991928, 40.544567723205425, 7.617592636710317, 71.77033321322284, 0.01979823824904125],
    'variants|J|h|25': [0.6969142835860259, 3.46189475040845, 32.777641833230355, 2.228355240810756, 97.25349356155452, 0.01136276671400671],
    'variants|J|h|55': [1.9422943219412172, 5.188030283281709, 37.9139195698637, -11.02943666081358, 159.37406502291753, 0.014900039308873575],
    'variants|J|h|75': [3.390129908072072, 6.17883494410672, 42.16065756977866, -18.544239933102784, 235.54543817185228, 0.014715201270015169],
    'variants|J|c|45': [1.636482253225076, 5.380668459103382, 41.93535740518568, 7.946463421191435, 109.28952088847176, 0.021561043093978834],
    'variants|TC|h|25': [1.351845689845264, 6.144995616881829, 34.64109171098896, 0.5429652453613758, 99.13316555926896, 0.019515301819208252],
    'variants|TC|h|55': [3.9935717701649573, 9.678782377725057, 40.04817618694635, -12.6412848108931, 170.33392655450518, 0.025834122482330867],
    'variants|TC|h|75': [7.356962188916804, 12.337814795235078, 43.811825384388065, -20.098618775036538, 260.2111545441132, 0.025892515434350342],
    'variants|TC|c|45': [3.5500089345602013, 8.832275250841752, 47.027223583311894, 5.373373498413342, 130.57996908291037, 0.0356641468626609],
    'variants|L|h|25': [0.6828723987259421, 3.575554716761023, 33.668174055510924, 2.4000698305166117, 58.37538840488796, 0.010376386588778532],
    'variants|L|h|55': [1.8880114987131842, 5.395428728024638, 38.647121009061635, -10.913688658188317, 82.2265268002227, 0.014709582362237395],
    'variants|L|h|75': [3.13978412290662, 6.238151491309357, 43.0598508824396, -18.484054234852977, 113.21693531898225, 0.015309177164952226],
    'variants|L|c|45': [1.7200096024383817, 5.82649693105464, 41.55911161555116, 7.524633531599658, 74.06623061550559, 0.02023402120024555],
    'variants|WDG09LE5|h|25': [0.6833089789863613, 3.5962463107785143, 33.65131256176385, 2.5908927373926454, 58.26200107485578, 0.01043740577408433],
    'variants|WDG09LE5|h|55': [1.8910731894814627, 5.424892499018562, 38.677240768640196, -10.71390938202538, 82.0552092645362, 0.014799202477200735],
    'variants|WDG09LE5|h|75': [3.139303339929264, 6.264919051540746, 43.07701334689716, -18.287841364471696, 112.66260038849686, 0.015409171169142475],
    'variants|WDG09LE5|c|45': [1.7089272383838836, 5.8440760368745845, 40.79866441483996, 7.511612253748979, 73.56897879451637, 0.02025096091951323],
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
