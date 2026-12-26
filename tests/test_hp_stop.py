"""Stop in off steps: the heat pump (and its pump) switched off in a planned off step once the compressor has
stopped, on again before heating; only what it switched off itself; never with a hot-water tank."""
import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T
import importlib
O = importlib.import_module("wpo.plan.plan_types")


async def main():
    T.src.update({"heatpump_switch": "switch.hp", "dhw_installed": "binary_sensor.tank", "water_target_set": "number.z1"})
    hass, c = T.setup(T.fc)
    st = hass.states
    st.set("switch.hp", "on"); st.set("binary_sensor.tank", "off"); st.set("number.z1", 30.0)
    c.live.update_target()
    await c.planner.async_replan()
    c.settings["mode"] = "on"
    hp = lambda: [x for x in hass.services.calls if x[2].get("entity_id") == "switch.hp"]

    async def tick():
        c.live.update_target(); await asyncio.sleep(0)

    def plan(q):
        for s in c.planner.plan.steps:
            s["q_set"], s["mode"] = (q, "normal") if q > 0 else (0.0, "off")

    assert c.planner.opt_settings().off_kw == O.OFF_KW_STOPPED           # the plan prices off steps at the idle unit
    # heating: nothing
    await tick()
    assert hp() == [], hp()
    # planned off, the compressor still running: wait
    plan(0)
    await tick()
    assert hp() == [] and "running" in (c.pump.hp_reason or "") or hp() == [], (hp(), c.pump.hp_reason)
    # compressor stopped: switched off
    st.set("sensor.freq", 0); st.set("sensor.hp_heat", 0, {"unit_of_measurement": "W"})
    await tick()
    assert hp()[-1][1] == "turn_off" and c.hp_off_by_us, (hp(), c.pump.hp_reason)
    st.set("switch.hp", "off")
    c.live.controller.sent["hp"] = (time.time() - 120, False)        # past the dwell
    await tick()
    assert hp()[-1][1] == "turn_off" and len(hp()) == 1
    # heating planned within the lead: switched on again (past the min off time)
    c.live.heating.stop = time.time() - 3600
    plan(3.0)
    await tick()
    assert hp()[-1][1] == "turn_on" and len(hp()) == 2, (hp(), c.pump.hp_reason)
    st.set("switch.hp", "on")
    c.live.controller.sent["hp"] = (time.time() - 120, True)
    await tick()
    assert not c.hp_off_by_us and len(hp()) == 2
    # switched off by hand (not by us): heating does not switch it on
    st.set("switch.hp", "off"); c.live.controller.sent.pop("hp")
    await tick()
    assert len(hp()) == 2, hp()
    st.set("switch.hp", "on")
    # a hot-water tank: never off, and the off steps keep the pump's price
    st.set("binary_sensor.tank", "on")
    plan(0)
    await tick()
    assert len(hp()) == 2 and c.planner.opt_settings().off_kw == c.pump.off_step_kw(False), hp()
    st.set("binary_sensor.tank", "off")
    # the stop switched off by the user while stopped: on again
    c.live.controller.sent["hp"] = (time.time() - 120, True)
    await tick()
    assert hp()[-1][1] == "turn_off"; st.set("switch.hp", "off"); c.live.controller.sent["hp"] = (time.time() - 120, False)
    c.settings["control_hp_off"] = False
    await tick()
    assert hp()[-1][1] == "turn_on" and c.planner.opt_settings().off_kw == c.pump.off_step_kw(False), hp()
    # stopped again; then no plan (a restart): left off during the grace period, on only after it
    c.settings["control_hp_off"] = True; st.set("switch.hp", "on"); plan(0)
    c.live.controller.sent["hp"] = (time.time() - 120, True)
    await tick()
    assert hp()[-1][1] == "turn_off"; st.set("switch.hp", "off"); c.live.controller.sent["hp"] = (time.time() - 120, False)
    n = len(hp()); saved = c.planner.plan; c.planner.plan = None
    await tick()
    assert len(hp()) == n and "no plan yet" in c.pump.hp_reason, (hp(), c.pump.hp_reason)
    c.pump._no_plan_since -= 16 * 60
    await tick()
    assert hp()[-1][1] == "turn_on" and "no plan" in c.pump.hp_reason, (hp(), c.pump.hp_reason)
    st.set("switch.hp", "on"); c.planner.plan = saved
    c.live.controller.sent["hp"] = (time.time() - 120, True)
    # the defrost state unknown (just after a restart) does not switch a stopped heat pump on
    await tick()
    assert hp()[-1][1] == "turn_off"; st.set("switch.hp", "off"); c.live.controller.sent["hp"] = (time.time() - 120, False)
    st.set("switch.defrost_routine", "unknown"); n = len(hp())
    await tick()
    assert len(hp()) == n, (hp(), c.pump.hp_reason)
    st.set("switch.defrost_routine", "off"); st.set("switch.hp", "on")
    # shadow mode: nothing sent
    st.set("switch.hp", "on"); c.settings["control_hp_off"] = True; c.settings["mode"] = "shadow"
    c.live.controller.sent["hp"] = (time.time() - 120, True); n = len(hp())
    await tick()
    assert len(hp()) == n and c.planner.opt_settings().off_kw == c.pump.off_step_kw(False)
    print("stop in off steps tests ok")


asyncio.run(main())
