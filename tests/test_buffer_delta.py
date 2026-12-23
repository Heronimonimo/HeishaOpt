"""A buffer tank (TOP99) with its delta (TOP113): the heat pump adds the delta and a fixed 2 K to the water target it is given (#89)."""
import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # reuses its stand-in HA and setup (does not run its main)

PRE = "panasonic_heat_pump_main_"
Z1, DELTA, TANK = f"number.{PRE}z1_heat_request_temp", f"number.{PRE}buffer_tank_delta", f"switch.{PRE}buffer_installed"


async def main():
    T.src.update({"water_target_set": Z1})
    hass, c = T.setup(T.fc)
    hass.states.set(Z1, 30.0)
    c.live.update_target()
    await c.planner.async_replan()
    step = c.planner.current_step()
    c.settings["mode"], c.settings["target_low"], c.settings["flow_max"] = "on", 20.0, 45.0
    t = time.time() + 5000

    async def sent(at, target):
        hass.services.calls.clear(); c.steer.target_now = target
        c.live._control(at, step); await asyncio.sleep(0)
        return [x[2]["value"] for x in hass.services.calls if x[2].get("entity_id") == Z1]

    # no buffer entities, or no buffer tank: the target as it is, whatever the delta says
    assert c.heishamon.buffer_offset() == 0.0 and await sent(t, 33.0) == [33.0]
    hass.states.set(TANK, "off"); hass.states.set(DELTA, 5)
    assert c.heishamon.buffer_offset() == 0.0 and c.planner.target_settings().t_low == 20.0
    curve = c.heat_curve.compute(); rules = c.heat_curve.rules_curve()[0]

    # a buffer tank: the target sent is the delta + 2 K lower, and the change of scale is nobody else's change (no pause)
    hass.states.set(Z1, 33.0); hass.states.set(TANK, "on")
    assert c.heishamon.buffer_offset() == 7.0
    assert await sent(t + 1000, 33.0) == [26.0] and not c.live.controller.paused
    hass.states.set(Z1, 26.0)
    assert c.live._target_followed() == 33.0
    assert await sent(t + 2000, 33.0) == [] and not c.live.controller.paused     # taken: nothing more to send
    # someone else's change is still seen
    hass.states.set(Z1, 35.0)
    assert await sent(t + 3000, 33.0) == [] and "target" in c.live.controller.paused
    c.live.controller.resume(t + 3000)
    # limits: never below 20 °C on the heat pump, never above the maximum with the delta added
    assert c.planner.target_settings().t_low == 27.0
    assert await sent(t + 4000, 20.0) == [20.0]
    hass.states.set(Z1, 20.0)
    assert await sent(t + 5000, 60.0) == [38.0]

    # the heating curve and the fallback rules' curve: 7 K lower, at least 20 °C
    c2, r2 = c.heat_curve.compute(), c.heat_curve.rules_curve()[0]
    assert abs(c2.w_warm - max(20.0, curve.w_warm - 7)) < 0.01 and abs(c2.w_cold - max(20.0, curve.w_cold - 7)) < 0.01, (curve, c2)
    assert all(abs(b[1] - max(20.0, a[1] - 7)) < 0.01 for a, b in zip(rules, r2)), (rules, r2)

    # HeishaMon away: the last known delta counts
    hass.states.set(TANK, "unavailable"); hass.states.set(DELTA, "unavailable")
    assert c.heishamon.buffer_offset() == 7.0 and c.heishamon.buffer_seen == "ok"

    # a buffer tank, its delta not read yet after a start: no target until it is; its entity disabled: a repair issue
    c.heishamon._buffer_k = None; hass.states.set(TANK, "on"); hass.states.set(DELTA, "unknown")
    c._started = t + 6000
    assert await sent(t + 6010, 34.0) == [] and c.heishamon.buffer_seen == "wait"
    from homeassistant.helpers import issue_registry as ir
    issues = lambda: [i[1] for i in getattr(ir, "ISSUES", [])]
    assert "buffer_delta_unknown" not in issues()
    c.live.controller = type(c.live.controller)()
    assert await sent(t + 6000 + 700, 34.0) == [32.0]                             # 10 minutes at most
    hass.states.set(DELTA, 3); hass.states.set(Z1, 34.0)
    assert await sent(t + 9000, 34.0) == [29.0] and "buffer_delta_unknown" not in c.live._zone1_open
    c.heishamon._buffer_k = None; hass.states.remove(DELTA) if hasattr(hass.states, "remove") else hass.states.d.pop(DELTA)
    await sent(t + 12000, 34.0)
    assert c.heishamon.buffer_seen == "missing" and "buffer_delta_unknown" in c.live._zone1_open
    # in shadow too (nothing sent), and gone once the delta is there
    hass.states.set(DELTA, 5); await sent(t + 13000, 34.0)
    assert "buffer_delta_unknown" not in c.live._zone1_open
    c.settings["mode"] = "shadow"; c.heishamon._buffer_k = None; hass.states.d.pop(DELTA)
    assert await sent(t + 14000, 34.0) == [] and "buffer_delta_unknown" in c.live._zone1_open
    print("buffer delta tests ok")


asyncio.run(main())
