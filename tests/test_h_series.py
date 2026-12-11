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
    'J|30': [0.8947775342382626, 4.102987487825786, 34.44966339691493, -0.5751573117417672],
    'J|60': [2.0232188731606766, 4.946021313031068, 38.83770579341975, -15.652637005029412],
    'J|c': [1.8563222970771294, 6.661816253466388, 48.55658043560494, 6.182026136103897],
    'TC|30': [1.6672236092271897, 6.726094539575548, 36.975765451946664, -4.354020575423801],
    'TC|60': [3.913960572363798, 8.413758682601083, 40.8945301665087, -19.683478949832256],
    'TC|c': [4.1829848495868704, 10.085523126913301, 60.69635640610783, 3.20263486972202],
    'L|30': [0.8514441202961487, 3.9525720765559846, 35.01447539616658, -0.17562125131535344],
    'L|60': [1.8745200662079682, 4.745806578078104, 39.66622307952535, -15.11258767478002],
    'L|c': [1.6921047812856522, 6.229474766683358, 47.511086910930196, 6.277675381523559],
    'WDG09LE5|30': [0.8514441202961487, 3.9525720765559846, 35.01447539616658, -0.17562125131535344],
    'WDG09LE5|60': [1.8745200662079682, 4.745806578078104, 39.66622307952535, -15.11258767478002],
    'WDG09LE5|c': [1.6921047812856522, 6.229474766683358, 47.511086910930196, 6.277675381523559],
    'M|30': [2.031762400305525, 7.690092725526707, 39.577992960451716, -5.344454860060119],
    'M|60': [6.30395156305152, 12.411561349427354, 45.22832101243566, -22.997847009771327],
    'M|c': [5.103888926686859, 11.013959097681656, 65.0328271522259, 1.937178127506799],
    'WXG16ME8|30': [2.031762400305525, 7.690092725526707, 39.577992960451716, -5.344454860060119],
    'WXG16ME8|60': [6.30395156305152, 12.411561349427354, 45.22832101243566, -22.997847009771327],
    'WXG16ME8|c': [5.103888926686859, 11.013959097681656, 65.0328271522259, 1.937178127506799],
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
assert fm.ok and fm.for_model("MDC07H3E5")[0] == "H"   # Silver: the table fit (round HT3) ships in the fitted model
assert fm.doc.get("table_series") and set(fm.doc["table_series"]) <= set(fm.doc["series"])
assert fm.for_model("MXC09H3E8")[1]["params"]["discharge_pressure_drop_coefficient"] != fm.for_model("MDC07J3E5", simple=False)[1]["params"]["discharge_pressure_drop_coefficient"]   # own k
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
