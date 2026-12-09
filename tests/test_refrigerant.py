"""The refrigerant model (refrigerant.py) and its fit (refrigerant_fit.py): R32 properties against NIST reference
points, the cycle's physics (energy balance, monotonic in frequency, the inverse frequency-for-heat), the envelope, and
that the fit recovers known parameters from synthetic periods."""
import importlib, math, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # stand-in HA, the package as "wpo"
RF = importlib.import_module("wpo.refrigerant")
FIT = importlib.import_module("wpo.refrigerant_fit")
HY = importlib.import_module("wpo.hydraulics")

# R32 (NIST WebBook): 0.8131 MPa at 0 °C, 2.4783 MPa at 40 °C, h_l(0) 200.0, h_v(0) 515.3 kJ/kg, ρ_v(0) 22.09 kg/m³
assert abs(RF.psat(0) - 0.8131) < 0.001 and abs(RF.psat(40) - 2.4783) < 0.003
assert abs(RF.tsat(0.8131)) < 0.05 and abs(RF.tsat(2.4783) - 40) < 0.05
assert abs(RF.h_l(0) - 200.0) < 0.5 and abs(RF.h_v(0) - 515.3) < 0.5 and abs(RF.rho_v(0) - 22.09) < 0.1
w = RF.h_ps(RF.psat(40), RF.s_v(0)) - RF.h_v(0)
assert 44.0 < w < 46.0, w                                   # isentropic 0 → 40 °C: 44.9 kJ/kg
assert 69 < RF.t_ph(RF.psat(40), RF.h_v(0) + w) < 72        # discharge ~70.6 °C
assert abs(RF.t_of_hsat(RF.h_air(5.0, 100.0)) - 5.0) < 0.2  # saturated air round trip
print("R32 and moist air ok")

# R290 (CoolProp / NIST): 0.4745 MPa at 0 °C, 1.3694 MPa at 40 °C, h_l(0) 200.0, h_v(0) 574.9 kJ/kg; a parameter set
# picks it with "_fluid", the default stays R32
RF.use_fluid("R290")
assert abs(RF.psat(0) - 0.4745) < 0.002 and abs(RF.psat(40) - 1.3694) < 0.005 and abs(RF.tsat(1.3694) - 40) < 0.05
assert abs(RF.h_l(0) - 200.0) < 0.5 and abs(RF.h_v(0) - 574.9) < 0.5
RF.use_fluid(None)
assert abs(RF.psat(0) - 0.8131) < 0.001
b32 = RF.heating({**RF.defaults()}, 40, 35.0, 15.0, 2.0, 85.0)
b290 = RF.heating({**RF.defaults(), "_fluid": "R290", "V": RF.defaults()["V"] * 1.75}, 40, 35.0, 15.0, 2.0, 85.0)
assert b290.p_dis < 0.6 * b32.p_dis and b290.t_dis < b32.t_dis - 15, (b32, b290)   # propane: low pressure, cool discharge
assert 0.8 < b290.heat_kw / b32.heat_kw < 1.25, (b32, b290)                  # ~0.57× volumetric capacity
assert abs(RF.psat(0) - 0.8131) < 0.001                                     # heating() restores the caller's set
print("R290 ok")

p = RF.defaults()
a = RF.heating(p, 30, 30.0, 15.0, 5.0, 85.0)
assert 2.0 < a.heat_kw < 6.0 and 0.4 < a.power_kw < 1.8, a
assert abs(a.outlet - (30.0 + a.heat_kw / (15.0 * RF.CW))) < 1e-9          # the water's energy balance
assert a.t_evap < 5.0 < 30.0 < a.t_cond and a.t_liquid <= a.t_cond
b = RF.heating(p, 45, 30.0, 15.0, 5.0, 85.0)
assert b.heat_kw > a.heat_kw and b.power_kw > a.power_kw and b.t_cond > a.t_cond     # faster: more of both
c = RF.heating(p, 30, 30.0, 15.0, -7.0, 85.0)
assert c.heat_kw < a.heat_kw and c.heat_kw / c.power_kw < a.heat_kw / a.power_kw     # colder: less heat, lower COP
d = RF.heating(p, 30, 45.0, 15.0, 5.0, 85.0)
assert d.heat_kw / d.power_kw < a.heat_kw / a.power_kw                                # warmer water: lower COP
hz = RF.hz_for_heat(p, a.heat_kw, 30.0, 15.0, 5.0, 85.0)
assert abs(hz - 30) < 0.5, hz
assert RF.hz_for_heat(p, 50.0, 30.0, 15.0, 5.0, 85.0) is None
print("cycle physics ok")

rows = [{"f": 20, "out": 2.0, "inlet": 28, "lpm": 12, "rh": 90}, {"f": 50, "out": 9.0, "inlet": 33, "lpm": 18, "rh": 80}]
env = RF.envelope(rows)
assert RF.inside(env, f=30, out=5.0) and not RF.inside(env, f=60) and not RF.inside(env, out=-5.0)
assert abs(HY.pump_kw(17.5) - 0.0212) < 0.001 and HY.pump_kw(0) == 0.0    # + 7 W standby (refrigerant) = the measured 28 W
assert abs(HY.dp_internal_kpa(14.3) - 12.0) < 1e-9
print("envelope and hydraulics ok")

# the fit recovers known parameters from synthetic steady periods (noise-free sensors, perturbed start)
truth = RF.defaults()
truth.update(eta=0.82, e2=0.4, ksh=0.005, uaw=4.0, uae=0.4, flat=0.4, sub=0.25, sh=1.0, kinv=0.06)
rnd = random.Random(1)
syn = []
for _ in range(40):
    hz, t_air, ret, lpm, rh = rnd.uniform(19, 55), rnd.uniform(-5, 12), rnd.uniform(26, 38), rnd.uniform(11, 19), rnd.uniform(70, 95)
    pt = RF.heating(truth, hz, ret, lpm, t_air, rh)
    syn.append({"f": hz, "inlet": ret, "lpm": lpm, "out": t_air, "rh": rh, "pel": pt.power_kw + HY.pump_kw(lpm), "q": pt.heat_kw,
                "flow": pt.outlet, "php": (pt.p_dis - RF.G) * 1000.0, "pipe": pt.t_evap + truth["offe"],
                "eva": RF.tsat(pt.p_suc) + truth["sh"] + truth["offe"], "hex": pt.outlet + truth["offh"],
                "ipipe": pt.t_liquid + truth["offl"], "dis": pt.t_dis - truth["offd"],
                "ipm": t_air + truth["ipa"] + truth["ipr"] * 1000 * pt.p_inv})
start = dict(truth); start.update(eta=0.7, e2=0.25, ksh=0.003, uaw=3.0, uae=0.5, flat=0.3, kinv=0.04)
before = FIT.score(start, syn)
got, cost = FIT.fit(syn, start, iters=8)
after = FIT.score(got, syn)
assert after["power_rms"] < 0.25 * before["power_rms"] and after["power_rms"] < 0.02, (before, after)
assert after["heat_rms"] < 0.25 * before["heat_rms"] + 1e-3, (before, after)
assert abs(got["eta"] - truth["eta"]) < 0.08 and abs(got["uae"] - truth["uae"]) < 0.08, got
print(f"fit recovers synthetic parameters ok (power rms {before['power_rms'] * 1000:.0f} → {after['power_rms'] * 1000:.1f} W, "
      f"η {got['eta']:.3f} vs 0.82, coil UA {got['uae']:.3f} vs 0.40)")
s = FIT.sample_rows([{"out": t} for t in range(-10, 20)], n=12)
assert len(s) <= 12 and min(r["out"] for r in s) < 0 and max(r["out"] for r in s) >= 12
# every valid 5-minute period: off (standby + pump only), partly running (the running share), running: same length
row = dict(syn[0]); full = RF.residuals(truth, row, HY.pump_kw(row["lpm"]))
part = RF.residuals(truth, {**row, "frac": 0.5, "pel": 0.5 * row["pel"] + 0.5 * RF.STANDBY_KW, "q": 0.5 * row["q"]}, HY.pump_kw(row["lpm"]))
off = RF.residuals(truth, {**row, "frac": 0.0, "pel": RF.STANDBY_KW}, 0.0)
assert len(full) == len(part) == len(off) and abs(off[0]) < 1e-9 and max(abs(v) for v in off[1:]) == 0, (off, part)
assert abs(part[1]) < 1e-6, part                      # half the heat in half a period
print("all valid periods (off, partly running) ok")
print("refrigerant model ok")
