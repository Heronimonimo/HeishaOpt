import math, random, sys, time, types, importlib

import os
PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only fitted models)
model = importlib.import_module("wpo.models.house_model")
F = importlib.import_module("wpo.models.fit")
opt = importlib.import_module("wpo.plan.optimizer")
P = model.Params

random.seed(1)
true = P(heat_loss=0.18, heat_loss_wind=0.002, thermal_mass=8.0, sun_heat_gain=0.005, internal_heat_gain=0.25, emitter_u=0.4, emitter_n=1.3, unit=DefaultUnit(cop_k=0.5, cop_defrost=-0.5, cop_m=0.2, qmin=1.0, qmax0=5.5, qmax1=0.1))

# ---------------------------------------------------------------- synthetic 30 days
rows, t, on = [], 20.5, False
t0 = 1_700_000_000 // 3600 * 3600
for h in range(24 * 30):
    hod = h % 24
    out = 4 + 4 * math.sin((hod - 9) / 24 * 2 * math.pi) + 3 * math.sin(h / 24 / 5) + random.gauss(0, 0.5)
    wind = max(0, 15 + random.gauss(0, 6))
    irr = max(0, 300 * math.sin((hod - 7) / 10 * math.pi)) if 7 <= hod <= 17 else 0
    target = 20.5 if 7 <= hod < 23 else 19.5
    if t < target - 0.15: on = True
    elif t > target + 0.15: on = False
    q = min(max(model.qmin_at(true, out), true.unit.qmax(out)), 1.0 + 2.0 * max(0, target + 0.3 - t) + 0.12 * (target - out)) if on else 0.0
    q = max(q, model.qmin_at(true, out)) if on else 0.0
    if random.random() < 0.05: q = 0.0           # DHW hours: no space heating
    flow = model.flow_for(true, q, t) if q else t + 2
    pel = q / (true.unit.cop(3.0, out, flow) * (1 + random.gauss(0, 0.05))) if q else 0.01
    rows.append(dict(ts=t0 + h * 3600, room=t + random.gauss(0, 0.01), out=out, wind=wind, irr=irr,
                     q=q, pel=pel, dhw=0.0, flow=flow))
    t = model.room_step(true, t, q, out, wind, irr, 1.0)

fit = F.fit_all(rows, P())
print("fit ok:", fit.ok, "|", fit.message)
for k in ["heat_loss", "heat_loss_wind", "thermal_mass", "sun_heat_gain", "internal_heat_gain", "emitter_u", "emitter_n"]:
    print(f"  {k:15s} true {getattr(true, k):8.4f}  fit {fit.params.get(k, float('nan')):8.4f}"
          f"  ± {fit.stderr.get(k, float('nan')):.4f}")
print(f"  house R² {fit.house_r2:.3f}  rmse24h {fit.house_rmse_24h:.3f} K"
      f"  hours {fit.hours_house}  validation pts {len(fit.validation)}")

# ---------------------------------------------------------------- optimiser, 36 h, 15 min
fp = P(**{**P().as_dict(), **fit.params, "unit": DefaultUnit()})
steps = []
for i in range(36 * 4):
    hod = (i / 4) % 24
    price = 0.22 + (0.10 if 17 <= hod < 21 else 0) - (0.08 if 2 <= hod < 5 else 0) + 0.02 * math.sin(i)
    steps.append(opt.Step(ts=i * 900, dt_h=0.25, price=price, t_out=3.0, wind=15, irr=0,
                          tmin=20.0, target=20.5, tmax=21.5))
for shape in ["linear"]:
    s = opt.Settings()
    t1 = time.time()
    plan = opt.optimise(fp, s, steps, 20.5, False)
    dt = time.time() - t1
    ts = [x["t_room"] for x in plan.steps]
    def avg(a, b): return sum(ts[a:b]) / (b - a)
    print(f"{shape:9s} ok={plan.ok} {dt:.2f}s cost €{plan.cost:.3f} baseline €{plan.baseline_cost:.3f} "
          f"starts {plan.starts} heat {plan.energy_heat:.1f} kWh  T min {min(ts):.2f} max {max(ts):.2f} "
          f"| avg T 13-17h {avg(52, 68):.2f}  17-21h {avg(68, 84):.2f}  2-5h {avg(8, 20):.2f}"
          f" | heat in 17-21h {sum(x['q'] for x in plan.steps[68:84]) / 4:.2f} kWh, 13-17h {sum(x['q'] for x in plan.steps[52:68]) / 4:.2f} kWh")

# min on/off honoured?
s = opt.Settings(min_on_steps=4, min_off_steps=4)
plan = opt.optimise(fp, s, steps, 20.5, False)
runs, cur, last = [], 0, None
for x in plan.steps:
    on = x["q"] > 0
    if on == last: cur += 1
    else:
        if last is not None: runs.append((last, cur))
        cur, last = 1, on
print("min run with min_on/off=4 steps:", min(r for _, r in runs[1:]) if len(runs) > 1 else "n/a", "runs", len(runs))
print("saving per K·day €%.3f" % opt.saving_per_k_day(fp, s, 3.0, 20.5, 0.25))

print("--- mild weather (12 °C), true capacity, cheap 2-5h / expensive 17-21h")
fp2 = P(**{**fp.as_dict(), "unit": DefaultUnit(qmin=1.0, qmax0=5.5, qmax1=0.1)})
steps2 = [opt.Step(**{**st.__dict__, "t_out": 16.5}) for st in steps]
print("observed q:", fit.observed_q)
for mo, mf in [(1, 1), (4, 4), (8, 6)]:
    s = opt.Settings(min_on_steps=mo, min_off_steps=mf)
    plan = opt.optimise(fp2, s, steps2, 20.5, False)
    runs, cur, last = [], 0, None
    for x in plan.steps:
        o = x["q"] > 0
        if o == last: cur += 1
        else:
            if last is not None: runs.append((last, cur))
            cur, last = 1, o
    runs.append((last, cur))
    inner = runs[1:-1]
    ts = [x["t_room"] for x in plan.steps]
    print(f"min_on/off {mo}/{mf}: starts {plan.starts}, shortest inner run {min((r for _, r in inner), default='n/a')} steps,"
          f" cost €{plan.cost:.3f} vs baseline €{plan.baseline_cost:.3f}, T {min(ts):.2f}-{max(ts):.2f},"
          f" heat 2-5h {sum(x['q'] for x in plan.steps[8:20])/4:.1f} kWh, 17-21h {sum(x['q'] for x in plan.steps[68:84])/4:.1f} kWh")
