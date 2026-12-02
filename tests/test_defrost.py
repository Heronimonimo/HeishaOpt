"""Defrost tracker, load-dependent defrost model, and its effect on the plan."""
import importlib, math, os, random, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
D = importlib.import_module("wpo.defrost"); opt = importlib.import_module("wpo.optimizer")
model = importlib.import_module("wpo.model")
random.seed(11)

assert abs(D.net_heat_kw(15, 30, 25) - 15 / 60 * 4.186 * 5) < 1e-9 and D.net_heat_kw(15, 20, 24) < 0

# ---- simulate 30 days of 1-minute samples: frost grows ∝ r(T)·(q/3)^1.5; defrost at frost ≥ 1
def true_rate(t, q):                       # defrosts per running hour
    base = {-4: 0.6, -2: 0.9, 0: 1.2, 2: 1.0, 4: 0.5, 6: 0.15}.get(int(math.floor(t / 2)) * 2, 0.0)
    return base * (q / 3.0) ** 1.5

tr = D.DefrostTracker()
ts, frost, defrost_left = 0.0, 0.0, 0
for minute in range(60 * 24 * 30):
    day = minute / 1440
    t_out = 1.5 + 5 * math.sin(day * 2 * math.pi / 6) + 2 * math.sin(minute / 1440 * 2 * math.pi)
    hour = (minute // 60) % 24
    q_set = 2.0 if hour < 8 else (4.5 if hour < 16 else 3.0)        # load varies over the day
    if defrost_left > 0:
        defrost_left -= 1
        tr.sample(ts, True, -4.0, 0.9, True, t_out)
        if defrost_left == 0:
            frost = 0.0
    else:
        frost += true_rate(t_out, q_set) / 60
        if frost >= 1.0:
            defrost_left = 6                                         # 6-minute defrost
        tr.sample(ts, False, q_set, q_set / 3.5, True, t_out)
    ts += 60
m = D.fit_defrost(tr.events, tr.exposure)
print(f"events {len(tr.events)}, γ {m['gamma']} (true 1.5), q_ref {m['q_ref']}, heat/defrost {m['heat_kwh']} kWh "
      f"(true {-4*6/60:.2f}), el/defrost {m['el_kwh']} (true {0.9*6/60:.2f}), dur {m['dur_min']} min")
print("  rates at q_ref:", m["rates"])
assert 1.1 < m["gamma"] < 1.9 and abs(m["heat_kwh"] + 0.4) < 0.03 and abs(m["dur_min"] - 6) < 0.6
r0 = D.rate_per_h(m, 0.5, 3.0); r_hi = D.rate_per_h(m, 0.5, 4.5)
print(f"  rate at 0.5 °C: {r0:.2f}/h at 3 kW, {r_hi:.2f}/h at 4.5 kW; at 12 °C: {D.rate_per_h(m, 12, 3):.2f}/h")
assert r_hi > r0 * 1.5 and D.rate_per_h(m, 12, 3) == 0.0

# ΔT sensor offset: outlet reads 0.25 K high; learned while the pump runs with the compressor off
off = D.DeltaTOffset()
for k in range(240):                                   # 4 h of idle circulation, 1-minute samples
    off.sample(k * 60, 14.0, 24.25 + random.gauss(0, 0.05), 24.0, running=False, defrost=False)
off.sample(240 * 60 + 60, 14.0, 30.0, 25.0, running=True, defrost=False)      # running: ignored
idle = D.net_heat_kw(14, 24.25, 24.0, off.offset)
dfr = D.net_heat_kw(22, 21.0, 25.0, off.offset)       # defrost: outlet below inlet, flow up to 22 L/min
print(f"offset learned {off.offset:.3f} K (true 0.25) over {off.hours:.1f} h; idle heat {idle:.3f} kW "
      f"(raw {D.net_heat_kw(14, 24.25, 24.0):.3f}); defrost heat {dfr:.2f} kW")
assert abs(off.offset - 0.25) < 0.02 and abs(idle) < 0.03 and dfr < -6

# persistence round trip
tr2 = D.DefrostTracker.from_dict(tr.to_dict()); assert len(tr2.events) == len(tr.events)

# ---- plan at 1 °C: the defrost model makes high load costlier → lower, steadier output
p = model.Params(heat_loss=0.13, thermal_mass=8, qmin=2.0, cop_defrost=0.0)
steps = [opt.Step(ts=i * 900, dt_h=0.25, price=0.25 + (0.12 if 68 <= i < 84 else 0), t_out=1.0, wind=10, irr=0,
                  tmin=20, target=20.5, tmax=21.5) for i in range(96)]
m_flat = {**m, "gamma": 0.0}
res = {}
for name, dm in [("without defrost model", None), ("defrost, no load effect", m_flat), ("defrost, γ learned", m)]:
    plan = opt.optimise(p, opt.Settings(defrost=dm), steps, 20.5, True)
    qs = [x["q_set"] for x in plan.steps if x["q_set"] > 0]
    print(f"{name:22s} cost €{plan.cost:.2f}, max {max(qs):.2f} kW, mean running {sum(qs)/len(qs):.2f} kW, "
          f"steps >4 kW {sum(1 for q in qs if q > 4)}, electricity {plan.energy_el:.1f} kWh, starts {plan.starts}")
    res[name] = (plan, qs)
# with load dependence the plan spreads output: lower peak and lower mean running power, no extra starts
pf, qf = res["defrost, no load effect"]; pg, qg = res["defrost, γ learned"]
assert max(qg) < max(qf) and sum(qg) / len(qg) < sum(qf) / len(qf) and pg.starts <= pf.starts
print("defrost tests ok")

# the statistical model: colder than any bin keeps the coldest rate, warmer than any bin none
sm = {"q_ref": 5.0, "gamma": 1.0, "rates": {"-1": 0.8, "0": 0.5, "1": 0.7}}
assert D.rate_per_h(sm, -12.0, 5.0) == D.rate_per_h(sm, -2.5, 5.0) == 0.8 and D.rate_per_h(sm, 15.0, 5.0) == 0.0
print("defrost rate cold extrapolation ok")
