"""Q_min from the lowest compressor frequency, start-up profile from 5-minute data, ramp in the plan."""
import importlib, math, os, random, sys, time, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only fitted models)
model = importlib.import_module("wpo.models.house_model"); opt = importlib.import_module("wpo.plan.optimizer")
F = importlib.import_module("wpo.models.fit")
random.seed(3)

# ---- hourly rows: some hours steady at 18 Hz, Q_min = 1.6 + 0.05·T_out
rows = []
for h in range(24 * 40):
    out = 3 + 6 * math.sin(h / 30) + random.gauss(0, 0.5)
    flow = 30 + 4 * math.sin(h / 17)
    kind = random.random()
    if kind < 0.3:      # steady at minimum
        fmin = fmax = 18 + random.uniform(0, 1.5)
        q = 1.6 + 0.05 * out + random.gauss(0, 0.05)
    elif kind < 0.7:    # modulating higher
        fmin, fmax = 25, 45
        q = 3.5
    else:               # cycling: off part of the hour
        fmin, fmax = 0, 30
        q = 1.0
    rows.append(dict(ts=h * 3600, room=20.5, out=out, wind=10, irr=0, q=q, pel=q / 4, dhw=0, flow=flow,
                     fmin=fmin, fmax=fmax))
qm = F.fit_qmin(rows)
print(f"min freq {qm['min_freq']} Hz, hours {qm['hours']}")
assert set(qm) == {"min_freq", "hours", "points"} and len(qm["points"]) == min(300, qm["hours"])
assert all(abs(q - (1.6 + 0.05 * out)) < 0.3 for out, _flow, q in qm["points"]), qm["points"][:3]

# ---- 5-minute rows with starts: heat ramps 0.3, 0.6, 0.85, 1.0 ...; electricity 0.8, 1.0 ...
true_h = [0.3, 0.6, 0.85, 0.95, 1, 1, 1, 1, 1]
true_e = [0.8, 1.0, 1.05, 1.0, 1, 1, 1, 1, 1]
rows5, t = [], 0
for cyc in range(8):
    for _ in range(6):   # 30 min off
        rows5.append(dict(ts=t, q=0.0, pel=0.01, dhw=0, fmin=0, fmax=0)); t += 300
    for k in range(16):  # 80 min on
        hf = true_h[k] if k < 9 else 1
        ef = true_e[k] if k < 9 else 1
        rows5.append(dict(ts=t, q=2.0 * hf * (1 + random.gauss(0, 0.02)), pel=0.5 * ef, dhw=0, fmin=18, fmax=30)); t += 300
prof, n = F.fit_start_profile(rows5)
print("starts", n, "heat", [p["heat"] for p in prof], "elec", [p["elec"] for p in prof])
assert n == 8 and abs(prof[0]["heat"] - 0.3) < 0.03 and abs(prof[2]["heat"] - 0.85) < 0.03 and abs(prof[1]["elec"] - 1.0) < 0.03

# ---- optimiser: a start-up ramp makes short low-load runs less attractive
p = model.Params(heat_loss=0.15, thermal_mass=6, unit=DefaultUnit(qmin=1.2, qmax0=5, qmax1=0.08))
steps = [opt.Step(ts=i * 900, dt_h=0.25, price=0.25 + (0.15 if 68 <= i < 84 else 0), t_out=14, wind=10, irr=0,
                  tmin=20, target=20.5, tmax=21.5) for i in range(96)]
for name, ramp in [("no ramp", []), ("ramp (0.45,0.9),(0.9,1.02)", [(0.45, 0.9), (0.9, 1.02)])]:
    s = opt.Settings(min_on_steps=2, min_off_steps=1, ramp=ramp)
    t1 = time.time(); plan = opt.optimise(p, s, steps, 20.5, False); dt = time.time() - t1
    runs, cur, last = [], 0, None
    for x in plan.steps:
        o = x["q_set"] > 0
        if o == last: cur += 1
        else:
            if last is not None: runs.append((last, cur))
            cur, last = 1, o
    runs.append((last, cur))
    on_runs = [r for o, r in runs if o]
    ramp_steps = sum(1 for x in plan.steps if x["start_ramp"])
    print(f"{name:28s} {dt:.2f}s starts {plan.starts}, mean run {sum(on_runs)/max(1,len(on_runs)):.1f} steps, "
          f"ramp steps {ramp_steps}, cost €{plan.cost:.3f}, heat {plan.energy_heat:.1f} kWh, "
          f"T {min(x['t_room'] for x in plan.steps):.2f}-{max(x['t_room'] for x in plan.steps):.2f}")
    if ramp:
        first = next(x for x in plan.steps if x["q_set"] > 0)
        assert first["start_ramp"] and abs(first["q"] - first["q_set"] * 0.45) < 0.02, first
        assert all(r >= 2 for r in on_runs[:-1])
# restarts right after a defrost are not used for the start profile
prof2, n2 = F.fit_start_profile(rows5, defrost_ts=[r["ts"] - 600 for r in rows5 if r["fmax"] > 0][:1])
assert n2 == n - 1, (n, n2)
print("start-up tests ok")
