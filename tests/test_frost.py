"""Pipe-temperature frost model against a heat pump that follows the manual's defrost rule."""
import importlib, math, os, random, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
F = importlib.import_module("wpo.frost"); D = importlib.import_module("wpo.defrost")
random.seed(8)

# manual line (read from the graph): −26 below −20, −10 + 0.8·T between, −6 above +5
for t, want in [(-25, -26), (-20, -26), (0, -10), (2.5, -8), (5, -6), (12, -6)]:
    assert abs(F.line(t) - want) < 1e-9, (t, F.line(t))

C0, C1, QREF, DELTA = -2.0, -1.2, 3.0, 0.8          # true: pipe − T_out = −2 − 1.2·Q at a clean coil
def true_drift(t):                                  # K/h at Q_ref: smooth in T, none from +6 °C
    return 4.0 * math.exp(-0.15 * t) if t < 6 else 0.0

rec, tr = F.IntervalRecorder(), D.DefrostTracker()
ts, run_min, below, frost_k, defrosting, observed = 0.0, 0.0, 0.0, 0.0, 0, []
for minute in range(60 * 24 * 21):
    t_out = 1.0 + 4.5 * math.sin(minute / 1440 / 4 * 2 * math.pi)
    q = [2.0, 3.0, 4.5][(minute // 240) % 3]
    if defrosting:
        defrosting -= 1
        dfr, pipe = True, 5.0
        if not defrosting:
            frost_k, run_min, below = 0.0, 0.0, 0.0
    else:
        dfr = False
        run_min += 1
        frost_k += true_drift(t_out) * (q / QREF) ** DELTA / 60
        pipe = t_out + C0 + C1 * q - frost_k + random.gauss(0, 0.1)
        below = below + 1 if pipe < F.line(t_out) else 0
        if run_min > F.MIN_HEAT_MIN and below >= F.BELOW_MIN:
            observed.append((t_out, q, run_min))
            defrosting = 6
    rec.sample(ts, True, dfr, False, pipe, t_out, -4.0 if dfr else q)
    tr.sample(ts, dfr, -4.0 if dfr else q, 0.9 if dfr else q / 3.5, True, t_out)
    ts += 60
m = F.fit_frost(rec.intervals)
print(f"intervals {m['intervals']} (frosting {m['frosting']}); approach c0 {m['c0']} (−2.0), c1 {m['c1']} (−1.2), "
      f"δ {m['delta']} (0.8), drift at q_ref = exp({m['a']} + {m['b']}·T) (exp({math.log(4):.3f} − 0.15·T))")
assert m["form"] == "continuous" and m["beta"] is None                    # no humidity in this simulation
assert abs(m["c0"] + 2.0) < 0.75 and abs(m["c1"] + 1.2) < 0.15 and abs(m["delta"] - 0.8) < 0.25   # c0 read 5 min in: some ice already
assert abs(m["b"] + 0.15) < 0.05 and abs(m["a"] - math.log(4)) < 0.3

# predicted vs simulated minutes between defrosts
errs = []
for t_out, q, mins in observed[10:]:
    p = F.minutes_between(m, t_out, q)
    if p:
        errs.append(abs(p - mins) / mins)
errs.sort()
print(f"defrosts simulated {len(observed)}; predicted interval within {errs[len(errs)//2]*100:.0f}% (median), "
      f"{errs[int(len(errs)*0.9)]*100:.0f}% (90th pct)")
assert errs[len(errs) // 2] < 0.2
for q in (2.0, 3.0, 4.5):
    print(f"  at 1 °C, {q} kW: {F.minutes_between(m, 1.0, q):.0f} min between defrosts")
assert F.minutes_between(m, 1.0, 4.5) < F.minutes_between(m, 1.0, 2.0)
assert F.minutes_between(m, 12.0, 3.0) is None                   # no frost when mild
assert F._drift_at(m, -30.0) == F._drift_at(m, m["t_lo"])         # outside the measured range: the edge, not a runaway
# live estimate: pipe 1 K above the line after 40 min heating → a few minutes
est = F.minutes_to_next(m, F.line(1.0) + 1.0, 1.0, 3.0, 40.0)
print(f"  live: pipe 1 K above the line → next defrost in {est:.0f} min")
assert 3 <= est <= 30
# the combined defrost model uses the pipe model for its rate
dm = D.fit_defrost(tr.events, tr.exposure)
both = {**dm, "pipe": m}
print(f"  rate at 1 °C / 4.5 kW: statistical {D.rate_per_h(dm, 1.0, 4.5):.2f}/h, pipe model {D.rate_per_h(both, 1.0, 4.5):.2f}/h")
# humidity fitted together with output: a humid-days-need-more-heat confounding is taken apart
random.seed(3)
ivs = []
for k in range(80):
    t = random.uniform(-5, 5); rh = random.uniform(70, 99)
    q = 3.0 + 0.04 * (rh - 85) + random.uniform(-0.6, 0.6)          # humid days need more heat
    drift = 3.0 * math.exp(-0.1 * t + 0.5 * (rh - 85) / 10) * (q / 3.0) ** 0.4 * math.exp(random.gauss(0, 0.2))
    ivs.append({"ts": k * 7200.0, "dur_h": 1.0, "t_out": t, "q": q, "y0": -2.0 - 1.0 * q, "drift": -drift, "rh": rh})
mh = F.fit_frost(ivs)
print(f"  humidity and output together: δ {mh['delta']} (0.4), β {mh['beta']} (0.5)")
assert abs(mh["delta"] - 0.4) < 0.3 and abs(mh["beta"] - 0.5) < 0.15
# older intervals without humidity get it from the hourly statistics
mh2 = F.fit_frost([{**i, "rh": None} for i in ivs], rh_at=lambda ts: next(i["rh"] for i in ivs if abs(i["ts"] + 1800 - ts) < 1))
assert mh2["beta"] == mh["beta"]
# the combined model: the pipe model's own humidity term, not the hourly factor on top
dm2 = {**dm, "pipe": mh, "rh_beta": 0.7, "rh_ref": 85.0}
assert abs(D.rate_per_h(dm2, 0.0, 3.0, 95) - F.rate_per_h(mh, 0.0, 3.0, 95)) < 1e-9
print("frost tests ok")

# colder than any recorded bin: the coldest known drift goes on (was 0: no defrosts below the data)
pm = {"type": "pipe", "c0": -5.0, "c1": 0.08, "q_ref": 4.9, "delta": 1.7,
      "drift": {"-3": 2.2, "-2": 1.9, "-1": 2.0, "0": 0.75, "1": 1.3, "2": 0.73}}
r_edge, r_cold = F.rate_per_h(pm, -5.0, 4.0), F.rate_per_h(pm, -10.0, 4.0)
print(f"  pipe model at 4 kW: {r_edge:.2f}/h at -5 °C, {r_cold:.2f}/h at -10 °C, {F.rate_per_h(pm, 12.0, 4.0):.2f}/h at 12 °C")
assert r_cold > 0 and r_edge > 0 and F.rate_per_h(pm, 12.0, 4.0) == 0.0
assert F._drift_at(pm, -10.0) == F._drift_at(pm, -5.0) == 2.2
print("cold extrapolation ok")

# recorded intervals carry the mean humidity and compressor Hz before the defrost (research on the defrost model)
r = F.IntervalRecorder()
for k in range(0, 3600, 30):
    r.sample(float(k), True, False, False, -6 - k / 3600, 1.0, 3.0, 90.0, 35.0)
r.sample(3630.0, True, True, False, -8, 1.0, 3.0, 90.0, 35.0)
assert r.intervals[-1]["rh"] == 90.0 and r.intervals[-1]["hz"] == 35.0 and r.intervals[-1]["by_defrost"]
r.sample(4000.0, True, False, False, -6, 1.0, 3.0)       # older callers: no humidity / Hz
print("interval inputs ok")
