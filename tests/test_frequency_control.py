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

    # a big step up: 22 Hz → about 39 Hz wanted: push +5 K, from outlet 28 → 33
    for s in c.plan.steps: s["q_set"], s["mode"] = 6.0, "normal"
    set_hz(c, 22.0); c._target_changed_at = 0; c._kind = "fhold"
    c.update_target()
    want = c.target_info["freq_wanted"]
    print("rise:", c.target_now, c.target_reason, want)
    assert c._kind == "up" and c._level == 5.0 and c.target_now == 33, (c.target_now, c.target_reason)
    # outlet rises, same push level: the target is kept (no retargeting), even though "outlet + 5" changed
    hass.states.set("sensor.target_set", 33)
    hass.states.set("sensor.outlet", 29.0); c.update_target()
    assert c.target_now == 33 and c._kind == "up", (c.target_now, c.target_reason)
    # closer: a smaller push goes through at once (a new push level is never held back)
    c._target_changed_at = time.time() - 5
    set_hz(c, want - 6.0); c.update_target()
    assert c._kind == "up" and c._level == 4.0 and c.target_now == 33, (c.target_now, c.target_reason)   # above 30 Hz: 3+1, 29 + 4
    # reached: stop at once (not held back by the limit), hold at the outlet
    c._target_changed_at = time.time() - 5
    set_hz(c, want - 0.5); c.update_target()
    print("stop:", c.target_now, c.target_reason)
    assert c._kind == "fhold" and c.target_now == 29, (c.target_now, c.target_reason)
    # holding: a refinement (outlet drifted > 1 K) within a minute waits ...
    hass.states.set("sensor.target_set", 29)
    c._target_changed_at = time.time() - 5
    hass.states.set("sensor.outlet", 30.5); c.update_target()
    assert c.target_now == 29 and "next change within a minute" in c.target_reason and c._kind == "fhold", c.target_reason
    # ... but a new plan step (to minimum load) goes through at once
    for s in c.plan.steps: s["q_set"], s["mode"] = 2.2, "low"
    c.update_target()
    print("plan step:", c.target_now, c.target_reason)
    assert c._kind == "stepdown" and "within a minute" not in c.target_reason, c.target_reason
    # the move log has the rise
    assert c.moves.done == [] or c.moves.done[-1]["dir"] == "up"
    c.moves.update(time.time() + 100, "fhold", 0.0, 30.0, 30.0)
    print("moves:", c.target_info["recent_moves"] or c.moves.done[-1:])

    # early start: next step needs ~7 Hz more; 60 s before the boundary it already steers to it
    steps = c.plan.steps
    now = time.time()
    dt = steps[1]["ts"] - steps[0]["ts"]
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 60 + k * dt          # current step ends in 60 s
        s["q_set"], s["mode"] = (2.9, "normal") if k == 0 else (4.4, "normal")
    hass.states.set("sensor.freq", 21); hass.states.set("sensor.outlet", 31.0)
    set_hz(c, 21.0); c._target_changed_at = 0; c._kind = "fhold"
    c.update_target()
    print("early:", c.target_now, c.target_reason, c.target_info["freq_wanted"])
    assert "early for" in c.target_reason and c.target_reason.startswith("rising"), c.target_reason
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 600 + k * dt          # 10 min left: not yet
    set_hz(c, 21.0); c._target_changed_at = 0; c._kind = "fhold"; c.update_target()
    assert "early" not in c.target_reason, c.target_reason
    print("frequency control (coordinator) tests ok")

if __name__ == "__main__":
    asyncio.run(main())
