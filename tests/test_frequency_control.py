"""Control by frequency through the coordinator: wanted frequency, the 30-s mean, decision state that
survives a postponed change, the 15-s limit (only for refinements while holding), the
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

    c._start_ts = time.time() - 600                      # running for 10 minutes: past the start ramp
    # a big step up: 22 Hz → about 39 Hz wanted (all steps the same: no early start); clock unknown:
    # an aimed target at once, kept until a step shows
    for s in c.plan.steps: s["q_set"], s["mode"] = 6.0, "normal"
    c.fest.reset(22.0, time.time()); c._target_changed_at = 0; c._kind = "fhold"; c.clock.forget()
    c.update_target()
    want = c.target_info["freq_wanted"]
    print("rise:", c.target_now, c.target_reason, want, c.target_info["check_clock"])
    assert c._kind == "aimup" and c.target_now > 28 + 1.0 and "finding" in c.target_reason, (c.target_now, c.target_reason)
    first = c.target_now
    hass.states.set("sensor.outlet", 28.5); c.update_target()
    assert c.target_now == first and c._kind == "aimup", (c.target_now, c.target_reason)
    # the clock known, the next check 40 s away: inside the dead band until 14 s before it; a timer is set
    now = time.time()
    c.clock.aim = None; c.clock.t0, c.clock.confirmed = now + 40, now
    c.update_target()
    print("await:", c.target_now, c.target_reason, c._aim_at and round(c._aim_at - now))
    assert c._kind == "await" and -1.25 < c.target_now - 28.5 <= 1.0 and abs(c._aim_at - (now + 40 - 14)) < 1
    c.clock.t0 = time.time() + 10; c.update_target()
    assert c._kind == "aimup" and c.target_now >= 30, (c.target_now, c.target_reason)
    # reached (estimate at the wanted frequency): back inside the dead band
    c.clock.aim = None
    c.fest.reset(want, time.time()); hass.states.set("sensor.freq", round(want)); hass.states.set("sensor.outlet", 29.0)
    c.update_target()
    print("stop:", c.target_now, c.target_reason)
    assert c._kind == "fhold" and -1.0 <= c.target_now - 29.0 <= 0.5, (c.target_now, c.target_reason)
    # holding: a refinement (outlet drifted > 1 K) within 15 s waits ...
    hass.states.set("sensor.target_set", c.target_now)
    held = c.target_now
    c._target_changed_at = time.time() - 5
    hass.states.set("sensor.outlet", 30.75); c.update_target()
    assert c.target_now == held and "next change within 15 s" in c.target_reason and c._kind == "fhold", c.target_reason
    # ... but a new plan step (to minimum load) goes through at once
    for s in c.plan.steps: s["q_set"], s["mode"] = 2.2, "low"
    c.clock.t0 = time.time() + 10; c.update_target()
    print("plan step:", c.target_now, c.target_reason)
    assert c._kind == "aimdown" and "minimum" in c.target_reason and c.target_now < 30.75 - 1.25, c.target_reason
    assert "freq_estimate" in c.target_info and c.target_info["check_clock"]["known"]

    # early start: next step needs ~7 Hz more; 25 s before the boundary it already steers to it
    steps = c.plan.steps
    now = time.time()
    dt = steps[1]["ts"] - steps[0]["ts"]
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 25 + k * dt          # current step ends in 25 s
        s["q_set"], s["mode"] = (2.9, "normal") if k == 0 else (4.4, "normal")
    hass.states.set("sensor.freq", 21); hass.states.set("sensor.outlet", 31.0)
    c.fest.reset(21.0, time.time()); c._target_changed_at = 0; c._kind = "fhold"; c.clock.aim = None
    c.update_target()
    print("early:", c.target_now, c.target_reason, c.target_info["freq_wanted"])
    assert "early for" in c.target_reason and c.target_reason.startswith("rising"), c.target_reason
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 600 + k * dt          # 10 min left: not yet
    c.fest.reset(21.0, time.time()); c._target_changed_at = 0; c._kind = "fhold"; c.update_target()
    assert "early" not in c.target_reason, c.target_reason
    # just after a restart the frequency reading is unknown: a restored clock is kept; a stopped compressor forgets it
    now = time.time(); c.clock.aim = None; c.clock.t0, c.clock.confirmed = now + 30, now - 600
    hass.states.set("sensor.freq", "unknown"); c.update_target()
    assert c.clock.known(time.time()), c.target_info["check_clock"]
    hass.states.set("sensor.freq", 0); c.update_target()
    assert not c.clock.known(time.time())
    print("frequency control (coordinator) tests ok")

if __name__ == "__main__":
    asyncio.run(main())
