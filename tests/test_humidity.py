"""Humidity in the COP: the table is read at the wet-bulb effective temperature (model.t_eff), above
the frost line only; through the forecast into the plan steps; the low-speed fit reads the table there too."""
import importlib, math, os, random, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
I = importlib.import_module("wpo.inputs"); O = importlib.import_module("wpo.optimizer")
M = importlib.import_module("wpo.model"); HT = importlib.import_module("wpo.hp_tables")
F = importlib.import_module("wpo.fit")
TD = importlib.import_module("wpo.hp_tables_data")
random.seed(5)

# wet-bulb (Stull): known points within 0.3 K
for t, rh, want in ((20.0, 50.0, 13.7), (7.0, 87.0, 5.98), (2.0, 84.0, 0.97), (10.0, 100.0, 10.0)):
    assert abs(M.wet_bulb(t, rh) - want) < 0.35, (t, rh, M.wet_bulb(t, rh))
# effective temperature: rating humidity is neutral, humid air counts warmer, dry colder; none below the frost line
assert M.t_eff(7.0, None) == 7.0 and abs(M.t_eff(7.0, M.RH_RATED) - 7.0) < 1e-9
assert M.t_eff(7.0, 97.0) > 7.3 and M.t_eff(7.0, 65.0) < 6.0
assert M.t_eff(0.5, 97.0) == 0.5 and M.t_eff(-5.0, 60.0) == -5.0                 # frost: the defrosts give it back
mid = M.t_eff(2.0, 97.0) - 2.0; full = M.t_eff(3.0, 97.0) - 3.0
assert 0 < mid < full                                                             # fades in between +1 and +3 °C
print(f"t_eff at 7 °C: {M.t_eff(7.0, 65.0):.2f} (65 %), {M.t_eff(7.0, 97.0):.2f} (97 %); at 2 °C 97 %: +{mid:.2f} K")

# the plan's COP: humid air above the frost line is cheaper per kWh of heat, below it the same
tab = TD.TABLES["MDC05J3E5"]
p = M.Params(); s = O.Settings(table=tab, cop_from_table=True, capacity_learned=True, min_on_steps=1, min_off_steps=1)
c_dry, c_wet = O._heat(p, s, 3.0, 21.0, 6.0, 65.0)[1], O._heat(p, s, 3.0, 21.0, 6.0, 97.0)[1]
c0_dry, c0_wet = O._heat(p, s, 3.0, 21.0, 0.0, 65.0)[1], O._heat(p, s, 3.0, 21.0, 0.0, 97.0)[1]
print(f"COP at 6 °C: {c_dry:.2f} dry, {c_wet:.2f} humid; at 0 °C: {c0_dry:.2f} / {c0_wet:.2f}")
assert c_wet > c_dry * 1.03 and c0_wet == c0_dry and O._heat(p, s, 3.0, 21.0, 6.0, None)[1] == O._heat(p, s, 3.0, 21.0, 6.0, 85.0)[1]

# humidity through the forecast: weather_at gives it, steps carry it, plan rows show it (no defrost columns)
fc = [(0.0, 1.0, 10.0, 0.0, 90.0), (3600.0, 1.0, 10.0, 0.0, 80.0)]
assert I.weather_at(fc, 1800.0, (1.0, 10.0, 0.0, 95.0))[3] == 85.0
assert I.weather_at([(0.0, 1.0, 10.0, 0.0)], 1800.0, (1.0, 10.0, 0.0))[3] is None     # nobody provides humidity
steps = [O.Step(ts=k * 900.0, dt_h=0.25, price=0.3, t_out=6.0, wind=10, irr=0, tmin=21.0, target=21.0, tmax=22.0, rh=rh)
         for k, rh in enumerate([95] * 8 + [70] * 8)]
plan = O.optimise(p, s, steps, 21.0, True)
assert plan.ok and all(x["rh"] in (95, 70) for x in plan.steps) and "defrosts_h" not in plan.steps[0]
on = [x for x in plan.steps if x["q_set"] > 0]
wet = [x["cop"] for x in on if x["rh"] == 95]; dry = [x["cop"] for x in on if x["rh"] == 70]
if wet and dry:
    print(f"plan COP: humid {max(wet):.2f}, dry {max(dry):.2f}")

# the low-output fit reads the table at t_eff: data made that way gives the gain back, whatever the humidity
a_true = 0.15
rows = []
for h in range(400):
    t_out, rh, f = random.uniform(3, 11), random.uniform(60, 99), random.uniform(18, 50)
    flow = random.uniform(28, 36)
    q = 0.4 + f * (0.09 + 0.004 * t_out)
    cop = M.table_cop(M.Params(cop_part=a_true), tab, t_out, rh, flow, q)
    rows.append(dict(ts=h * 3600, q=q, pel=q / cop, out=t_out, flow=flow, f=f, fmin=f - 1, dhw=0.0, rh=rh))
fit = F.fit_cop_table(rows, tab)
fit_dry = F.fit_cop_table([{**r, "rh": None} for r in rows], tab)
print(f"low-speed bonus: {fit['cop_part']:.3f} with humidity (true {a_true}), {fit_dry['cop_part']:.3f} without; hours with humidity {fit['with_humidity']}")
assert abs(fit["cop_part"] - a_true) < 0.01 and fit["with_humidity"] == 400
# the saving per K reads the COP the same way as the plan (wet-bulb above the frost line)
sd, sw = O.saving_per_k_day(p, s, 6.0, 21.0, 0.3, 65.0), O.saving_per_k_day(p, s, 6.0, 21.0, 0.3, 97.0)
assert sw < sd and O.saving_per_k_day(p, s, 6.0, 21.0, 0.3, None) == O.saving_per_k_day(p, s, 6.0, 21.0, 0.3, 85.0)
assert O.saving_per_k_day(p, s, 0.0, 21.0, 0.3, 65.0) == O.saving_per_k_day(p, s, 0.0, 21.0, 0.3, 97.0)
print(f"saving per K a day at 6 °C: €{sd:.3f} dry, €{sw:.3f} humid")
print("humidity tests ok")
