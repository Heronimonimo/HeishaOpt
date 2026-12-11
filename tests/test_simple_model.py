"""The Simple model (simple_model.py, ADR-0008): the study simple_v9d reproduced (reference values of round SVA14 (job ramp3) from
tools/modelbuild/studies/simple_v9d.power with sc_mode ret and nofrost), the cycle_model-shaped calls, the parameter
file and its checks, the choice per Model (J: Simple; other Series and simple=False: the Cycle model), and the unit
map built on it (the current limit ends a column)."""
import copy, importlib, math, os, sys, types
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
SM = importlib.import_module("wpo.simple_model")
UMOD = importlib.import_module("wpo.unit_model")
HC = importlib.import_module("wpo.hardware_config")
U = importlib.import_module("wpo.unitmap")
FL = importlib.import_module("wpo.frequency_limits")
MH = importlib.import_module("wpo.measured_history")

FM = HC.FittedModel()
assert FM.simple_problems == [], FM.simple_problems
close = lambda a, b, tol=2e-5: abs(a - b) <= tol * max(1.0, abs(b))

# ---- the choice per Model
sid, spec = FM.for_model("MDC05J3E5")
assert sid == "J" and spec["kind"] == "simple" and spec["version"].startswith("simple SVA14/")
assert spec["params"]["_kind"] == "simple" and spec["params"]["fan_scale"] == 1.0
assert FM.for_model("MDC07J3E5")[1]["params"]["fan_scale"] == FM.for_model("MDC09J3E5")[1]["params"]["fan_scale"] < 1.0
assert FM.for_model("MDC05J3E5", simple=False)[1]["kind"] == "cycle"              # the switch back to the Cycle model
assert FM.for_model("WDG05LE5")[1]["kind"] == "cycle" and FM.for_model("MDC07H3E5")[1]["kind"] == "cycle"
assert FM.for_model(None) is None and not FM.simple_covers("WDG05LE5")
p5, p9 = spec["params"], FM.for_model("MDC09J3E5")[1]["params"]
assert p5["_p_limit_kw"] == 2.484 and p9["_p_limit_kw"] == 3.387

# ---- the study reproduced: (q, air, outlet, rh, return, Hz or None) -> (electricity, Hz / heat, Te)
REF = {
    "MDC05J3E5": [((4.0, 7.0, 35.0, 0.85, 30.0, None), (0.812788, 27.834184, -0.625701)),
                  ((3.0, -7.0, 45.0, 0.87, 40.0, 30.0), (1.020304, 2.855157, -12.582972)),
                  ((6.0, 2.0, 55.0, 0.84, 49.0, None), (2.309273, 52.285287, -5.940656))],
    "MDC09J3E5": [((4.0, 7.0, 35.0, 0.85, 30.0, None), (0.815020, 28.193580, -1.042450)),
                  ((3.0, -7.0, 45.0, 0.87, 40.0, 30.0), (1.013039, 2.829197, -12.887480)),
                  ((6.0, 2.0, 55.0, 0.84, 49.0, None), (2.328234, 52.903666, -6.390410))]}
for code, rows in REF.items():
    p = FM.for_model(code)[1]["params"]
    for (q, ta, tw, rh, tret, hz), (e, x, te) in rows:
        got = SM.solve(p, q, ta, tw, rh, hz=hz, t_ret=tret)
        assert close(got[0], e) and close(got[1] if hz is None else got[2], x) and close(got[3], te), (code, got)

# ---- the defrosts on average (the fit's frost term): in heating() by default, off with _frost False (clean coil)
e_clean = SM.solve(p5, 4.0, -2.0, 35.0, 0.95, t_ret=30.0)[0]
e_frost = SM.solve(p5, 4.0, -2.0, 35.0, 0.95, t_ret=30.0, frost=True)[0]
assert e_frost > e_clean * 1.01
assert SM.solve(p5, 4.0, 10.0, 35.0, 0.95, t_ret=30.0, frost=True)[0] == SM.solve(p5, 4.0, 10.0, 35.0, 0.95, t_ret=30.0)[0]
cold = SM.heating(p5, 30.0, 30.0, 14.0, -2.0, 95.0)
clean = SM.heating({**p5, "_frost": False}, 30.0, 30.0, 14.0, -2.0, 95.0)
assert clean == SM.heating({**p5, "d": 0.0}, 30.0, 30.0, 14.0, -2.0, 95.0)
assert cold.power_kw > clean.power_kw * 1.01 and abs(cold.heat_kw - clean.heat_kw) < 1e-9   # electricity only
mild = SM.heating(p5, 30.0, 30.0, 14.0, 10.0, 80.0)
assert mild == SM.heating({**p5, "_frost": False}, 30.0, 30.0, 14.0, 10.0, 80.0)          # no frost at 10 C
# the frost onset (fw): no jump where the coil surface crosses 0 C. Air in 0.25 K steps at a high load in humid air
# (the unit-map check of 11 Dec 2026: without fw +67 % to 0 within 0.5 K)
assert p5["fw"] == 3.0
sur = [SM.heating(p5, 52.0, 23.0, 14.45, a / 4, 98.0).power_kw / SM.heating({**p5, "_frost": False}, 52.0, 23.0, 14.45, a / 4, 98.0).power_kw
       for a in range(0, 33)]
assert max(abs(b - a) for a, b in zip(sur, sur[1:])) < 0.04, sur        # < 4 points of surcharge per 0.25 K
assert sur[0] > 1.1 and sur[-1] < 1.001                                  # frost at 0 C, none at 8 C
jump = [SM.heating({**p5, "fw": 0.0}, 52.0, 23.0, 14.45, a / 4, 98.0).power_kw for a in range(0, 33)]
assert max(abs(b / a - 1) for a, b in zip(jump, jump[1:])) > 0.2           # fw 0: the old jump

# ---- the cycle_model-shaped calls: heating at a frequency, the frequency for a heat (round trip), through unit_model
pt = UMOD.heating(p5, 30.0, 30.0, 14.0, 5.0, 85.0)
assert 3.5 < pt.heat_kw < 4.5 and 0.7 < pt.power_kw < 1.0 and close(pt.outlet, 30.0 + pt.heat_kw / (14.0 * SM.RF.CW))
hz = UMOD.hz_for_heat(p5, pt.heat_kw, 30.0, 14.0, 5.0, 85.0, hi=100.0)
assert abs(hz - 30.0) < 0.1, hz
assert UMOD.hz_for_heat(p5, 40.0, 30.0, 14.0, 5.0, 85.0, hi=100.0) is None
assert SM.heating(p5, 30.0, 30.0, 14.0, 5.0, None) == SM.heating(p5, 30.0, 30.0, 14.0, 5.0, 85.0)   # rh None: 85 %
qs = [SM.heating(p5, f, 30.0, 14.0, 5.0, 85.0).heat_kw for f in (19.5, 30, 45, 60, 68.5)]
assert all(b > a for a, b in zip(qs, qs[1:])), qs                     # heat rises with the frequency
assert SM.heating(p5, 30.0, 30.0, 14.0, -10.0, 80.0).heat_kw < pt.heat_kw  # and falls with colder air

# ---- the unit map on the Simple model: usable, columns end at the current limit
model, series = FM.models["MDC05J3E5"], FM.series["J"]
limits = FL.resolve(model.get("frequency_limits"), series.get("frequency_limits"), None, series["frequency_grid_outdoor_c"],
                    model_steps=FL.file_steps(model.get("frequency_max_steps")))
lo, hi = U.hz_range(limits)
d = U.build(dict(p5), 12.0, 1.0, lo, hi, pump_kw=MH.pump_kw)
assert U.usable(d) and d["unsolved"] < d["solves"] // 4, (d["unsolved"], d["solves"])
pk = MH.pump_kw(12.0)
assert max(pt_[2] - pk for layer in d["cols"] for row in layer for col in row for pt_ in col) <= 2.484 + 1e-6
cold_hot = d["cols"][0][d["air"].index(-20)][d["ret"].index(52)]
assert cold_hot[-1][0] < hi, cold_hot[-1]          # -20 C, 52 C return: the current limit stops below the top frequency
mild = d["cols"][0][d["air"].index(10)][d["ret"].index(28)]
assert mild[-1][0] == round(hi, 2), mild[-1]       # mild: up to the top of the grid

# ---- the file's checks
doc = HC.load_simple_model()
assert SM.validate(doc, FM.models) == []
bad = copy.deepcopy(doc); bad["parameters"]["cv"]["source"] = " "
assert any("cv: no source" in x for x in SM.validate(bad, FM.models))
bad = copy.deepcopy(doc); del bad["parameters"]["g"]
assert any("parameter g" in x for x in SM.validate(bad, FM.models))
bad = copy.deepcopy(doc); bad["parameters"]["zz"] = {"value": 1.0, "source": "x"}
assert any("unknown parameter zz" in x for x in SM.validate(bad, FM.models))
bad = copy.deepcopy(doc); bad["models"]["XYZ"] = {"fan_scale": {"value": 1.0, "source": "x"}}
assert any("model XYZ" in x for x in SM.validate(bad, FM.models))
bad = copy.deepcopy(doc); bad["header"]["format"] = 2
assert any("format" in x for x in SM.validate(bad, FM.models))
for k, v in doc["parameters"].items():
    assert isinstance(v["value"], (int, float)) and math.isfinite(v["value"]) and v["source"].strip(), k
print("simple model ok")
