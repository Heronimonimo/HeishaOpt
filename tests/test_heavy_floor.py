"""The water and the floor live (p_water_mass, p_water_resistance): the room filter and the bias observer get the heat they give
off, not the heat pump's, with radiators as with a heavy floor, and the plan starts from the live store. Run: python tests/test_heavy_floor.py"""
import asyncio, importlib, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_coordinator_smoke as T  # noqa: E402  (stand-in HA, the package as "wpo")
M = importlib.import_module("wpo.models.house_model")


async def main(mass, res):
    hass, c = T.setup(T.fc)
    c.settings.update(p_water_mass=mass, p_water_resistance=res, p_emitter_u=0.25, p_emitter_n=1.2)
    seen = []
    keep, c.observer.sample = c.observer.sample, lambda ts, kw, out: (seen.append(kw), keep(ts, kw, out))
    c.live.update_target()
    await c.planner.async_replan()
    p = c.local_fit.params()
    assert c.planner.plan.ok, (c.planner.plan.message, c.plan_message)
    _h, c2 = T.setup(T.fc)                             # a restart: the store is carried on, an old one is not
    c2.live.water_x = c2.live._water_ts = None
    data = {"water": [7.5, T.time.time() - 600]}
    c2._store.data = data
    await c2.async_load()
    assert c2.live.water_x == 7.5, c2.live.water_x
    c2.live.water_x = c2.live._water_ts = None
    c2._store.data = {"water": [7.5, T.time.time() - 86400]}
    await c2.async_load()
    assert c2.live.water_x is None
    return p, seen[-1], c.live.water_x, c.live.house_heat_power, c.planner.plan


p, kw, x, heat, plan = asyncio.run(main(5.0, 1.0))
assert M.water_delay_h(p) > 3 and x is not None and abs(kw - M.emit(p, x)) < 1e-6, (kw, x, heat)
pr, kwr, xr, heatr, planr = asyncio.run(main(0.25, 0.0))
assert M.water_delay_h(pr) < 1 and abs(kwr - M.emit(pr, xr)) < 1e-6, (kwr, xr)       # radiators: the same rule, no split
assert x < xr or heat <= 0, (x, xr)                                                # the store is cooler than its water
on = [s for s in plan.steps if s["q"] > 0]
assert all(s["water"] <= s["flow"] + 1e-6 for s in on), "the water's mean above the outlet"
print(f"heavy floor live ok: {kw:.2f} kW from the floor at {x:.1f} K, heat pump {heat:.2f} kW")
