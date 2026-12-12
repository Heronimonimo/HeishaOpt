"""*Power limit for the plan*: over the whole horizon each step's maximum output is capped so its expected
electricity (the plan's own model) fits; a step where not even the minimum load fits cannot run; live, the lower of
the two limits is in force."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
O = importlib.import_module("wpo.plan.optimizer")
M = importlib.import_module("wpo.models.house_model")


async def _run():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    await c.planner.async_replan()
    assert c.planner.plan and c.planner.plan.ok
    base = max(st["q_set"] for st in c.planner.plan.steps)
    pel_base = max(st["p_el"] for st in c.planner.plan.steps if st["q_set"] > 0)
    assert c.planner.power_limit_w() == 0.0
    # a limit well below the plan's peak electricity: every step's maximum is capped and the plan stays under it
    lim_w = round(pel_base * 1000 * 0.7 / 50) * 50
    c.set_setting("power_limit_plan", float(lim_w))
    await c.planner.async_replan()
    assert c.planner._plan_limit_steps > 0, c.planner._plan_limit_steps
    over = [st for st in c.planner.plan.steps if st["q_set"] > 0 and st["p_el"] * 1000 > lim_w + 5]
    assert not over, [(st.get("ts"), st["q_set"], st["p_el"], st.get("q_max"), st.get("mode"), st.get("t_room"), st.get("target")) for st in over[:4]] + [lim_w]
    assert max(st["q_set"] for st in c.planner.plan.steps) <= base + 1e-6
    capped = [st for st in c.planner.plan.steps if st.get("q_limit") is not None]
    assert capped and all(st["q_set"] <= st["q_limit"] + 1e-6 and st["hz_limit"] is not None for st in capped), capped[:2]
    assert all(st.get("q_limit") is None for st in c.planner.plan.steps if st not in capped)
    for st in capped:                                    # the graphs: conditions' max (grey) vs the limit's (orange)
        assert st["q_max_cond"] >= st["q_limit"] - 1e-6 and st["hz_max"] >= st["hz_limit"], st
        assert st["p_el_limit"] is not None and st["p_el_limit"] <= lim_w / 1000 + 0.005, st
        assert st["p_el_max"] is None or st["p_el_max"] > lim_w / 1000, st
    # live: the lower of the two limits
    c.set_setting("power_limit", float(lim_w + 500))
    assert c.planner.power_limit_w() == lim_w
    c.set_setting("power_limit", float(lim_w - 100))
    assert c.planner.power_limit_w() == lim_w - 100
    c.set_setting("power_limit", 0.0)
    # a limit below the minimum load everywhere: nothing can run
    c.set_setting("power_limit_plan", 50.0)
    await c.planner.async_replan()
    assert all(st["q_set"] == 0 for st in c.planner.plan.steps), [st["q_set"] for st in c.planner.plan.steps[:4]]
    assert all(st["q_limit"] == 0 and st["hz_limit"] == 0 for st in c.planner.plan.steps)
    c.set_setting("power_limit_plan", 0.0)
    await c.planner.async_replan()
    assert all(st.get("q_limit") is None for st in c.planner.plan.steps)
    assert c.live.power_limit_heat() is None
    print("plan power limit ok")

asyncio.run(_run())
