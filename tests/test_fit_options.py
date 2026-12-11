"""The refrigerant fit's setup travels in FitOptions (no module state): two fits with different options do not affect
each other or the defaults, the per-row seam (row_residuals) replaces only the rows' part, and the solver choice rides
with the parameters (p["_newton"])."""
import importlib, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # stand-in HA, the package as "wpo"
sys.path.insert(0, os.path.dirname(HERE))   # the repository: the model build's cycle fit (tools/modelbuild)
FIT = importlib.import_module("tools.modelbuild.cycle_fit")
RF = FIT.RF                                    # the cycle model as the build loads it
HY = importlib.import_module("tools.modelbuild.oem_pump")   # the legacy fits' pump

truth = RF.defaults()
rnd = random.Random(5)
rows = []
for i in range(12):
    hz, ta, ret, lpm = rnd.uniform(20, 50), rnd.uniform(-4, 10), rnd.uniform(26, 36), rnd.uniform(11, 18)
    pt = RF.heating(truth, hz, ret, lpm, ta, 85.0)
    rows.append({"ts": 1.75e9 + i * 3600, "f": hz, "inlet": ret, "lpm": lpm, "out": ta, "rh": 85.0, "flow": pt.outlet,
                 "pel": pt.power_kw + HY.pump_kw(lpm) + 0.02, "q": pt.heat_kw * 1.03})
for i in range(3):
    pt = RF.cooling(truth, 30.0, 18.0, 14.0, 28.0, None)
    rows.append({"ts": 1.76e9 + i * 3600, "mode": "cool", "f": 30.0, "inlet": 18.0, "lpm": 14.0, "out": 28.0, "flow": pt.outlet,
                 "pel": pt.power_kw + HY.pump_kw(14.0), "q": pt.heat_kw, "php": (pt.p_dis - RF.G) * 1000.0 + 30.0})

base = FIT.residual_vector(truth, rows)
meas = FIT.residual_vector(truth, rows, FIT.FitOptions(q_sigma_meas=True))
cool = FIT.residual_vector(truth, rows, FIT.FitOptions(cool_sensors=True))
assert meas != base and cool != base                       # the options act
assert FIT.residual_vector(truth, rows) == base            # ... and leave nothing behind
assert not hasattr(RF, "Q_SIGMA_MEAS") and not hasattr(RF, "COOL_SENSORS") and not hasattr(FIT, "UNPIN")
assert "_q_sigma_meas" not in truth and "_cool_sensors" not in truth

# the seam: a caller's per-row part replaces only the rows; tables, priors and bands stay the fit's own
marker = lambda p, rr, o: [7.0] * len(rr)
seam = FIT.residual_vector(truth, rows, FIT.FitOptions(row_residuals=marker))
assert seam.count(7.0) == len(rows) and len(seam) == len(rows) + len(RF.PRIORS)
assert seam[len(rows):] == base[-len(RF.PRIORS):]

# the per-row part sees the options it was given (e.g. the build's own residuals reading opts.group)
seen = []
FIT.residual_vector(truth, rows[:2], FIT.FitOptions(group=lambda r: "x", row_residuals=lambda p, rr, o: seen.append(o.group({})) or []))
assert seen == ["x"]

# Unit heat factors: one per group, measured heat = model heat × factor; the mean ln(factor) anchored at 0, no prior each
grp = FIT.FitOptions(group=lambda r: "a" if r["ts"] % 2 == 0 else "b")
for i, r in enumerate(rows):
    r["ts"] = float(i)
spec = FIT.make_spec(rows, grp)
assert spec[FIT.FACTOR_KEY + "a"][:3] == (1.0, 0.7, 1.3) and FIT.FACTOR_KEY + "b" in spec
pf = dict(truth, **{FIT.FACTOR_KEY + "a": 1.1, FIT.FACTOR_KEY + "b": 1 / 1.1})
assert abs(grp.factor(pf, rows[0]) - 1.1) < 1e-12 and abs(grp.factor(pf, rows[1]) - 1 / 1.1) < 1e-12
assert abs(FIT.residual_vector(pf, rows, grp)[-1]) < 1e-9                  # mean ln = 0: the anchor costs nothing
assert abs(FIT.residual_vector(dict(pf, **{FIT.FACTOR_KEY + "b": 1.1}), rows, grp)[-1] - 0.0953 / FIT.ANCHOR_SD) < 0.01
# the heat on a row with factor 1.1 is 1.1 × the model's
pt = RF.heating(truth, rows[0]["f"], rows[0]["inlet"], rows[0]["lpm"], rows[0]["out"], rows[0].get("rh"), rows[0].get("fan"))
sc = FIT.score(pf, [dict(rows[0], q=pt.heat_kw * 1.1)], grp)
assert abs(sc["heat_bias"]) < 1e-9, sc
print("unit heat factors in the fit ok")

# a fit with freed parameters does not change the default spec
spec0 = FIT.make_spec(rows)
FIT.fit(rows, truth, iters=1, opts=FIT.FitOptions(unpin={"compressor_efficiency": (0.4, 0.98)}, group=lambda r: "u1"))
assert FIT.make_spec(rows) == spec0

# the solver choice travels with the parameters
a = RF.heating(truth, 45, 30.0, 15.0, 2.0, 85.0)
b = RF.heating({**truth, "_newton": True}, 45, 30.0, 15.0, 2.0, 85.0)
assert a.heat_kw != b.heat_kw and RF.heating(truth, 45, 30.0, 15.0, 2.0, 85.0).heat_kw == a.heat_kw

# a hardware type registered with its plate area: the plate exchanger from one coefficient × the area
RF.register_hardware("TEST", {"plate_hex_area_m2": 1.5})
q = RF.for_hw({**truth, "plate_hex_ua_per_area_kw_per_k_m2": 4.0}, "TEST")
assert abs(q["plate_hex_water_ua_kw_per_k"] - 6.0) < 1e-12 and RF.for_hw(truth, "TEST")["plate_hex_water_ua_kw_per_k"] == truth["plate_hex_water_ua_kw_per_k"]
RF.register_hardware("TEST", {"plate_hex_area_m2": 2.0})            # re-registering refreshes the cached view
assert abs(RF.for_hw({**truth, "plate_hex_ua_per_area_kw_per_k_m2": 4.0}, "TEST")["plate_hex_water_ua_kw_per_k"] - 8.0) < 1e-12
RF.HARDWARE.pop("TEST"); RF._HWC.clear()
print("fit options ok (no module state; per-row seam; solver and plate area travel with the parameters / hardware)")
