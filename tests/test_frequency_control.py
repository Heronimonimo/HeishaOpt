"""Control by frequency through the coordinator: wanted frequency, the 30-s mean, decision state that
survives a postponed change, the one-change-a-minute limit (only for refinements while holding), the
early start, and the move log."""
import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T0   # noqa: E402

C = T0.C


def set_hz(c, hz, now=None):
    """Pretend the compressor has run at hz for the last 30 s (and steady, rate 0)."""
    now = now or time.time()
    c._hz_avg = C.HzAvg(30); c._hz_avg.add(now - 40, hz)
    c._hz_means = []


async def main():
    T0.src["water_target_set"] = "sensor.target_set"     # the heat pump's current target (to keep within a move)
    hass, c = T0.setup(T0.fc)
    c.settings["control_by"] = "frequency"
    c.settings["soft_freq"] = 19                         # minimum frequency 19 Hz (else from the fit)
    await c.async_replan()
    assert c.plan and c.plan.ok
    info = c.target_info
    print("first:", c.target_now, c.target_reason, {k: info[k] for k in ("control_by", "freq_30s", "freq_wanted", "decision")})
    assert info["control_by"] == "frequency" and info["freq_30s"] == 22.0 and "decision" in info

    # a big step up: 22 Hz → about 39 Hz wanted (all steps the same: no early start)
    for s in c.plan.steps: s["q_set"], s["mode"] = 6.0, "normal"
    c.fest.reset(22.0, time.time()); c._target_changed_at = 0; c._kind = "fhold"
    c.update_target()
    want = c.target_info["freq_wanted"]
    print("rise:", c.target_now, c.target_reason, want)
    assert c._kind == "up" and c.target_now > 28 + 1.0, (c.target_now, c.target_reason)
    first = c.target_now
    # the outlet rises: the sent target is kept within the move (no retargeting)
    hass.states.set("sensor.outlet", 29.0); c.update_target()
    assert c.target_now == first and c._kind == "up", (c.target_now, c.target_reason)
    # reached (estimate at the wanted frequency): stop at once, not held back by the one-minute limit
    c._target_changed_at = time.time() - 5
    c.fest.reset(want, time.time()); hass.states.set("sensor.freq", round(want)); c.update_target()
    print("stop:", c.target_now, c.target_reason)
    assert c._kind == "fhold" and -1.0 <= c.target_now - 29.0 <= 0.5, (c.target_now, c.target_reason)
    # holding: a refinement (outlet drifted > 1 K) within a minute waits ...
    hass.states.set("sensor.target_set", c.target_now)
    held = c.target_now
    c._target_changed_at = time.time() - 5
    hass.states.set("sensor.outlet", 30.75); c.update_target()
    assert c.target_now == held and "next change within a minute" in c.target_reason and c._kind == "fhold", c.target_reason
    # ... but a new plan step (to minimum load) goes through at once
    for s in c.plan.steps: s["q_set"], s["mode"] = 2.2, "low"
    c.update_target()
    print("plan step:", c.target_now, c.target_reason)
    assert c._kind == "down" and "minimum" in c.target_reason and "within a minute" not in c.target_reason, c.target_reason
    assert "freq_estimate" in c.target_info and "model_scale" in c.target_info

    # early start: next step needs ~7 Hz more; 60 s before the boundary it already steers to it
    steps = c.plan.steps
    now = time.time()
    dt = steps[1]["ts"] - steps[0]["ts"]
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 60 + k * dt          # current step ends in 60 s
        s["q_set"], s["mode"] = (2.9, "normal") if k == 0 else (4.4, "normal")
    hass.states.set("sensor.freq", 21); hass.states.set("sensor.outlet", 31.0)
    c.fest.reset(21.0, time.time()); c._target_changed_at = 0; c._kind = "fhold"
    c.update_target()
    print("early:", c.target_now, c.target_reason, c.target_info["freq_wanted"])
    assert "early for" in c.target_reason and c.target_reason.startswith("rising"), c.target_reason
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 600 + k * dt          # 10 min left: not yet
    c.fest.reset(21.0, time.time()); c._target_changed_at = 0; c._kind = "fhold"; c.update_target()
    assert "early" not in c.target_reason, c.target_reason
    print("frequency control (coordinator) tests ok")

if __name__ == "__main__":
    asyncio.run(main())
