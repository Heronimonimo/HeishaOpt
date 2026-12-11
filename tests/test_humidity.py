"""Humidity through the forecast into the plan steps (the unit map takes it as an axis: test_mapfile)."""
import importlib, math, os, random, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402
I = importlib.import_module("wpo.inputs"); O = importlib.import_module("wpo.optimizer")
M = importlib.import_module("wpo.model")
random.seed(5)

# wet-bulb (Stull): known points within 0.3 K
for t, rh, want in ((20.0, 50.0, 13.7), (7.0, 87.0, 5.98), (2.0, 84.0, 0.97), (10.0, 100.0, 10.0)):
    assert abs(M.wet_bulb(t, rh) - want) < 0.35, (t, rh, M.wet_bulb(t, rh))
p = M.Params(unit=DefaultUnit()); s = O.Settings(min_on_steps=1, min_off_steps=1)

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

print("humidity tests ok")
