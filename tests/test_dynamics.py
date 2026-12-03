"""fit_dynamics: the air capacity, mass coupling and internal gains from 5-minute data, with the weather terms of the
hourly fit fixed; used only when it beats the hourly values on the check days."""
import math, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
import importlib
F = importlib.import_module("wpo.fit")
M = importlib.import_module("wpo.model")

true = M.Params(heat_loss=0.22, heat_loss_wind=0.002, thermal_mass=30.0, mass_coupling=4.0, internal_gain=0.6,
                sun_gain=0.02, sun_gain_slow=-0.018)
rnd = random.Random(5)
rows, t, tm, sl = [], 21.0, 21.0, None
for k in range(8 * 288):                                  # 8 days of 5 minutes: heat on/off blocks, a daily cycle
    h = (k * 5 / 60) % 24
    out = 4 + 4 * math.sin((h - 9) / 24 * 2 * math.pi)
    irr = max(0.0, 300 * math.sin((h - 8) / 9 * math.pi)) if 8 <= h <= 17 else 0.0
    q = 0.0 if (k // 30) % 4 == 3 else (3.2 if t < 21.2 else 2.6)
    rows.append({"ts": 1_700_000_000 + k * 300, "room": round(t + rnd.gauss(0, 0.02), 3), "out": out, "wind": 10.0,
                 "irr": irr, "q": q, "boiler": None})
    sl = M.smooth_irr(sl, irr, 1 / 12)
    t = M.room_step(true, t, q, out, 10.0, irr, 1 / 12, sl, tm)
    tm = M.mass_step(tm, t, 1 / 12)
hourly = M.Params(**{**true.as_dict(), "thermal_mass": 22.0, "mass_coupling": 2.0, "internal_gain": 1.0})
dy = F.fit_dynamics(rows, hourly)
print("fit_dynamics:", {k: (round(v, 3) if isinstance(v, float) else v) for k, v in dy.items()})
assert dy["used"] and dy["check_rmse_5min"] < dy["check_rmse_hourly"]
assert abs(dy["internal_gain"] - 0.6) < 0.2 and abs(dy["thermal_mass"] - 30) < 8 and abs(dy["mass_coupling"] - 4) < 2, dy
# the hourly values already right: not used (no gain)
dy2 = F.fit_dynamics(rows, true)
assert dy2 is not None and not dy2["used"], dy2
# too few rows: None
assert F.fit_dynamics(rows[:500], hourly) is None
# applying: the live bias is kept after a 60-day fit, but starts again from 0 when the 5-minute values are used
hass, c = T.setup(T.fc)
c.observer.bias_kw = -0.3
c.fit = F.FitResult(ok=True, params={"heat_loss": 0.22})
assert c.apply_fit() and c.observer.bias_kw == -0.3
c.fit = F.FitResult(ok=True, params={"thermal_mass": 30.0, "mass_coupling": 4.0, "internal_gain": 0.6}, dynamics={"used": True})
assert c.apply_fit() and c.observer.bias_kw == 0.0 and c.settings["p_thermal_mass"] == 30.0
print("dynamics tests ok")
