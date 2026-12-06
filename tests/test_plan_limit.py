"""*Power limit for the plan*: over the whole horizon each step's maximum output is capped so its expected
electricity (the plan's own model) fits; a step where not even the minimum load fits cannot run; live, the lower of
the two limits is in force."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
O = importlib.import_module("wpo.optimizer")
M = importlib.import_module("wpo.model")


async def _run():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    await c.async_replan()
    assert c.plan and c.plan.ok
    base = max(st["q_set"] for st in c.plan.steps)
    pel_base = max(st["p_el"] for st in c.plan.steps if st["q_set"] > 0)
    assert c.power_limit_w() == 0.0
    # a limit well below the plan's peak electricity: every step's maximum is capped and the plan stays under it
    lim_w = round(pel_base * 1000 * 0.7 / 50) * 50
    c.set_setting("power_limit_plan", float(lim_w))
    await c.async_replan()
    assert c._plan_limit_steps > 0, c._plan_limit_steps
    over = [st for st in c.plan.steps if st["q_set"] > 0 and st["p_el"] * 1000 > lim_w + 5]
    assert not over, [(st.get("ts"), st["q_set"], st["p_el"], st.get("q_max"), st.get("mode"), st.get("t_room"), st.get("target")) for st in over[:4]] + [lim_w]
    assert max(st["q_set"] for st in c.plan.steps) <= base + 1e-6
    # live: the lower of the two limits
    c.set_setting("power_limit", float(lim_w + 500))
    assert c.power_limit_w() == lim_w
    c.set_setting("power_limit", float(lim_w - 100))
    assert c.power_limit_w() == lim_w - 100
    c.set_setting("power_limit", 0.0)
    # a limit below the minimum load everywhere: nothing can run
    c.set_setting("power_limit_plan", 50.0)
    await c.async_replan()
    assert all(st["q_set"] == 0 for st in c.plan.steps), [st["q_set"] for st in c.plan.steps[:4]]
    c.set_setting("power_limit_plan", 0.0)
    print("plan power limit ok")

asyncio.run(_run())
