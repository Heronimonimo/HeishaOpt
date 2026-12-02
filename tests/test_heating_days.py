"""The house fit uses heating days only: a summer without heating must not change the fitted house."""
import importlib, math, os, random, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
M = importlib.import_module("wpo.model")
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
    out = 5 + 3 * math.sin(h / 24 * 2 * math.pi)
    q = max(0.0, min(6.0, 3.5 + 4 * (21.0 - T) + random.gauss(0, 0.6)))
    w = random.uniform(0, 30)
    rows.append({"ts": ts, "room": T + random.gauss(0, 0.01), "out": out, "wind": w, "irr": 0.0, "q": q})
    T = M.room_step(true, T, q, out, w, 0, 1.0); ts += 3600
hd = M.heating_days(rows)
assert len(hd) == 40 and min(hd) == 40, (len(hd), min(hd))
res, msgs, p = M.FitResult(), [], M.Params()
M._fit_house(rows, p, res, msgs)
print(f"fitted on heating days: C {p.thermal_mass:.1f} (true 32), loss {p.heat_loss:.3f} (true 0.21), gain {p.internal_gain:.2f} (true 1.1), 24 h rmse {res.house_rmse_24h:.3f}")
assert abs(p.thermal_mass - 32) < 3 and abs(p.heat_loss - 0.21) < 0.02 and abs(p.internal_gain - 1.1) < 0.3, msgs
# without the filter the summer pulls the fit away (the problem this solves)
hd_all = M.heating_days
M.heating_days = lambda rows: {int(r["ts"]) // 86400 for r in rows}
p2 = M.Params(); M._fit_house(rows, p2, M.FitResult(), [])
M.heating_days = hd_all
print(f"fitted on all days: C {p2.thermal_mass:.1f}, loss {p2.heat_loss:.3f}, gain {p2.internal_gain:.2f}")
assert abs(p2.heat_loss - 0.21) > abs(p.heat_loss - 0.21) or abs(p2.thermal_mass - 32) > abs(p.thermal_mass - 32)
print("heating-day fit tests ok")
