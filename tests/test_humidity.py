"""Humidity in the defrost model: the factor, its fit from hourly history, the expected/actual ledger,
humidity through the forecast into the plan steps and rows."""
import importlib, math, os, random, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
D = importlib.import_module("wpo.defrost"); I = importlib.import_module("wpo.inputs"); O = importlib.import_module("wpo.optimizer")
M = importlib.import_module("wpo.model")

# the factor: 1 without humidity or beta; ×e^β per 10 % above the reference; clamped
m = {"q_ref": 4.0, "gamma": 1.0, "rates": {"0": 0.4}, "rh_beta": math.log(2), "rh_ref": 85.0}
assert D.humidity_factor(m, None) == 1.0 and D.humidity_factor({"rates": {}}, 95) == 1.0
assert abs(D.humidity_factor(m, 95) - 2.0) < 1e-9 and abs(D.humidity_factor(m, 75) - 0.5) < 1e-9
assert D.humidity_factor(m, 200) == D.RH_FACTOR_MAX
assert abs(D.rate_per_h(m, 0.5, 4.0, 95) - 2 * D.rate_per_h(m, 0.5, 4.0)) < 1e-9

# the fit: synthetic running hours with a known beta are recovered
random.seed(4)
rows, beta_true = [], 0.7
for k in range(3000):
    out = random.uniform(-4, 3); rh = random.uniform(65, 98); q = random.uniform(2.5, 6.0)
    lam = 0.35 * (q / 4.0) * math.exp(beta_true * (rh - 85) / 10)
    dfr = random.random() < 1 - math.exp(-lam)
    inlet = 30.0
    rows.append({"ts": k * 3600.0, "out": out, "rh": rh, "q": q, "f": 35.0, "fmin": 20.0, "dhw": 0.0,
                 "inlet": inlet, "flow_min": inlet - 5 if dfr else inlet + 2})
fm = D.fit_defrost_hourly(rows)
print(f"fitted humidity: beta {fm['rh_beta']} (true {beta_true}), ref {fm['rh_ref']}, hours {fm['rh_hours']}")
assert abs(fm["rh_beta"] - beta_true) < 0.15 and 80 < fm["rh_ref"] < 83
assert "rh_beta" not in D.fit_defrost_hourly([{**r, "rh": None} for r in rows])          # no humidity: no factor
# combine keeps the humidity factor, also when there are enough recorded defrosts
exact = {"events": 30, "gamma": 1.0, "q_ref": 4.0, "rates": {"0": 0.5}, "heat_kwh": -0.2, "el_kwh": 0.1, "dur_min": 8.0}
assert D.combine(exact, fm)["rh_beta"] == fm["rh_beta"] and D.combine(None, fm)["rh_beta"] == fm["rh_beta"]

# the ledger: expected rate integrated over running time, actual per defrost start
L = D.DefrostLedger(); t = 100 * 3600.0
for k in range(0, 3 * 3600, 60):
    L.expected(t + k, 0.5, 60)
L.actual(t + 1000); L.actual(t + 6000)
st = L.stats(t + 3 * 3600 - 1)
assert abs(st["expected_24h"] - 1.5) < 0.01 and st["actual_24h"] == 2 and st["actual_per_h_3h"] == round(2 / 3, 2)
L2 = D.DefrostLedger(L.to_dict()); assert L2.stats(t + 3 * 3600 - 1)["actual_24h"] == 2
L.expected(t + 10 * 86400, 0.5, 60); assert min(L.hours) >= int(t + 10 * 86400) // 3600 - L.KEEP_H   # old hours dropped

# humidity through the forecast: weather_at gives it, steps carry it, rows show rh and defrosts_h
fc = [(0.0, 1.0, 10.0, 0.0, 90.0), (3600.0, 1.0, 10.0, 0.0, 80.0)]
assert I.weather_at(fc, 1800.0, (1.0, 10.0, 0.0, 95.0))[3] == 85.0
assert I.weather_at([(0.0, 1.0, 10.0, 0.0)], 1800.0, (1.0, 10.0, 0.0))[3] is None     # nobody provides humidity
p = M.Params()
s = O.Settings(defrost={**fm, "heat_kwh": -0.23, "el_kwh": 0.105, "dur_min": 8.3, "recovery_kwh": 0.0}, min_on_steps=1, min_off_steps=1)
steps = [O.Step(ts=k * 900.0, dt_h=0.25, price=0.3, t_out=0.5, wind=10, irr=0, tmin=21.0, target=21.0, tmax=22.0, rh=rh)
         for k, rh in enumerate([95] * 8 + [70] * 8)]
plan = O.optimise(p, s, steps, 21.0, True)
r95 = [x for x in plan.steps[:8] if x["q_set"] > 0]; r70 = [x for x in plan.steps[8:] if x["q_set"] > 0]
assert plan.ok and all(x["rh"] in (95, 70) for x in plan.steps), plan.steps[0]
if r95 and r70:
    a = r95[0]["defrosts_h"] / r95[0]["q_set"]; b = r70[0]["defrosts_h"] / r70[0]["q_set"]
    print(f"defrosts per hour per kW: humid {a:.3f}, dry {b:.3f}")
    assert a > 2 * b
# no defrosts from +6 °C on (the hourly detection flags compressor starts there), and those hours are not fitted
mw = {**m, "rates": {"0": 0.4, "2": 0.2, "3": 0.2, "7": 0.25}}                      # bands up to +16 °C
assert D.rate_per_h(mw, 5.9, 4.0, 95) > 0 and D.rate_per_h(mw, 6.0, 4.0, 95) == 0.0 and D.rate_per_h(mw, 14.0, 4.0) == 0.0
warm = [{**r, "out": 14.0, "flow_min": r["inlet"] - 5} for r in rows[:200]]          # "defrosts" at +14 °C
fw = D.fit_defrost_hourly(rows + warm)
assert all(int(b) < 3 for b in fw["rates"]), fw["rates"]
print("humidity tests ok")
