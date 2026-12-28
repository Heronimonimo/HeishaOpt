"""Delayed sun gain: the fit recovers an immediate and a smoothed (3 h) sun term, works without
an irradiance source, and the planner carries the smoothed irradiance across its steps."""
import importlib, math, os, random, sys, types

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only fitted models)
model = importlib.import_module("wpo.models.house_model")
F = importlib.import_module("wpo.models.fit")
opt = importlib.import_module("wpo.plan.optimizer")
inputs = importlib.import_module("wpo.plan.inputs")
P = model.Params

# ---------------------------------------------------------------- smoothing
f = None
for _ in range(3):
    f = model.smooth_irr(f, 300.0, 1.0)
assert f == 300.0                                         # starts at the first value
f = model.smooth_irr(0.0, 300.0, model.SUN_TAU_H)
assert abs(f - 300.0 * (1 - math.exp(-1))) < 1e-9         # one time constant: 63 %
f1 = model.smooth_irr(model.smooth_irr(0.0, 300.0, 0.5), 300.0, 0.5)
assert abs(f1 - model.smooth_irr(0.0, 300.0, 1.0)) < 1e-9  # step size does not matter
assert model.room_step(P(sun_heat_gain_slow=0.01), 20, 0, 20, 0, 100, 1) == \
    model.room_step(P(sun_heat_gain_slow=0.01), 20, 0, 20, 0, 100, 1, 100)   # None = steady state


# ---------------------------------------------------------------- synthetic house
def house(true, days=30, sun=True, seed=3):
    random.seed(seed)
    rows, t, on, fs = [], 20.5, False, None
    t0 = 1_700_000_000 // 3600 * 3600
    for h in range(24 * days):
        hod = h % 24
        out = 5 + 4 * math.sin((hod - 9) / 24 * 2 * math.pi) + 3 * math.sin(h / 24 / 4) + random.gauss(0, 0.5)
        cloud = 0.3 + 0.7 * random.random()
        irr = (max(0, 450 * cloud * math.sin((hod - 7) / 10 * math.pi)) if 7 <= hod <= 17 else 0) if sun else 0.0
        fs = model.smooth_irr(fs, irr, 1.0)
        target = 20.5 if 7 <= hod < 23 else 19.5
        if t < target - 0.15: on = True
        elif t > target + 0.15: on = False
        q = min(5.0, 1.0 + 2.0 * max(0, target + 0.3 - t) + 0.12 * (target - out)) if on else 0.0
        flow = model.flow_for(true, q, t) if q else t + 2
        rows.append(dict(ts=t0 + h * 3600, room=t + random.gauss(0, 0.01), out=out, wind=10 + random.gauss(0, 4),
                         irr=irr, q=q, pel=q / 4 if q else 0.01, dhw=0.0, flow=flow))
        t = model.room_step(true, t, q, out, rows[-1]["wind"], irr, 1.0, fs)
    return rows


true = P(heat_loss=0.17, heat_loss_wind=0.0, thermal_mass=20.0, sun_heat_gain=0.006, sun_heat_gain_slow=-0.003,
         internal_heat_gain=0.2)
fit = F.fit_all(house(true), P())
fp = fit.params
print(f"fit: g {fp['sun_heat_gain']:.4f} (true 0.006)  gs {fp['sun_heat_gain_slow']:+.4f} (true -0.003)  "
      f"C {fp['thermal_mass']:.1f}  H {fp['heat_loss']:.3f}  rmse24h {fit.house_rmse_24h:.3f} K")
assert fit.ok
# one sun gain, half at once and half delayed, never negative (a delayed gain below 0 is sun that cools): here the two
# true gains together, 0.003
assert fp["sun_heat_gain"] == fp["sun_heat_gain_slow"] > 0 and abs(2 * fp["sun_heat_gain"] - 0.003) < 0.0015, fp
assert abs(fp["heat_loss"] - 0.17) < 0.02 and abs(fp["thermal_mass"] - 20) < 3
assert "sun_heat_gain_slow" in fit.stderr

# a house without the delayed term: the same total
plain = P(heat_loss=0.17, heat_loss_wind=0.0, thermal_mass=20.0, sun_heat_gain=0.004, internal_heat_gain=0.2)
fit0 = F.fit_all(house(plain, seed=4), P())
assert fit0.ok and abs(fit0.params["sun_heat_gain_slow"] + fit0.params["sun_heat_gain"] - 0.004) < 0.001, fit0.params

# no irradiance source at all: the house still fits, both sun gains 0
fitn = F.fit_all(house(plain, sun=False, seed=5), P())
print("no irradiance:", fitn.ok, fitn.message)
assert fitn.ok and fitn.params["sun_heat_gain"] == 0.0 and fitn.params["sun_heat_gain_slow"] == 0.0
assert abs(fitn.params["heat_loss"] - 0.17) < 0.02

# ---------------------------------------------------------------- planner steps
steps = [opt.Step(ts=i * 900, dt_h=0.25, price=0.25, t_out=5, wind=10, irr=400.0 if i < 8 else 0.0,
                  tmin=20, target=20.5, tmax=21.5) for i in range(48)]
first = inputs.fill_irr_slow(steps, 0.0)
assert abs(first - model.smooth_irr(0.0, 400.0, 0.25)) < 1e-9
peak = max(range(48), key=lambda i: steps[i].irr_slow)
assert peak == 7 and steps[7].irr_slow < 400 and steps[20].irr_slow > 0     # lags and decays
pf = P(**{**P().as_dict(), **fp, "unit": DefaultUnit()})
plan = opt.optimise(pf, opt.Settings(), steps, 20.5, False)
assert plan.ok, plan.message
print("sun delay tests ok")

# ---------------------------------------------------------------- COP over the outdoor temperature (the stand-in unit)
pc = P(unit=DefaultUnit(cop_k=0.36, cop_defrost=-0.95, cop_m=1.7))
cops = [pc.unit.cop(5.0, t, 35.0) for t in range(-10, 12, 2)]
assert all(a <= b + 1e-9 for a, b in zip(cops, cops[1:])), cops          # never rises as it gets colder
print("frost zone tests ok")
