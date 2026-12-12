"""End to end: mode shadow records what it would send and calls nothing; mode on calls the services."""
import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # reuses its stand-in HA and setup (does not run its main)


async def main():
    T.src.update({"water_target_set": "number.z1_request", "alt_sensor": "switch.alt"})
    hass, c = T.setup(T.fc)
    hass.states.set("number.z1_request", 35.0); hass.states.set("switch.alt", "off")
    c.live.update_target()
    await c.planner.async_replan()
    step = c.planner.current_step()
    assert step is not None
    # shadow: a would-send, no service call
    c.settings["mode"] = "shadow"
    c.steer.target_now = 20.0                                   # a big step: decided at once
    c.live._control(time.time(), step)
    await asyncio.sleep(0)
    assert hass.services.calls == [] and c.live.control_last and not c.live.control_last[0]["sent"], (hass.services.calls, c.live.control_last)
    # on: the water target is written to the configured number entity
    c.settings["mode"] = "on"
    c.live._control(time.time(), step)
    await asyncio.sleep(0)
    assert ("number", "set_value", {"entity_id": "number.z1_request", "value": 20.0}) in hass.services.calls, hass.services.calls
    # item switched off: nothing more for it
    hass.services.calls.clear(); c.settings["control_target"] = False; c.steer.target_now = 40.0
    c.live._control(time.time() + 1000, step)
    await asyncio.sleep(0)
    assert not [x for x in hass.services.calls if x[0] == "number"], hass.services.calls
    print("control live tests ok")


asyncio.run(main())
