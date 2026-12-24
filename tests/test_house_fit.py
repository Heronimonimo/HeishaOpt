"""The House model's fit from a normal house (models/house_fit.py): the true house with enough days, a sensible one with few
or odd ones; wind only adds heat loss and sun only gives heat. Run: python tests/test_house_fit.py"""
import importlib, math, os, random, sys, time, types
ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [ROOT]; sys.modules["wpo"] = pkg
F = importlib.import_module("wpo.models.fit"); M = importlib.import_module("wpo.models.house_model")
HF = importlib.import_module("wpo.models.house_fit")


def rows_of(true, days, seed=1, noise=0.02, wind_sign=1.0, heat_on=True):
    """A thermostat-heated house in winter, the room simulated with the true parameters. wind_sign -1: the recorded wind is
    high when the true one is low."""
    random.seed(seed)
    out, t, tm, fs = [], 20.5, 20.5, None
    t0 = 1_700_000_000 // 86400 * 86400
    for h in range(24 * days):
        ts, hod = t0 + 3600 * h, h % 24
        to = 5 + 3 * math.sin((hod - 9) / 24 * 2 * math.pi) + 4 * math.sin(h / 60) + random.gauss(0, 0.3)
        wind = max(0.0, 15 + 12 * math.sin(h / 31) + random.gauss(0, 2))
        irr = max(0.0, 300 * (0.6 + 0.4 * math.sin(h / 47)) * math.sin((hod - 8) / 9 * math.pi)) if 8 <= hod <= 17 else 0.0
        fs = M.smooth_irr(fs, irr, 1.0)
        q = max(0.0, min(7.0, 0.2 * (20.5 - to) + 3 * (20.7 + 0.4 * math.sin(h / 17) - t) - 0.5)) if heat_on else 0.0
        out.append(dict(ts=ts, room=round(t + random.gauss(0, noise), 2), out=to, wind=wind if wind_sign > 0 else 30 - wind,
                        irr=irr, q=q, pel=q / 4, dhw=0.0, flow=30.0))
        tn = M.room_step(true, t, q, to, wind, irr, 1.0, fs, tm, M.local_hour(ts + 1800))
        tm = M.mass_step(tm, tn, 1.0)
        t = tn
    return out


def fit(rows):
    return F.fit_all(rows, M.Params(emitter_u=0.0))


true = M.Params(heat_loss=0.26, heat_loss_wind=0.0013, thermal_mass=18.0, mass_coupling=3.0, sun_heat_gain=0.003,
                sun_heat_gain_slow=0.003, internal_heat_gain=0.6, internal_heat_gain_c1=-0.2)
r = fit(rows_of(true, 40))
p = r.params
print("40 days:", {k: round(v, 4) for k, v in p.items()}, "R2", round(r.house_r2, 2), r.message)
assert r.ok and abs(p["heat_loss"] - 0.26) < 0.03 and abs(p["thermal_mass"] - 18) < 3 and abs(p["mass_coupling"] - 3) < 1, p
assert abs(2 * p["sun_heat_gain"] - 0.006) < 0.002 and r.house_r2 > 0.8 and r.house_rmse_24h < 0.1, (p, r.house_r2)
assert 0 < r.stderr["heat_loss"] < 0.05 and set(r.stderr) >= {"heat_loss", "heat_loss_wind", "thermal_mass", "mass_coupling",
                                                              "internal_heat_gain", "sun_heat_gain", "sun_heat_gain_slow"}
assert p["internal_heat_gain_c2"] == p["internal_heat_gain_s2"] == 0.0     # one wave a day

# a few days: a fit, near the normal house, less certain than with 40 days
r3 = fit(rows_of(true, 4))
print("4 days:", {k: round(v, 4) for k, v in r3.params.items()}, "+-", round(r3.stderr["heat_loss"], 3))
assert r3.ok and 0.1 < r3.params["heat_loss"] < 0.4 and r3.stderr["heat_loss"] > r.stderr["heat_loss"], r3.message
assert not fit(rows_of(true, 2)).ok                                      # below house_min_hours

# wind and sun keep their sign, also when the data ask otherwise
bad = M.Params(**{**true.as_dict(), "sun_heat_gain": -0.004, "sun_heat_gain_slow": -0.004})
rb = fit(rows_of(bad, 40, wind_sign=-1.0))
print("wrong signs in the data:", {k: round(v, 5) for k, v in rb.params.items() if "sun" in k or "wind" in k})
assert rb.ok and rb.params["heat_loss_wind"] > 0 and rb.params["sun_heat_gain"] > 0 and rb.params["sun_heat_gain_slow"] > 0
assert rb.params["heat_loss_wind"] < p["heat_loss_wind"] and rb.params["sun_heat_gain"] < 0.3 * p["sun_heat_gain"], rb.params

# a window open on some evenings (the room 2 K lower for a few hours) hardly moves it
wo = rows_of(true, 40)
for d in (5, 14, 22, 31):
    for k in range(24 * d + 18, 24 * d + 22):
        wo[k]["room"] -= 2.0
rw = fit(wo)
assert rw.ok and abs(rw.params["heat_loss"] - p["heat_loss"]) < 0.03, (rw.params["heat_loss"], p["heat_loss"])

# gaps: a day with a missing reading leaves the window, predictions stop at a gap, the rest counts
gap = rows_of(true, 40)
for k in range(7, len(gap), 24 * 3):
    gap[k]["room"] = None
rg = fit(gap)
assert rg.ok and rg.hours_house < r.hours_house and abs(rg.params["heat_loss"] - 0.26) < 0.04, (rg.hours_house, rg.params)

# the prediction is the plan's own house model, step for step
import numpy as np
rs = rows_of(true, 5, noise=0.0)
tm = dict(zip((x["ts"] for x in rs), M.mass_rows(rs)))
rh = {x["ts"]: x["q"] for x in rs}
d = F._house_data(rs, F.heating_days(rs), tm, rh)
v = {"heat_loss": 0.26, "wind": 0.005, "thermal_mass": 18.0, "mass_coupling": 3.0, "sun": 0.006, "internal_heat_gain": 0.6,
     "wave_cos": -0.2, "wave_sin": 0.0}
got = HF._predict(d, np.array([30]), v, [])[0]
t, m, slow = rs[30]["room"], tm[rs[30]["ts"]], M.smooth_irr_rows(rs)
for j in range(24):
    x = rs[30 + j]
    t = M.room_step(true, t, x["q"], x["out"], x["wind"], x["irr"], 1.0, slow[30 + j], m, M.local_hour(x["ts"] + 1800))
    m = M.mass_step(m, t, 1.0)
    assert abs(t - got[j]) < 1e-9, (j, t, got[j])

t0 = time.perf_counter()
fit(rows_of(true, 60))
assert time.perf_counter() - t0 < 5.0
print("house fit tests ok")
