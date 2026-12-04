"""The house fit uses heating days only: a summer without heating must not change the fitted house."""
import importlib, math, os, random, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
M = importlib.import_module("wpo.model")
F = importlib.import_module("wpo.fit")
true = M.Params(heat_loss=0.21, thermal_mass=32.0, internal_gain=1.1, sun_gain=0.0, sun_gain_slow=0.0, heat_loss_wind=0.002)
random.seed(3)
rows, T, ts = [], 21.0, 0
# 40 summer days: no heating, a 'different house' (windows open: heat loss doubled, extra gains)
summer = M.Params(**{**true.as_dict(), "heat_loss": 0.45, "internal_gain": 3.0})
for h in range(40 * 24):
    out = 18 + 5 * math.sin(h / 24 * 2 * math.pi)
    w = random.uniform(0, 30)
    rows.append({"ts": ts, "room": T, "out": out, "wind": w, "irr": 0.0, "q": 0.0}); T = M.room_step(summer, T, 0.0, out, w, 0, 1.0); ts += 3600
# 40 heating days: a simple thermostat around 21 with noise
T = 21.0
for h in range(40 * 24):
    out = 5 + 3 * math.sin(h / 24 * 2 * math.pi) + 4 * math.sin(h / (24 * 3.7) * 2 * math.pi)   # a daily cycle and weather
    q = max(0.0, min(6.0, 3.5 + 4 * (21.0 - T) + random.gauss(0, 0.6)))
    w = random.uniform(0, 30)
    rows.append({"ts": ts, "room": T + random.gauss(0, 0.01), "out": out, "wind": w, "irr": 0.0, "q": q})
    T = M.room_step(true, T, q, out, w, 0, 1.0); ts += 3600
hd = F.heating_days(rows)
assert len(hd) == 40 and min(hd) == 40, (len(hd), min(hd))
res, msgs, p = F.FitResult(), [], M.Params()
F._fit_house(rows, p, res, msgs)
print(f"fitted on heating days: C {p.thermal_mass:.1f} (true 32), loss {p.heat_loss:.3f} (true 0.21), gain {p.internal_gain:.2f} (true 1.1), 24 h rmse {res.house_rmse_24h:.3f}")
assert abs(p.thermal_mass - 32) < 3 and abs(p.heat_loss - 0.21) < 0.02 and abs(p.internal_gain - 1.1) < 0.3, msgs
# no wind history (a wind source without statistics, issue #2): the wind column is all zero; the fit leaves it out
nowind = [{**r, "wind": None} for r in rows]
res_nw, msgs_nw, p_nw = F.FitResult(), [], M.Params()
F._fit_house(nowind, p_nw, res_nw, msgs_nw)
assert "heat_loss" in res_nw.params and p_nw.heat_loss_wind == 0.0 and abs(p_nw.heat_loss - 0.21) < 0.06, (msgs_nw, p_nw.heat_loss)
assert any(m.startswith("house: no wind") for m in msgs_nw), msgs_nw
print(f"no wind: loss {p_nw.heat_loss:.3f}, C {p_nw.thermal_mass:.1f} ({msgs_nw[-1]})")
# without the filter the summer pulls the fit away (the problem this solves)
hd_all = F.heating_days
F.heating_days = lambda rows: {int(r["ts"]) // 86400 for r in rows}
p2 = M.Params(); F._fit_house(rows, p2, F.FitResult(), [])
F.heating_days = hd_all
print(f"fitted on all days: C {p2.thermal_mass:.1f}, loss {p2.heat_loss:.3f}, gain {p2.internal_gain:.2f}")
assert abs(p2.heat_loss - 0.21) > abs(p.heat_loss - 0.21) or abs(p2.thermal_mass - 32) > abs(p.thermal_mass - 32)
print("heating-day fit tests ok")

# heat-pump fits: Q_min must agree with the heat per Hz at the minimum frequency
tab = {"hz_c": 0.472, "hz_kw0": 0.0893, "hz_kw1": 0.0035}
pts = [[t, 32.0, 2.36] for t in (2, 5, 8, 9)]
bad = {"min_freq": 19.0, "hours": 40, "points": pts, "qmin": 3.58, "qmin_out": -0.142}       # the year-window fit
msgs = []; fixed = F._qmin_consistent(bad, tab, msgs)
q86 = fixed["qmin"] + fixed["qmin_out"] * 8.6
print(f"Q_min at 8.6 °C: fitted {3.58 - 0.142 * 8.6:.2f} kW → used {q86:.2f} kW ({msgs[0][:60]}...)")
assert abs(q86 - (0.472 + 19 * (0.0893 + 0.0035 * 8.6))) < 1e-9 and fixed["qmin_out"] > 0
good = {"min_freq": 19.0, "hours": 40, "points": pts, "qmin": 2.25, "qmin_out": 0.08}       # close to the line: kept
assert F._qmin_consistent(good, tab, [])["qmin"] == 2.25
# one window: the last n heating days (summer days without heating are skipped, so it reaches back further)
win = F.last_heating_days(rows, 10)
wd = {int(r["ts"]) // 86400 for r in win}
assert len(wd) == 10 and min(wd) == 70 and all(d in hd for d in wd), sorted(wd)
assert F.last_heating_days(rows, None) is rows and len(F.last_heating_days(rows, 500)) == 40 * 24   # all heating days
print("Q_min consistency ok")
