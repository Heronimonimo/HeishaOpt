"""The heat pump's numbers from one source (unitmap.py, step 7 option B): the fitted Cycle model × the Unit heat factor
solved on a grid (build time measured here, on CI), the lookups (heat at a frequency, the frequency and electricity for a
heat, the COP, the minimum and maximum output from the Model's frequency limits), the table and default fallbacks."""
import importlib, os, sys, time
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
import types
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
U = importlib.import_module("wpo.unitmap")
RF = importlib.import_module("wpo.cycle_model")
HC = importlib.import_module("wpo.hardware_config")
FL = importlib.import_module("wpo.frequency_limits")
MH = importlib.import_module("wpo.measured_history")
RT = importlib.import_module("wpo.reference_tables")

FM = HC.FittedModel()
sid, spec = FM.for_model("MDC05J3E5", simple=False)   # the Cycle model (the Simple model: test_simple_model.py)
p = {**RF.defaults(), **spec["params"], "_newton": bool(spec.get("newton", True))}
model, series = FM.models["MDC05J3E5"], FM.series["J"]
limits = FL.resolve(model.get("frequency_limits"), series.get("frequency_limits"), None, series["frequency_grid_outdoor_c"])
lo, hi = U.hz_range(limits)
assert (lo, hi) == (19.5, 68.5), (lo, hi)

# ---- build time: one cycle solve, then the grid (CI timing; the HA box is slower: sized for <= ~30 s there)
t0 = time.perf_counter()
for k in range(20):
    RF.heating(p, 30.0 + k, 30.0, 12.0, 2.0, 85.0)
per = (time.perf_counter() - t0) / 20
d = U.build(p, 12.0, 1.0, lo, hi, pump_kw=MH.pump_kw)
print(f"unit map: one solve {per * 1000:.1f} ms; grid {d['solves']} solves in {d['build_s']} s, {d['unsolved']} left out")
assert U.usable(d), d["cols"]
u = U.FittedUnit(d, limits, "test")

# ---- lookups agree with the cycle model itself at grid points and between them
for hz, air, flow in ((30.0, 2.0, 35.0), (45.0, -7.0, 40.0), (25.0, 8.0, 30.0)):
    ret = flow - 3.0
    for _ in range(30):
        pt = RF.heating(p, hz, ret, 12.0, air, 85.0)
        ret = flow - pt.heat_kw / (U.CW * 12.0)
    q = u.heat(hz, air, flow)
    assert abs(q - pt.heat_kw) / pt.heat_kw < 0.04, (hz, air, flow, q, pt.heat_kw)
    hz2, e = u.by_heat(q, air, flow)
    assert abs(hz2 - hz) < 1.5 and abs(e - (pt.power_kw + MH.pump_kw(12.0))) / e < 0.05, (hz2, hz, e, pt.power_kw)
# the outdoor humidity: the grid's layers (70 and 100 % RH) follow the cycle model at the minimum frequency, where the
# unit runs most (one 85 % layer was 2 % low on the user's unit at ~94 % RH, 9 Dec); without one: RH_DEFAULT
assert d["rh"] == list(U.GRID_RH) and d["solves"] == len(U.GRID_RH) * len(U.GRID_AIR) * len(U.GRID_RET) * U.GRID_HZ_N
for rh in (95.0, 75.0):
    ret = 32.0
    for _ in range(30):
        pt = RF.heating(p, 19.5, ret, 12.0, 0.0, rh)
        ret = 35.0 - pt.heat_kw / (U.CW * 12.0)
    q = u.heat(19.5, 0.0, 35.0, rh)
    assert abs(q - pt.heat_kw) / pt.heat_kw < 0.01, (rh, q, pt.heat_kw)
    hz2, e = u.by_heat(pt.heat_kw, 0.0, 35.0, rh)
    assert abs(hz2 - 19.5) < 0.3 and abs(e - (pt.power_kw + MH.pump_kw(12.0))) / e < 0.01, (rh, hz2, e, pt.power_kw)
assert u.heat(25.0, 2.0, 35.0, 95.0) != u.heat(25.0, 2.0, 35.0, 75.0)
assert u.heat(25.0, 2.0, 35.0) == u.heat(25.0, 2.0, 35.0, U.RH_DEFAULT)
assert u.qmin(2.0, 35.0, None, 95.0) == u.heat(19.5, 2.0, 35.0, 95.0)
# a grid stored before the humidity layers (one "rh" number) is rebuilt, not read
assert not U.usable({**d, "rh": 85.0, "cols": d["cols"][0]})
# monotone: more heat needs more Hz; colder needs more Hz for the same heat; COP falls with the outlet
assert u.hz_for(4.0, 2.0, 35.0) > u.hz_for(3.0, 2.0, 35.0) and u.hz_for(3.0, -5.0, 35.0) > u.hz_for(3.0, 5.0, 35.0)
assert u.cop(3.0, 2.0, 30.0) > u.cop(3.0, 2.0, 40.0) > u.cop(3.0, 2.0, 50.0) > 1.0
# minimum / maximum output: the Model's minimum frequency and the limit at the reading
assert abs(u.qmin(2.0, 35.0) - u.heat(19.5, 2.0, 35.0)) < 1e-9
assert abs(u.qmax(5.0, 35.0) - u.heat(33.5, 5.0, 35.0)) < 1e-9                     # the J 05, reading 3..7: 33.5 Hz
assert abs(u.qmax(2.0, 35.0) - u.heat(46.5, 2.0, 35.0)) < 1e-9                     # reading -2..2: 46.5 Hz
assert u.qmax(5.0, 35.0, reading=-8.0) > u.qmax(5.0, 35.0)                          # the alternative sensor: more (58.5 Hz)
# the Unit heat factor scales the heat, not the electricity
d2 = U.build(p, 12.0, 1.1, lo, hi, airs=(0.0, 5.0), rets=(30.0, 40.0), n_hz=4, pump_kw=MH.pump_kw)
d1 = U.build(p, 12.0, 1.0, lo, hi, airs=(0.0, 5.0), rets=(30.0, 40.0), n_hz=4, pump_kw=MH.pump_kw)
assert all(abs(a[1] - 1.1 * b[1]) < 1e-3 and a[2] == b[2] for l2, l1 in zip(d2["cols"], d1["cols"])
           for r2, r1 in zip(l2, l1) for c2, c1 in zip(r2, r1) for a, b in zip(c2, c1))
# stored and restored: the same numbers
import json
u2 = U.FittedUnit(json.loads(json.dumps(d)), limits)
assert u2.heat(33.0, 1.0, 36.0) == u.heat(33.0, 1.0, 36.0)
import copy
assert copy.deepcopy(u) is u                                                        # shared, read-only

# ---- the fallbacks
tab = RT.TABLES[RT.lookup("WH-MDC05J3E5")]
t = U.TableUnit(tab, limits)
assert t.source == "table" and abs(t.heat(46.5, 2.0, 35.0) - (RT.capacity_kw(tab, 2.0, 35.0) or 0)) < 1e-6   # the table capacity at the limit (46.5 Hz)
assert t.cop(3.0, 2.0, 35.0) > t.cop(3.0, 2.0, 45.0) > 1.0
assert abs(t.hz_for(t.heat(30.0, 2.0, 35.0), 2.0, 35.0) - 30.0) < 1e-6
df = U.defaults()
assert df.source == "defaults" and abs(df.heat(30.0, 0.0) - 30 * 0.14) < 1e-9 and df.qmin(0.0) == 1.2
assert abs(df.qmax(0.0) - 5.0) < 1e-9 and 1.0 <= df.cop(3.0, 2.0, 35.0) <= 8.0
# ---- the Unit frequency factor (a drift diagnostic only): measured Hz ÷ the model's Hz at the measured electricity
rows = []
for k in range(8 * 288):                                   # 8 days of steady 5-minute rows
    hz_m, air, ret = 25.0 + 10 * ((k // 12) % 3), 2.0 + (k % 7), 30.0
    e = sum(w * U._interp(h, ee, hz_m) for (h, _q, ee), w in u._corners(air, ret) if w)
    rows.append({"ts": 1_000_000.0 + k * 300, "hz": 1.05 * hz_m, "hp_out": air, "out": air, "inlet": ret, "elec": e,
                 "heat": 3.0, "dfr": 0, "dhw": 0})
ff = U.frequency_factor(u, rows)
assert abs(ff["value"] - 1.05) < 0.01 and ff["days"] >= 7 and ff["status"].startswith("diagnostic"), ff
assert U.frequency_factor(u, rows[:288])["value"] is None                         # a day: still learning
assert U.frequency_factor(t, rows)["value"] is None                               # no fitted model: nothing to scale
print("unit map tests ok")
