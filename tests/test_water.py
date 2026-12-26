"""The heating water as a node (0.26): water_step (energy balance, steady state, cooling after a stop), the fit of
its heat capacity from starts and stops in 5-minute data, and the plan with the water as a state."""
import math, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
import importlib
M = importlib.import_module("wpo.models.house_model")
from unit_fixture import DefaultUnit  # noqa: E402
F = importlib.import_module("wpo.models.fit"); WL = importlib.import_module("wpo.models.water_loop_fit")
O = importlib.import_module("wpo.plan.optimizer")

p = M.Params(heat_loss=0.22, thermal_mass=25.0, mass_coupling=2.7, internal_heat_gain=1.0, emitter_u=0.108, emitter_n=1.4, water_mass=0.2, unit=DefaultUnit(qmin=2.3, qmin_out=0.08))

# water_step: the energy balance holds; at the steady excess nothing changes; without a mass the old model
x = 4.0
x2, qr = M.water_step(p, x, 3.0, 0.25)
assert abs(3.0 * 0.25 - qr * 0.25 - p.water_mass * (x2 - x)) < 1e-9           # heat in = room + stored
xs = M.water_steady(p, 3.0)
assert abs(M.water_step(p, xs, 3.0, 0.25)[0] - xs) < 1e-6 and abs(M.emit(p, xs) - 3.0) < 1e-9
xe = 4.0                                                                         # against a fine Euler integration
for _ in range(15):
    xe += (3.0 - M.emit(p, xe)) / p.water_mass / 60
assert abs(xe - x2) < 0.1, (xe, x2)
x_off, q_off = M.water_step(p, 11.0, 0.0, 0.5)                                   # a stop: the radiators keep heating
assert 0 < x_off < 11.0 and q_off > 0.5
p0 = M.Params(**{**p.as_dict(), "water_mass": 0.0})                             # unset: the default capacity, never "at once"
assert M.water_step(p0, 2.0, 3.0, 0.25) == M.water_step(M.Params(**{**p.as_dict(), "water_mass": M.WATER_MASS_DEFAULT}), 2.0, 3.0, 0.25)

# the Water loop fit: synthetic 5-minute data with a known capacity (the flow along the whole series)
rnd = random.Random(3)
rows, t, x = [], 21.0, 8.0
for k in range(6 * 288):
    off = (k % 72) < 6                                                           # 30 min off every 6 h
    q = 0.0 if off else 3.0
    x2, qr = M.water_step(p, x, q, 1 / 12)
    flow = t + x2
    rows.append({"ts": 1_700_000_000 + k * 300, "room": t, "q": q, "flow": None if off else round(flow + rnd.gauss(0, 0.05), 2),
                 "inlet": round(t + x2 - (0.0 if off else 2.5) + rnd.gauss(0, 0.05), 2), "flow_min": None, "f": 0 if off else 20})
    x = x2
for r, nxt in zip(rows, rows[1:]):                                               # the return after a stop: the mean water
    if r["q"] == 0 and nxt["q"] > 0:
        nxt["inlet"] = round(nxt["room"] + (nxt["flow"] - nxt["room"]) - 1.2, 2)
wm = WL.fit_water_loop(rows, M.Params(**{**p.as_dict(), "water_mass": 0.0}), p.emitter_n, False)
print("fit_water_loop:", {k: wm[k] for k in ("water_mass", "emitter_u_fitted", "rmse", "rmse_steady")})
assert wm["water_mass"] is not None and abs(wm["water_mass"] - 0.2) < 0.03 and wm["rmse"] < wm["rmse_steady"], wm
assert WL.fit_water_loop(rows[:200], M.Params(**{**p.as_dict(), "water_mass": 0.0}), p.emitter_n, False)["water_mass"] is None   # < 24 h

# the plan with the water: continuous heat, the water path physical (cools in off steps, warms after a start)
steps = [O.Step(ts=k * 900.0, dt_h=0.25, price=(0.20 if 16 <= k < 32 else 0.45), t_out=4.0, wind=10.0, irr=0.0,
                tmin=20.5, target=21.0, tmax=21.6, hmin=20.0, hmax=22.0) for k in range(64)]
s = O.Settings(min_on_steps=1, min_off_steps=1)
pl = O.optimise(p, s, steps, 21.0, False, 21.0, x0=3.0)
assert pl.ok, pl.message
ws = [r["water"] for r in pl.steps]
for a, b in zip(pl.steps, pl.steps[1:]):
    if b["q_set"] == 0 and a["water"] is not None:
        assert b["water"] <= a["water"] + 0.3, (a, b)                           # off: the water does not warm
print(f"plan with water: €{pl.cost:.2f}, {pl.starts} starts, water {min(ws):.1f}-{max(ws):.1f} °C, "
      f"heat {sorted({round(r['q_set'], 1) for r in pl.steps if r['q_set'] > 0})[:8]}")
assert sum(pl.energy_heat for _ in [0]) > 0 and min(r["t_room"] for r in pl.steps) > 19.9
pl0 = O.optimise(p0, s, steps, 21.0, False, 21.0)
assert pl0.ok and all(r["water"] is not None for r in pl0.steps)
print("water tests ok")

# a plan made during a step that has begun keeps on/off in it (no 4-minute runs after a late plan)
cheap = [O.Step(ts=k * 900.0, dt_h=0.25, price=(0.05 if k < 2 else 0.60), t_out=4.0, wind=10.0, irr=0.0, tmin=20.5,
                target=21.0, tmax=21.6, hmin=20.0, hmax=22.0) for k in range(32)]
free = O.optimise(p, s, cheap, 20.7, False, 20.7, x0=2.0)
held = O.optimise(p, s, cheap, 20.7, False, 20.7, x0=2.0, hold_first=True)
assert free.ok and held.ok and free.steps[0]["q_set"] > 0 and held.steps[0]["q_set"] == 0, (free.steps[0], held.steps[0])
held_on = O.optimise(p, s, steps, 21.4, True, 21.0, x0=10.0, hold_first=True)
assert held_on.steps[0]["q_set"] > 0
print("hold first step ok")

# the live water excess (model.water_track) follows the heat delivered, not the hot water at the unit after a start
# (#101: 6.3 K in 15 min with a floor of 0.6 kWh/K and 1.06 kWh delivered read as 3.8 kWh stored)
floor = M.Params(water_mass=0.6, emitter_u=0.191, emitter_n=1.2)
x = 1.84
for heat, measured in ((3.56, 5.64), (4.58, 6.99), (4.61, 8.14)):
    x = M.water_track(floor, x, measured, heat, 5 / 60)
assert 0.8 < 0.6 * (x - 1.84) < 1.3, x                        # kWh in the store: about what was delivered
rad = M.Params(water_mass=0.175, emitter_u=0.191, emitter_n=1.2)
y = 5.0
for _ in range(60):                                            # steady heating: between the law and the reading
    y = M.water_track(rad, y, 9.5, 3.0, 5 / 60)
assert 9.4 < y < M.water_steady(rad, 3.0) + 0.05, y
assert M.water_track(floor, None, 7.0, 3.0, 0.0) == 7.0 and M.water_track(floor, 2.0, 7.0, None, 0.1) == 7.0   # no start value / heat
z = 2.0
for _ in range(72):                                            # a wrong emitter law: the reading wins in the end
    z = M.water_track(floor, z, 15.0, 3.0, 10 / 60)
assert z > M.water_steady(floor, 3.0) + 0.5, z
print("water track ok")
