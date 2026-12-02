"""Test mode (identification): the plan is ignored and the test water target is sent as set, so a
controller can be tried from outside; safety stays in the integration: pulses below the outlet,
the maximum water temperature, switch-off on time, room, compressor."""
import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T0   # noqa: E402
C = T0.C


async def main():
    T0.src["water_target_set"] = "sensor.target_set"
    hass, c = T0.setup(T0.fc)
    c.settings.update(control_by="frequency", mode="on", soft_freq=19)
    await c.async_replan()
    for s in c.plan.steps:                                             # the plan says minimum load
        s["q_set"], s["mode"], s["tmin"], s["tmax"] = 2.2, "low", 20.0, 22.0   # (room range fixed: not the time of day)
        s["hmin"], s["hmax"] = 19.7, 22.3
    replans = []
    c._delayed_replan = lambda *a: replans.append(1)
    # the test target is sent as set, at once, without a new plan
    c.set_setting("test_target", 33.0); c.set_setting("test_mode", True)
    print("test:", c.target_now, c.target_reason, c.target_info["test"])
    assert c.target_now == 33 and c._kind == "testgap" and c.target_reason.startswith("test: water target 33"), c.target_reason
    c.set_setting("test_target", 31.0)
    assert c.target_now == 31 and c._replan_timer is None, (c.target_now, c._replan_timer)
    # the outlet moves: the target stays as set
    hass.states.set("sensor.outlet", 29.5); c.update_target()
    assert c.target_now == 31
    # never above the maximum water temperature
    c.set_setting("test_target", 55.0)
    assert c.target_now == int(c.settings["flow_max"]), c.target_now
    # more than 2 K below the outlet: at most 2 minutes, then 1 minute at the outlet
    c.set_setting("test_target", 27.0)
    assert c._kind == "testdeep" and c.target_now == 27, (c.target_now, c.target_reason)
    c._pulse.deep_since -= 125; c.update_target()
    print("deep pause:", c.target_now, c.target_reason)
    assert c._kind == "testpause" and c.target_now == 30, (c.target_now, c.target_reason)
    # the outlet reads 0.25 K lower (now 1.75 K above the target): still the pause, no flip to 27 (latched until 1.5 K)
    hass.states.set("sensor.outlet", 28.75); c.update_target()
    assert c._kind == "testpause" and c.target_now == 29, (c.target_now, c.target_reason)
    hass.states.set("sensor.outlet", 28.5); c.update_target()
    assert c._kind == "testgap" and c.target_now == 27, (c.target_now, c.target_reason)
    hass.states.set("sensor.outlet", 29.5)
    # a test frequency: frequency control steers to it, ignoring the plan's minimum load
    c.settings.update(test_freq=26.0); c.update_target()
    print("test freq:", c.target_now, c.target_reason, c.target_info["freq_wanted"])
    assert c.target_reason.startswith("test 26 Hz:") and c.target_info["freq_wanted"] == 26.0 and c.target_info["test"]["freq"] == 26.0
    assert c._kind in ("aimup", "await", "fhold"), c._kind
    c.settings.update(test_freq=0.0); c.update_target()
    assert c.target_reason.startswith("test: "), c.target_reason            # back to the test water target
    # switch-off: room out of range
    hass.states.set("sensor.room", 25.0); c.update_target()
    print("room:", c.settings["test_mode"], c.target_info["test"]["last_stop"], c.target_reason)
    assert c.settings["test_mode"] is False and "room" in c.target_info["test"]["last_stop"] and not c.target_reason.startswith("test")
    # switch-off: time limit
    hass.states.set("sensor.room", 20.3)
    c.settings.update(test_mode=True, test_max_min=5); c.update_target()
    c._test_since -= 6 * 60; c.update_target()
    assert c.settings["test_mode"] is False and "time limit" in c.target_info["test"]["last_stop"]
    # not in shadow mode
    c.settings.update(test_mode=True, mode="shadow"); c.update_target()
    assert not c.target_reason.startswith("test")
    print("test mode tests ok")

asyncio.run(main())
