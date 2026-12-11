"""Frequency-limit capacity: step table, fit per level, interpolation, reading offset, and the plan
using the per-step capacity and saying when to turn the alternative outdoor sensor on."""
import importlib, math, os, random, sys, types

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only unit maps)
cap = importlib.import_module("wpo.capacity")
model = importlib.import_module("wpo.model")
opt = importlib.import_module("wpo.optimizer")
reference_tables = importlib.import_module("wpo.reference_tables")
K = [(-11, 69.0), (-4, 59.0), (4, 47.0), (None, 35.0)]     # a fixture step list (whole Hz): the fit's mechanics
# (the real steps come from the Model files: frequency_max_steps; the 5J's checked below)
HC_ = importlib.import_module("wpo.hardware_config")
FL_ = importlib.import_module("wpo.frequency_limits")
K5 = FL_.file_steps(HC_.FittedModel().models["MDC05J3E5"]["frequency_max_steps"])
assert K5 == [(-11.0, 68.5), (-4.0, 58.5), (4.0, 46.5), (None, 33.5)], K5

# ---- step table (reading in whole °C)
assert [cap.freq_limit(K, r) for r in (-12, -11, -10, -4, -3, 4, 4.4, 4.6, 5, 12)] == [69, 69, 59, 59, 47, 47, 47, 35, 35, 35]
assert cap.freq_limit(None, 0) is None and cap.freq_limit(K, None) is None

# ---- fit: hours at the limit for three levels, Q = A[f] + 0.15·T
random.seed(5)
A = {35: 3.3, 47: 5.0, 59: 6.1}
rows = []
for h in range(24 * 400):
    real = -6 + 14 * random.random()
    alt = random.random() < 0.5
    reading = real + (-4.5 if alt else 1.2)
    f = cap.freq_limit(K, reading)
    at_limit = random.random() < 0.1
    if at_limit:
        q = A[int(f)] + 0.15 * real + random.gauss(0, 0.1)
        fmin, fmax = f - 1, f
    else:
        q, fmin, fmax = 2.5, 20, 30
    rows.append(dict(ts=h * 3600, q=q, out=real, hp_out=reading, fmin=fmin, fmax=fmax, dhw=0.0))
c = cap.fit_capacity(rows, K)
print("capacity fit:", c["hours"], {k: round(v, 2) for k, v in c["levels"].items()}, "slope", round(c["slope"], 3))
for f, a in A.items():
    assert abs(c["levels"][str(f)] - a) < 0.1, (f, c["levels"])
assert abs(c["slope"] - 0.15) < 0.02
# not the right model / not enough hours
assert cap.fit_capacity(rows, None) is None
assert "levels" not in cap.fit_capacity(rows[:60], K)

# ---- interpolation / extrapolation in Hz
assert abs(cap.capacity_kw(c, 47, 0) - c["levels"]["47"]) < 1e-9
q69 = cap.capacity_kw(c, 69, 0)
assert abs(q69 - (c["levels"]["59"] + (c["levels"]["59"] - c["levels"]["47"]) * 10 / 12)) < 1e-6
one = {"levels": {"59": 6.0}, "slope": 0.1}
assert abs(cap.capacity_kw(one, 47, 0) - 6.0 * 47 / 59) < 1e-9 and cap.capacity_kw(None, 47, 0) is None
half = {"levels": {"46.5": 5.0, "58.5": 6.0}, "slope": 0.0}                # half-Hz steps keep their key
assert cap.capacity_kw(half, 46.5, 0) == 5.0 and cap.capacity_kw(half, 58.5, 0) == 6.0

# ---- the plan: capacity per step, and advice on the alternative sensor
p = model.Params(heat_loss=0.22, thermal_mass=30, emitter_u=0.103, emitter_n=1.4, unit=DefaultUnit(qmin=2.0))
tab = reference_tables.TABLES["MDC05J3E5"]
steps = []
for i in range(96):
    price = 0.15 if i < 16 else 0.40                          # cheap first 4 h: preheat
    st = opt.Step(ts=i * 900, dt_h=0.25, price=price, t_out=6.0, wind=10, irr=0, tmin=20.0, target=20.5, tmax=21.5)
    st.qmax_off = cap.capacity_kw(c, cap.freq_limit(K, 6.0 + 1.2), 6.0)      # 35 Hz
    st.qmax = cap.capacity_kw(c, cap.freq_limit(K, 6.0 - 4.5), 6.0)          # 47 Hz
    steps.append(st)
s = opt.Settings(table=tab, capacity_learned=True, flow_max=45)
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
# no learned capacity: no advice, the table limits
st0 = opt.Step(ts=0, dt_h=0.25, price=0.3, t_out=6.0, wind=10, irr=0, tmin=20, target=20.5, tmax=21.5)
assert opt.alt_needed(opt.Settings(), st0, 3.0) is None
assert abs(opt.qmax_step(p, opt.Settings(table=tab), st0) - reference_tables.max_capacity_kw(tab, 6.0, 40)) < 1e-9
# the graphs' maximum frequency: the unit's limit at the reading it will see (the alternative sensor's lower reading:
# the higher step), and the limit without the sensor beside it
for st in steps:
    st.hz_lim, st.hz_lim_off = cap.freq_limit(K, 6.0 - 4.5), cap.freq_limit(K, 6.0 + 1.2)
plan2 = opt.optimise(p, s, steps, 20.5, True)
assert all(x["hz_max"] == 47 and x["hz_max_off"] == 35 for x in plan2.steps), plan2.steps[0]
st1 = opt.Step(ts=0, dt_h=0.25, price=0.3, t_out=6.0, wind=10, irr=0, tmin=20, target=20.5, tmax=21.5)
r1 = opt._max_rows(p, opt.Settings(table=tab), st1)
assert r1["hz_max_off"] is None and r1["hz_max"] > 0, r1               # no limit known: the frequency for the max heat
print("capacity tests ok")

# ---- learned steps (models without known steps): a 9 kW-like heat pump with other steps
import random
random.seed(3)
true = [(-8, 78.0), (2, 62.0), (None, 44.0)]
hist = []
for k in range(4000):
    reading = random.uniform(-12, 20)
    limit = cap.freq_limit(true, reading)
    demand = random.uniform(20, 90) * max(0.1, (18 - reading) / 20)
    hz = min(limit, max(19.0, demand))
    hist.append({"hp_out": reading, "f": hz - random.uniform(0, 1), "fmin": hz - random.uniform(0, 3), "fmax": hz, "dhw": 0.0})
hist += [{"hp_out": 25.0, "f": 60, "fmin": 58, "fmax": 60, "dhw": 0.0}] * 5      # summer: ignored
learned = cap.learn_steps(hist)
print("learned steps:", learned)
assert [hz for _, hz in learned] == [78.0, 62.0, 44.0], learned
assert abs(learned[0][0] - (-8)) <= 1 and abs(learned[1][0] - 2) <= 1 and learned[-1][0] is None
assert cap.learn_steps([]) is None
print("learned steps ok")
