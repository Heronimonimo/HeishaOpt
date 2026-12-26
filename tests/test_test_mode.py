"""Test mode (identification): the plan is ignored and the test water target is sent as set, so a
controller can be tried from outside; safety stays in the integration: pulses below the outlet,
the maximum water temperature, switch-off on time, room, compressor. Started, changed and stopped with the service
wp_optimizer.test_run (coordinator.test_run; since step 7, before it a switch and three numbers)."""
import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T0   # noqa: E402
C = T0.C


async def main():
    T0.src["water_target_set"] = "sensor.target_set"
    hass, c = T0.setup(T0.fc)
    c.settings.update(control_by="frequency", mode="on")
    c.planner._min_freq = lambda: 19.0
    await c.planner.async_replan()
    for s in c.planner.plan.steps:                                             # the plan says minimum load
        s["q_set"], s["mode"], s["tmin"], s["tmax"] = 2.2, "low", 20.0, 22.0   # (room range fixed: not the time of day)
        s["hmin"], s["hmax"] = 19.7, 22.3
    replans = []
    c.planner._delayed_replan = lambda *a: replans.append(1)
    # the test target is sent as set, at once, without a new plan
    assert c.settings["test_mode"] is False and c.settings["test_target"] is None      # no test after a (re)start
    for bad in (dict(target=None), dict(target=60), dict(target=30, hz=10), dict(target=30, minutes=300)):
        try:
            c.test_mode.test_run(**bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert c.test_mode.test_run(None, 0, 0) == "no test running" and c.settings["test_mode"] is False
    print(c.test_mode.test_run(33, 0, 60))
    print("test:", c.steer.target_now, c.steer.target_reason, c.live.target_info["test"])
    assert c.steer.target_now == 33 and c.steer.kind == "testgap" and c.steer.target_reason.startswith("test: water target 33"), c.steer.target_reason
    assert c.test_mode.test_run(31, 0, 60).startswith("test changed")
    assert c.steer.target_now == 31 and c.planner._replan_timer is None, (c.steer.target_now, c.planner._replan_timer)
    # the outlet moves: the target stays as set
    hass.states.set("sensor.outlet", 29.5); c.live.update_target()
    assert c.steer.target_now == 31
    # never above the maximum water temperature
    c.test_mode.test_run(55, 0, 60)
    assert c.steer.target_now == int(c.settings["flow_max"]), c.steer.target_now
    # more than 2 K below the outlet: at most 2 minutes, then 1 minute at the outlet
    c.test_mode.test_run(27, 0, 60)
    assert c.steer.kind == "testdeep" and c.steer.target_now == 27, (c.steer.target_now, c.steer.target_reason)
    c.steer.pulse.deep_since -= 125; c.live.update_target()
    print("deep pause:", c.steer.target_now, c.steer.target_reason)
    assert c.steer.kind == "testpause" and c.steer.target_now == 30, (c.steer.target_now, c.steer.target_reason)
    # the outlet reads 0.25 K lower (now 1.75 K above the target): still the pause, no flip to 27 (latched until 1.5 K)
    hass.states.set("sensor.outlet", 28.75); c.live.update_target()
    assert c.steer.kind == "testpause" and c.steer.target_now == 29, (c.steer.target_now, c.steer.target_reason)
    hass.states.set("sensor.outlet", 28.5); c.live.update_target()
    assert c.steer.kind == "testgap" and c.steer.target_now == 27, (c.steer.target_now, c.steer.target_reason)
    hass.states.set("sensor.outlet", 29.5)
    # a test frequency: frequency control steers to it, ignoring the plan's minimum load
    c.test_mode.test_run(27, 26.0, 60)
    print("test freq:", c.steer.target_now, c.steer.target_reason, c.live.target_info["freq_wanted"])
    assert c.steer.target_reason.startswith("test 26 Hz:") and c.live.target_info["freq_wanted"] == 26.0 and c.live.target_info["test"]["freq"] == 26.0
    assert c.steer.kind in ("aimup", "await", "fhold"), c.steer.kind
    c.test_mode.test_run(27, 0, 60)
    assert c.steer.target_reason.startswith("test: "), c.steer.target_reason            # back to the test water target
    # switch-off: room out of range
    hass.states.set("sensor.room", 25.0); c.live.update_target()
    print("room:", c.settings["test_mode"], c.live.target_info["test"]["last_stop"], c.steer.target_reason)
    assert c.settings["test_mode"] is False and "room" in c.live.target_info["test"]["last_stop"] and not c.steer.target_reason.startswith("test")
    # switch-off: time limit
    hass.states.set("sensor.room", 20.3)
    c.test_mode.test_run(30, 0, 5)
    assert c.settings["test_mode"] is True and c.live.target_info["test"]["max_minutes"] == 5.0
    c.test_mode._test_since -= 6 * 60; c.live.update_target()
    assert c.settings["test_mode"] is False and "time limit" in c.live.target_info["test"]["last_stop"]
    # stopped by the service (minutes 0)
    c.test_mode.test_run(30, 0, 60)
    assert c.settings["test_mode"] is True and c.steer.target_reason.startswith("test")
    assert c.test_mode.test_run(None, 0, 0) == "test stopped" and c.settings["test_mode"] is False
    assert "stopped by the service" in c.live.target_info["test"]["last_stop"] and not c.steer.target_reason.startswith("test")
    # not in shadow mode
    c.settings.update(mode="shadow"); c.test_mode.test_run(30, 0, 60)
    assert not c.steer.target_reason.startswith("test")
    print("test mode tests ok")

asyncio.run(main())
