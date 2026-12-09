"""The H generation (R410A): the Series H (WH-MDC07/09H3E5), H5 (MDC05H3E5), TCH (T-CAP MXC09H3E8 / MXC12H9E8) and
TCH16 (MXC16H9E8) hardware files, the R410A property file, the Model files' heishamon_codes, and that adding them
changes nothing for J, T-CAP J, L and M.

1. J / TC / L / L 09 / M / M 16 give the results recorded on dev before the H files were added (cycle-model defaults,
   the shipped hardware files).
2. The H files: valid, R410A, the displacements from the part codes, the deice line (the J's), the Series' Models.
3. R410A: saturation pressure (Arkema Forane 410A, REFPROP) and a consistent cycle: heat, power and COP of an H
   monobloc within physical bounds, the 16 kW T-CAP above the 9/12.
4. heishamon_codes: a 1-phase T-CAP H code (no table of its own) maps to its E8 Model and table; codes with a table are
   untouched (reference_tables.lookup first); a code claimed twice is a validation error."""
import importlib, math, os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
RF = importlib.import_module("wpo.cycle_model")
HC = importlib.import_module("wpo.hardware_config")
RT = importlib.import_module("wpo.reference_tables")
TABLES = importlib.import_module("wpo.reference_tables_data").TABLES
HC.register_all()
assert HC.validate() == [], HC.validate()

# ------------------------------------------------------------------ 1. the other Series unchanged (recorded on dev)
GOLDEN = {
    'J|30': [0.8932226668160296, 4.101227852580653, 34.44942446219016, -0.5735343121106095],
    'J|60': [2.0206955507079196, 4.9444921846106995, 38.83868376099957, -15.652485692937333],
    'J|c': [1.8642211746316475, 6.658377716560164, 48.562000516611505, 6.184791531072667],
    'TC|30': [1.6631188966446693, 6.7222304185834005, 36.97587220997078, -4.352306763224886],
    'TC|60': [3.9094774736671396, 8.410245008085806, 40.89626765133002, -19.68378438216609],
    'TC|c': [4.279171621830341, 10.06412065042938, 60.83026115611197, 3.2196324519013992],
    'L|30': [0.8377983086569599, 3.9452685625252037, 35.01760372153898, -0.1799379380744948],
    'L|60': [1.8389282760806738, 4.724011228765052, 39.67191431531913, -15.125104315724295],
    'L|c': [1.6480034624529787, 6.238395717507821, 47.450564323462025, 6.270512902173261],
    'WDG09LE5|30': [0.8377983086569599, 3.9452685625252037, 35.01760372153898, -0.1799379380744948],
    'WDG09LE5|60': [1.8389282760806738, 4.724011228765052, 39.67191431531913, -15.125104315724295],
    'WDG09LE5|c': [1.6480034624529787, 6.238395717507821, 47.450564323462025, 6.270512902173261],
    'M|30': [1.9477448420941323, 7.619353257413482, 39.567963164204876, -5.342720877955076],
    'M|60': [5.815703072043342, 12.00622640090173, 45.21763661847777, -23.05918499919791],
    'M|c': [5.045768923605483, 11.015399301092547, 64.91880117294008, 1.9352380473529882],
    'WXG16ME8|30': [1.9477448420941323, 7.619353257413482, 39.567963164204876, -5.342720877955076],
    'WXG16ME8|60': [5.815703072043342, 12.00622640090173, 45.21763661847777, -23.05918499919791],
    'WXG16ME8|c': [5.045768923605483, 11.015399301092547, 64.91880117294008, 1.9352380473529882],
}
p = {**RF.defaults(), "_newton": True}
worst = 0.0
for hw in ("J", "TC", "L", "WDG09LE5", "M", "WXG16ME8"):
    q = RF.for_hw(p, hw)
    for hz, ret, lpm, air, rh in ((30, 30.0, 15.0, 7.0, 85.0), (60, 35.0, 20.0, -7.0, 90.0)):
        pt = RF.heating(q, hz, ret, lpm, air, rh)
        for a, b in zip([pt.power_kw, pt.heat_kw, pt.t_cond, pt.t_evap], GOLDEN[f"{hw}|{hz}"]):
            worst = max(worst, abs(a - b) / max(1e-9, abs(b)))
    pt = RF.cooling(q, 45, 12.0, 20.0, 30.0)
    for a, b in zip([pt.power_kw, pt.heat_kw, pt.t_cond, pt.t_evap], GOLDEN[f"{hw}|c"]):
        worst = max(worst, abs(a - b) / max(1e-9, abs(b)))
assert worst < 1e-9, worst                    # libm may differ in the last bits across platforms
print(f"J/TC/L/M as recorded before the H files (largest relative difference {worst:.1e})")

# ------------------------------------------------------------------ 2. the H files
series, models = HC.load_series(), HC.load_models()
want = {"H": ["MDC07H3E5", "MDC09H3E5"], "H5": ["MDC05H3E5"], "TCH": ["MXC09H3E8", "MXC12H9E8"], "TCH16": ["MXC16H9E8"]}
disp = {"H": 24.0e-6, "H5": 13.2e-6, "TCH": 42.0e-6, "TCH16": 65.0e-6}
for sid, codes in want.items():
    s = series[sid]
    assert s["models"] == codes and HC.value(s["refrigerant"]) == "R410A", sid
    for code in codes:
        assert models[code]["series"] == sid and code in TABLES, code     # each H Model has its service-manual table
        q = RF.for_hw(p, code)
        assert q["_fluid"] == "R410A" and abs(q["compressor_displacement_m3"] - disp[sid]) < 1e-12, code
    d = s["deice"]
    assert HC.value(d["pipe_line_c"]) == HC.value(series["J"].get("deice", d)["pipe_line_c"]) == [[-20, -26], [5, -6]], sid
    assert HC.value(d["min_heating_min"]) == 35 and HC.value(d["pipe_below_min"]) == 3, sid
    assert HC.value(d["auto_force_after_h"]) is None and d["auto_force_after_h"].get("note"), sid
assert RF.for_hw(p, "MXC09H3E8").get("subcooler_present") == 1 and not RF.for_hw(p, "MDC07H3E5").get("subcooler_present")
assert RF.for_hw(p, "MXC16H9E8")["plate_hex_area_m2"] > RF.for_hw(p, "MXC12H9E8")["plate_hex_area_m2"]
assert RF.for_hw(p, "MDC09H3E5")["coil_airflow_520rpm_m3_per_s"] != RF.for_hw(p, "MDC07H3E5")["coil_airflow_520rpm_m3_per_s"]
fm = HC.FittedModel()
assert fm.ok and fm.for_model("MDC07H3E5") is None      # not in the shipped fitted model yet: the reference tables
print("H files ok")

# ------------------------------------------------------------------ 3. R410A
RF.use_fluid("R410A")
for t, mpa in ((0.0, 0.801), (40.0, 2.426)):
    assert abs(RF.psat(t) / mpa - 1) < 1e-3, (t, RF.psat(t))
assert abs(RF.h_l(0.0) - 200.0) < 0.2 and RF.h_v(20.0) - RF.h_l(20.0) > 150.0
for t in range(-40, 61, 10):                                # monotone saturation, inverse consistent
    assert abs(RF.tsat(RF.psat(t)) - t) < 0.05, t
RF.use_fluid("R32")
q7 = RF.for_hw(p, "MDC07H3E5")
a = RF.heating(q7, 40, 30.0, 20.0, 7.0, 85.0)
b = RF.heating(q7, 60, 30.0, 20.0, 7.0, 85.0)
assert 2.0 < a.heat_kw / a.power_kw < 8.0 and b.heat_kw > a.heat_kw and b.power_kw > a.power_kw, (a, b)
carnot = (a.t_cond + 273.15) / (a.t_cond - a.t_evap)
assert a.heat_kw / a.power_kw < carnot, (a, carnot)
r32 = RF.heating(RF.for_hw(p, "MDC07J3E5"), 40, 30.0, 20.0, 7.0, 85.0)  # same displacement, R32: more heat per stroke
assert r32.heat_kw > a.heat_kw, (r32.heat_kw, a.heat_kw)
t9, t16 = (RF.heating(RF.for_hw(p, c), 40, 30.0, 25.0, 7.0, 85.0) for c in ("MXC09H3E8", "MXC16H9E8"))
assert t16.heat_kw > t9.heat_kw > a.heat_kw, (t16.heat_kw, t9.heat_kw, a.heat_kw)
print(f"R410A ok: MDC07H3E5 40 Hz A7: {a.heat_kw:.2f} kW heat, COP {a.heat_kw / a.power_kw:.2f} (Carnot {carnot:.1f}); "
      f"MDC07J3E5 (R32) {r32.heat_kw:.2f} kW")

# ------------------------------------------------------------------ 4. heishamon_codes
assert RT.lookup("WH-MXC09H3E5") is None and RT.lookup("WH-MDC07H3E5") == "MDC07H3E5"
assert HC.model_for_report("WH-MXC09H3E5", models) == "MXC09H3E8"
assert HC.model_for_report("Monoblock WH-MXC12H6E5", models) == "MXC12H9E8"
assert HC.model_for_report("WH-WXG09ME8", models) is None and HC.model_for_report("", models) is None
assert HC.model_for_report(None, models) is None
assert HC.value(models["MXC09H3E8"]["reference_table"]) in TABLES
tmp = tempfile.mkdtemp()
try:
    shutil.copytree(HC.DIR, os.path.join(tmp, "hw"))
    path = os.path.join(tmp, "hw", "models", "MXC16H9E8.yaml")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace('value: ["MXC16H9E8"]', 'value: ["MXC16H9E8", "MXC09H3E5"]'))
    errs = HC.validate(os.path.join(tmp, "hw"))
    assert any("MXC09H3E5 is also claimed" in e for e in errs), errs
finally:
    shutil.rmtree(tmp)
print("heishamon_codes ok")
