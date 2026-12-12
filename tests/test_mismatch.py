"""Online bias correction and the low-load mode."""
import importlib, math, os, random, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only unit maps)
model = importlib.import_module("wpo.models.house_model"); opt = importlib.import_module("wpo.plan.optimizer")
obs_mod = importlib.import_module("wpo.models.observer")
random.seed(5)

# ---- bias: the real house has 0.5 kW more internal gain than the model knows
model_p = model.Params(heat_loss=0.15, thermal_mass=8, internal_heat_gain=0.3)
true_p = model.Params(**{**model_p.as_dict(), "internal_heat_gain": 0.8})
ob = obs_mod.BiasObserver()
t, room = 0.0, 20.5
for k in range(24 * 12 * 2):                           # 2 days, 5-minute samples
    out = 4 + 3 * math.sin(k / 288 * 2 * math.pi)
    heat = 2.6 if (k // 12) % 3 else 0.0               # on 2 h, off 1 h
    ob.sample(t, heat, out)
    room = model.room_step(true_p, room, heat, out, 10, 0, 5 / 60)
    t += 300
    if k % 3 == 0:                                      # replan every 15 min
        ob.update(model_p, t, round(room, 1), 10, 0, gain=0.2, max_kw=1.0, window_h=1.0)
print(f"bias after 2 days: {ob.bias_kw:.2f} kW (true 0.50), last error {ob.last_error} K, updates {len(ob.history)}")
assert 0.35 < ob.bias_kw < 0.65
ob.reset(); assert ob.bias_kw == 0
# a missing heat value spoils the window: skipped, the bias does not move
ob2 = obs_mod.BiasObserver(); ob2.update(model_p, 0, 20.5, 10, 0, 0.2, 1.0, 1.0)
for k in range(13):
    ob2.sample(k * 300, None if k == 5 else 2.6, 4.0)
assert ob2.update(model_p, 3600, 20.0, 10, 0, 0.2, 1.0, 1.0) and ob2.bias_kw == 0.0 and ob2.last_error is None

# ---- the plan uses low-load mode in mild weather and marks it
p2 = model.Params(heat_loss=0.13, thermal_mass=8, unit=DefaultUnit(qmin=2.0))
steps = [opt.Step(ts=i * 900, dt_h=0.25, price=0.25, t_out=9, wind=10, irr=0, tmin=20, target=20.5, tmax=21.5)
         for i in range(96)]
for lowload in (False, True):
    plan = opt.optimise(p2, opt.Settings(lowload=lowload), steps, 20.5, True)
    modes = [x["mode"] for x in plan.steps]
    print(f"lowload={lowload}: low steps {modes.count('low')}, normal {modes.count('normal')}, off {modes.count('off')}, "
          f"cost €{plan.cost:.3f}, starts {plan.starts}")
    if lowload:
        assert modes.count("low") > 0
    else:
        assert modes.count("low") == 0
print("mismatch + low-load tests ok")
