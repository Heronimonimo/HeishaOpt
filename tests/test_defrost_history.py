"""Learning defrosts from history: state-history replay and hourly long-term statistics."""
import importlib, math, os, random, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
D = importlib.import_module("wpo.defrost")
random.seed(21)


def true_rate(t, q):
    base = {-4: 0.6, -2: 0.9, 0: 1.2, 2: 1.0, 4: 0.5, 6: 0.15}.get(int(math.floor(t / 2)) * 2, 0.0)
    return base * (q / 3.0) ** 1.5


# ---- 10 days of recorded state changes (as the recorder keeps them), 30-second updates
timeline, ts, frost, left = [], 0.0, 0.0, 0
for step in range(10 * 24 * 120):
    t_out = 1.5 + 4 * math.sin(step / 2880 / 3 * 2 * math.pi)
    hour = (step // 120) % 24
    q = 2.0 if hour < 8 else (4.5 if hour < 16 else 3.0)
    if left:
        left -= 1
        vals = {"defrost": "Defrost", "pump": 22, "outlet": 20.0, "inlet": 25.0, "elec_kw": 0.9, "freq": 40}
        if not left:
            frost = 0.0
    else:
        frost += true_rate(t_out, q) / 120
        if frost >= 1:
            left = 12                                       # 6 minutes
        dT = q / (15 * 4.186 / 60)
        vals = {"defrost": "Inactive", "pump": 15, "outlet": 25 + dT, "inlet": 25.0, "elec_kw": q / 3.5, "freq": 30}
    for k, v in vals.items():
        timeline.append((ts, k, v))
    timeline.append((ts, "t_out", t_out))
    ts += 30
tr = D.replay(timeline)
m = D.fit_defrost(tr.events, tr.exposure)
print(f"replayed {len(tr.events)} defrosts from state history: γ {m['gamma']} (1.5), heat {m['heat_kwh']} kWh "
      f"(true {22 * 4.186 / 60 * -5 * 0.1:.2f}), dur {m['dur_min']} min")
assert len(tr.events) > 80 and 1.0 < m["gamma"] < 2.0 and abs(m["dur_min"] - 6) < 0.6
assert abs(m["heat_kwh"] - 22 * 4.186 / 60 * -5 * 0.1) < 0.05

# ---- 120 days of hourly long-term statistics: defrost hours show as outlet min < inlet − 3
rows = []
for h in range(24 * 120):
    t_out = 2 + 6 * math.sin(h / 24 / 9 * 2 * math.pi) + random.gauss(0, 1)
    q = random.choice([2.0, 2.5, 3.5, 4.5])
    p = 1 - math.exp(-true_rate(t_out, q))
    d = random.random() < p
    rows.append(dict(ts=h * 3600, out=t_out, q=q, dhw=0, fmin=0 if d else 20, fmax=40, f=28.0, inlet=25.0,
                     flow_min=19.0 if d else 26.0, pel=q / 3.5, flow=27.0, room=20.5))
hm = D.fit_defrost_hourly(rows)
print(f"hourly history: {hm['hours']} running hours, {hm['defrost_hours']} with a defrost, γ {hm['gamma']} (1.5)")
print("  rates per bin at q_ref", hm["q_ref"], ":", hm["rates"])
assert hm["gamma"] == 0.0 and hm["defrost_hours"] > 200          # the hourly table does not scale with output

# ---- combining: few exact events → hourly rates with measured per-defrost values; many → exact model
few = {**m, "events": 8}
c1 = D.combine(few, hm); c2 = D.combine(m, hm); c3 = D.combine(None, hm)
print("combine:", c1["source"], "|", c2["source"], "|", c3["source"], "(assumed per-defrost values:", c3.get("assumed"), ")")
assert c1["heat_kwh"] == m["heat_kwh"] and c1["rates"] == hm["rates"] and c2["source"] == "recorded defrosts" and c3["assumed"]
# ---- two stops around a defrost and a slow restart: recovery shortfall measured per defrost
tr = D.DefrostTracker()
seq = ([(False, 3.0, True)] * 60 + [(False, 0.0, False)] * 2 + [(True, -5.0, True)] * 6 + [(False, 0.0, False)] * 2
       + [(False, q, True) for q in (0.5, 1.0, 1.5, 2.0, 2.5, 2.8, 3.0, 3.0, 3.0, 3.0)] + [(False, 3.0, True)] * 20)
for i, (dfr, q, run) in enumerate(seq):
    tr.sample(i * 60.0, dfr, q, 0.8, run, 1.0)
ev = tr.events[-1]
expected = sum(max(0, 3.0 - q) for q in [0.0, 0.0, 0.0, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 2.8, 3.0, 3.0, 3.0, 3.0, 3.0]) / 60
print(f"defrost with stops: dur {ev['dur_min']} min, heat {ev['heat_kwh']} kWh, recovery shortfall (stop before + restart after) "
      f"{ev['recovery_kwh']} kWh (expected {expected:.3f})")
assert abs(ev["recovery_kwh"] - expected) < 0.02 and abs(ev["dur_min"] - 6) < 0.1
# a defrost during hot water (3-way valve on Tank) takes heat from the tank, not the house
tr = D.DefrostTracker()
seq = [(False, 3.0, False)] * 60 + [(True, -5.0, False)] * 6 + [(False, 3.0, False)] * 60 + [(True, -9.0, True)] * 6 + [(False, 3.0, False)] * 30
for i, (dfr, q, dhw) in enumerate(seq * 4):
    tr.sample(i * 60.0, dfr, q, 0.8, True, 1.0, False, dhw)
mm = D.fit_defrost(tr.events, {"0": 20.0}, min_events=4)
assert sum(1 for e in tr.events if e["dhw"]) == 4 and abs(mm["heat_kwh"] + 0.5) < 0.01, mm["heat_kwh"]
print(f"hot-water defrosts kept out of the house cost: heat per defrost {mm['heat_kwh']} kWh (room defrosts only)")
# a gap in the heat value during a defrost marks it partial: kept out of the cost per defrost
tr = D.DefrostTracker()
seq = [(False, 3.0)] * 60 + [(True, -5.0)] * 6 + [(False, 3.0)] * 60 + [(True, None)] * 3 + [(True, -5.0)] * 3 + [(False, 3.0)] * 30
for i, (dfr, q) in enumerate(seq * 3):
    tr.sample(i * 60.0, dfr, q, 0.8, True, 1.0)
assert sum(1 for e in tr.events if e["partial"]) == 3
mp = D.fit_defrost(tr.events, {"0": 20.0}, min_events=4)
assert abs(mp["heat_kwh"] + 0.5) < 0.01, mp["heat_kwh"]
print("gap in a defrost: marked partial, cost per defrost from complete ones:", mp["heat_kwh"], "kWh")
print("defrost history tests ok")
