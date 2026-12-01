"""Test mode (identification): the plan is ignored, the controller steers to the test frequency, or a
fixed-gap step input is held; safety: pulses below the outlet, switch-off on time, room, compressor."""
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
    for s in c.plan.steps: s["q_set"], s["mode"] = 2.2, "low"          # the plan says minimum load
    # test frequency 35 Hz: steers up, ignoring the plan
    c.settings.update(test_mode=True, test_freq=35, test_gap=0.0)
    c.fest.reset(22.0, time.time()); c._kind = "minhold"; c.update_target()
    print("test freq:", c.target_now, c.target_reason, c.target_info["test"])
    assert c.target_reason.startswith("test: rising to 35 Hz") and c.target_info["freq_wanted"] == 35.0, c.target_reason
    # a fixed gap: +3 K on outlet 28 → 31, kept while the outlet moves
    c.settings["test_gap"] = 3.0; c.update_target()
    assert c.target_now == 31 and c._kind == "testgap", (c.target_now, c.target_reason)
    hass.states.set("sensor.outlet", 29.5); c.update_target()
    assert c.target_now == 31, (c.target_now, c.target_reason)
    # a deep gap: −3 K → 26.5 → 27 (whole degrees), a pulse; after 2 minutes the pause at the outlet
    c.settings["test_gap"] = -3.0; c.update_target()
    assert c._kind == "testdeep" and c.target_now == 27, (c.target_now, c.target_reason)
    c._pulse.deep_since -= 125; c.update_target()
    print("deep pause:", c.target_now, c.target_reason)
    assert c._kind == "testpause" and c.target_now == 30, (c.target_now, c.target_reason)
    # switch-off: room out of range
    hass.states.set("sensor.room", 25.0); c.update_target()
    print("room:", c.settings["test_mode"], c.target_info["test"]["last_stop"], c.target_reason)
    assert c.settings["test_mode"] is False and "room" in c.target_info["test"]["last_stop"] and not c.target_reason.startswith("test")
    # switch-off: time limit
    hass.states.set("sensor.room", 20.3)
    c.settings.update(test_mode=True, test_gap=0.0, test_max_min=5); c.update_target()
    c._test_since -= 6 * 60; c.update_target()
    assert c.settings["test_mode"] is False and "time limit" in c.target_info["test"]["last_stop"]
    # not in shadow mode
    c.settings.update(test_mode=True, mode="shadow"); c.update_target()
    assert not c.target_reason.startswith("test")
    print("test mode tests ok")

asyncio.run(main())
