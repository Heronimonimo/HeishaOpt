"""The Water loop model: the water capacity and emitter law fitted together on 5-minute rows (the one fit), the
circuit as flow per pump rpm, the envelope, the live info (circuit shift, inside the range) and the stored state
(moved from "hydraulic" before 0.28 to "water_loop")."""
import asyncio, importlib, math, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
F = importlib.import_module("wpo.models.fit"); WL = importlib.import_module("wpo.models.water_loop_fit"); M = importlib.import_module("wpo.models.house_model"); HY = importlib.import_module("wpo.history.measured_history")

# synthetic 5-minute series from a known water node: capacity 0.2 kWh/K, U 0.16 kW/K^1.3, room 20.5, the heat pump
# switching between 3 kW (2 h) and off (1 h)
truth = M.Params(water_mass=0.2, emitter_u=0.16, emitter_n=1.3)
rows, x, ts = [], 12.0, 1.79e9
for k in range(12 * 24 * 3):
    q = 3.0 if (k // 12) % 3 != 2 else 0.0
    x2, _ = M.water_step(truth, x, q, 1 / 12)
    w = 20.5 + 0.5 * (x + x2)
    lpm = 14.0 if q > 0 else 14.0
    dt = q / (lpm * 4.18 / 60) if q > 0 else 0.0
    rows.append({"ts": ts + k * 300, "room": 20.5, "q": q, "flow": w + dt / 2, "inlet": w - dt / 2, "flow_min": w + dt / 2 - 0.1,
                 "dhw": 0.0, "lpm": lpm, "prpm": 1400.0})
    x = x2
start = M.Params(water_mass=0.1, emitter_u=0.11, emitter_n=1.3, loop_dt=[[0.0, 0.0], [3.0, 3.0 / (14 * 4.18 / 60)], [6.0, 6.0 / (14 * 4.18 / 60)]])
r = WL.fit_water_loop(rows, start, 1.3, True, False)
assert r["water_mass"] is not None and abs(r["water_mass"] - 0.2) < 0.05, r
assert abs(r["emitter_u"] * 12 ** r["emitter_n"] - 0.16 * 12 ** 1.3) / (0.16 * 12 ** 1.3) < 0.15, r   # output at 12 K
assert r["emitter_n"] == 1.3 and r["emitter_n_ok"], r                                # the radiators' exponent recovered (±0.1)
r1 = WL.fit_water_loop([{**x} for x in rows], M.Params(**{**start.as_dict(), "emitter_n": 1.0}), 1.0, True, False)
assert r1["n_scores"][1.0] > r1["n_scores"][1.3], r1                       # a fancoil exponent fits worse
c = HY.circuit_ratio(rows)
assert abs(c["lpm_per_krpm"] - 10.0) < 0.01 and c["n"] > 24, c
env = HY.envelope(rows)
assert env["lpm"] == [14.0, 14.0] and env["days"] > 2.9, env
print(f"water loop fit ok (capacity {r['water_mass']} vs 0.2, U {r['emitter_u']} at n {r['emitter_n']} vs 0.16 at 1.3)")

async def _run():
    saved = dict(T.src); T.src.update(pump_speed="sensor.prpm")
    hass, co = T.setup(T.fc)
    assert co.pump.water_loop_info()["status"].startswith("not fitted")
    co.local_fit.water_loop = {"water_mass": 0.2, "emitter_u": 0.16, "emitter_n": 1.3, "rmse": 0.4,
                    "hours": 40, "circuit": c, "envelope": {"lpm": [10, 18], "outlet": [25, 40], "inlet": [22, 36]},
                    "fitted_at": _t.time()}
    hass.states.set("sensor.prpm", 1400); hass.states.set(T.src["pump_flow"], 17.0)
    info = co.pump.water_loop_info()
    assert info["circuit_now"]["changed"] is True and info["circuit_now"]["shift"] > 0.1, info   # 17/1.4 = 12.1 vs 10
    hass.states.set(T.src["pump_flow"], 14.0)
    assert co.pump.water_loop_info()["circuit_now"]["changed"] is False
    d = co._stored()
    assert d["water_loop"]["water_mass"] == 0.2 and "hydraulic" not in d
    assert "U 0.16 at n 1.3" in co.pump.water_loop_info()["status"]
    old = {k: v for k, v in d.items() if k != "water_loop"} | {"hydraulic": {"water_mass": 0.18}}   # before 0.28
    co._store.data = old
    co.local_fit.water_loop = None
    await co.async_load()
    assert co.local_fit.water_loop == {"water_mass": 0.18}, co.local_fit.water_loop
    T.src.clear(); T.src.update(saved)
    print("water loop info ok")
asyncio.run(_run())
