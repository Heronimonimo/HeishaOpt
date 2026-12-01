"""Control by frequency through the coordinator: wanted frequency, the one-minute mean, at most one
change a minute, and the attributes."""
import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T0   # noqa: E402  (runs its own checks on import? no: main() only under __main__)

C = T0.C


async def main():
    hass, c = T0.setup(T0.fc)
    c.settings["control_by"] = "frequency"
    await c.async_replan()
    assert c.plan and c.plan.ok
    st = c.current_step()
    info = c.target_info
    print("step q", st["q_set"], "mode", st.get("mode"), "| target", c.target_now, c.target_reason, "|",
          {k: info[k] for k in ("control_by", "freq_1min", "freq_wanted", "freq_cap", "heat_per_hz_correction")})
    assert info["control_by"] == "frequency" and info["freq_1min"] == 22.0
    if st["q_set"] > 0 and st.get("mode") != "low":
        assert info["freq_wanted"] and c.target_reason.split(" (")[0].startswith(("rising", "holding", "lowering", "pause")), c.target_reason
    # force a clear case: wanted 45 Hz-ish step, running at 22 → rising; then a second change within a minute is held back
    c.plan.steps[0]["q_set"] = 6.0; c.plan.steps[0]["mode"] = "normal"
    for s in c.plan.steps: s["q_set"], s["mode"] = 6.0, "normal"
    c._target_changed_at = 0
    c.update_target()
    print("rising:", c.target_now, c.target_reason, c.target_info["freq_wanted"], c.target_info["freq_cap"])
    assert c.target_reason.startswith("rising") and c.target_now == 30, (c.target_now, c.target_reason)   # outlet 28 + 2
    c._target_changed_at = time.time() - 5                                  # as if it just changed
    hass.states.set("sensor.outlet", 30.0); c.update_target()              # wants 32 now, but < 1 min
    assert c.target_now == 30 and c.target_reason.startswith("next change within a minute"), c.target_reason
    c._target_changed_at -= 61; c.update_target()
    assert c.target_now == 32, (c.target_now, c.target_reason)
    # stopping a move is not held back by the one-change-a-minute limit
    want = c.target_info["freq_wanted"]
    c._target_changed_at = time.time() - 5
    c._hz_short = C.HzAvg(20); c._hz_short.add(time.time() - 25, want - 0.5)
    hass.states.set("sensor.freq", round(want)); c.update_target()
    print("stop:", c.target_now, c.target_reason)
    assert c.target_reason.startswith("holding") and c.target_now == 30, (c.target_now, c.target_reason)
    # early: next step needs ~11 Hz more; 60 s before the boundary it already steers to the next step
    steps = c.plan.steps
    now = time.time()
    dt = steps[1]["ts"] - steps[0]["ts"]
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 60 + k * dt          # current step ends in 60 s
        s["q_set"], s["mode"] = (2.9, "normal") if k == 0 else (4.4, "normal")
    hass.states.set("sensor.freq", 21); hass.states.set("sensor.outlet", 31.0)
    c._hz_avg = C.HzAvg(60); c._target_changed_at = 0
    c.update_target()
    print("early:", c.target_now, c.target_reason, c.target_info["freq_wanted"])
    assert "early for" in c.target_reason and c.target_reason.startswith("rising"), c.target_reason
    for s in steps: s["ts"] -= 300 if False else 0
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 600 + k * dt          # 10 min left: not yet
    c._target_changed_at = 0; c.update_target()
    assert "early" not in c.target_reason, c.target_reason
    print("frequency control (coordinator) tests ok")

if __name__ == "__main__":
    asyncio.run(main())
