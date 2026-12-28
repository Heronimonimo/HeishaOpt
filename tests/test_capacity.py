"""The frequency limit by the unit's own reading: the step table, and the plan using the per-step maximum output
(the fitted model's heat at the limit, here fixed numbers) and saying when to turn the alternative outdoor sensor on."""
import importlib, math, os, random, sys, types

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only fitted models)
cap = importlib.import_module("wpo.models.capacity")
model = importlib.import_module("wpo.models.house_model")
opt = importlib.import_module("wpo.plan.optimizer"); SP = importlib.import_module("wpo.plan.step_physics")
K = [(-11, 69.0), (-4, 59.0), (4, 47.0), (None, 35.0)]     # a fixture step list (whole Hz)
# (the real steps come with the Model in the catalogue: frequency max_steps; the 5J's checked below)
MF_ = importlib.import_module("wpo.models.catalogue")
FL_ = importlib.import_module("wpo.models.frequency_limits")
K5 = FL_.file_steps(MF_.entry_for("MDC05J3E5")["frequency"]["max_steps"])
assert K5 == [(-11.0, 68.5), (-4.0, 58.5), (4.0, 46.5), (None, 33.5)], K5

# ---- step table (reading in whole °C)
assert [cap.freq_limit(K, r) for r in (-12, -11, -10, -4, -3, 4, 4.4, 4.6, 5, 12)] == [69, 69, 59, 59, 47, 47, 47, 35, 35, 35]
assert cap.freq_limit(None, 0) is None and cap.freq_limit(K, None) is None

# ---- the plan: capacity per step, and advice on the alternative sensor
p = model.Params(heat_loss=0.22, thermal_mass=30, emitter_u=0.103, emitter_n=1.4, unit=DefaultUnit(qmin=2.0))
steps = []
for i in range(96):
    price = 0.15 if i < 16 else 0.40                          # cheap first 4 h: preheat
    st = opt.Step(ts=i * 900, dt_h=0.25, price=price, t_out=6.0, wind=10, irr=0, tmin=20.0, target=20.5, tmax=21.5)
    st.qmax_off = 4.2                                          # the heat at 35 Hz (without the sensor)
    st.qmax = 5.6                                              # the heat at 47 Hz (with it)
    steps.append(st)
s = opt.Settings(flow_max=45)
plan = opt.optimise(p, s, steps, 20.5, True)
assert plan.ok, plan.message
qs = [x["q_set"] for x in plan.steps]
assert max(qs) <= steps[0].qmax + 1e-6
assert any(x["q_set"] > steps[0].qmax_off for x in plan.steps[:16]), "the cheap hours should use the extra power"
for x in plan.steps:
    want = x["q_set"] > 0 and x["q_set"] > steps[0].qmax_off + 1e-6
    assert x["alt_sensor"] == want, x
print(f"plan: max {max(qs):.2f} kW (without sensor {steps[0].qmax_off:.2f}, with {steps[0].qmax:.2f}); "
      f"alternative sensor on in {sum(1 for x in plan.steps if x['alt_sensor'])} of {len(plan.steps)} steps")
# no per-step maximum: no advice, the unit's own maximum
st0 = opt.Step(ts=0, dt_h=0.25, price=0.3, t_out=6.0, wind=10, irr=0, tmin=20, target=20.5, tmax=21.5)
assert SP.alt_needed(opt.Settings(), st0, 3.0) is None
assert abs(SP.qmax_step(p, opt.Settings(), st0) - SP.qmax_at(p, opt.Settings(), 6.0)) < 1e-9
# the graphs' maximum frequency: the unit's limit at the reading it will see (the alternative sensor's lower reading:
# the higher step), and the limit without the sensor beside it
for st in steps:
    st.hz_lim, st.hz_lim_off = cap.freq_limit(K, 6.0 - 4.5), cap.freq_limit(K, 6.0 + 1.2)
plan2 = opt.optimise(p, s, steps, 20.5, True)
assert all(x["hz_max"] == 47 and x["hz_max_off"] == 35 for x in plan2.steps), plan2.steps[0]
st1 = opt.Step(ts=0, dt_h=0.25, price=0.3, t_out=6.0, wind=10, irr=0, tmin=20, target=20.5, tmax=21.5)
r1 = SP.max_rows(p, opt.Settings(), [st1])[0]
assert r1["hz_max_off"] is None and r1["hz_max"] > 0, r1               # no limit known: the frequency for the max heat
print("capacity tests ok")

