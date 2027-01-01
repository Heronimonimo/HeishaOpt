"""Control by frequency through the coordinator: wanted frequency, the 30-s mean, decision state that
survives a postponed change, the 15-s limit (only for refinements while holding), the
early start, and the move log."""
import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T0   # noqa: E402

C = T0.C
FC = sys.modules[C.__name__.rsplit(".", 2)[0] + ".heatpump.frequency_control"]


def set_hz(c, hz, now=None):
    """Pretend the compressor has run at hz for the last 30 s (and steady, rate 0)."""
    now = now or time.time()
    c.steer.hz_avg = FC.HzAvg(30); c.steer.hz_avg.add(now - 40, hz)
    c._hz_means = []


async def main():
    T0.src["water_target_set"] = "sensor.target_set"     # the heat pump's current target (to keep within a move)
    hass, c = T0.setup(T0.fc)
    c.settings["control_by"] = "frequency"
    c.planner._min_freq = lambda: 19.0                   # minimum frequency 19 Hz (else the fitted model's)
    await c.planner.async_replan()
    assert c.planner.plan and c.planner.plan.ok
    info = c.live.target_info
    print("first:", c.steer.target_now, c.steer.target_reason, {k: info[k] for k in ("control_by", "freq_30s", "freq_wanted", "decision")})
    assert info["control_by"] == "frequency" and info["freq_30s"] == 22.0 and "decision" in info

    c.live._start_ts = time.time() - 600                      # running for 10 minutes: past the start ramp
    # a big step up: 22 Hz → about 39 Hz wanted (all steps the same: no early start); clock unknown:
    # an aimed target at once, kept until a step shows
    for s in c.planner.plan.steps: s["q_set"], s["mode"] = 6.0, "normal"
    c.steer.fest.reset(22.0, time.time()); c.steer.target_changed_at = 0; c.steer.kind = "fhold"; c.steer.clock.forget()
    c.live.update_target()
    want = c.live.target_info["freq_wanted"]
    print("rise:", c.steer.target_now, c.steer.target_reason, want, c.live.target_info["check_clock"])
    assert c.steer.kind == "aimup" and c.steer.target_now > 28 + 1.0 and "finding" in c.steer.target_reason, (c.steer.target_now, c.steer.target_reason)
    first = c.steer.target_now
    hass.states.set("sensor.outlet", 28.5); c.live.update_target()
    assert c.steer.target_now == first and c.steer.kind == "aimup", (c.steer.target_now, c.steer.target_reason)
    # the clock known, the next check 40 s away: inside the dead band until 14 s before it; a timer is set
    now = time.time()
    c.steer.clock.aim = None; c.steer.clock.t0, c.steer.clock.confirmed = now + 40, now
    c.live.update_target()
    # more than 10 Hz to go: the aimed target is out at once (#187)
    assert c.steer.kind == "aimup" and c.steer.target_now >= 31, (c.steer.target_now, c.steer.target_reason)
    c.steer.clock.aim = c.steer.clock.moving = None
    c.steer.fest.reset(want - 8, time.time()); hass.states.set("sensor.freq", round(want - 8))
    c.live.update_target()
    print("await:", c.steer.target_now, c.steer.target_reason, c.live._aim_at and round(c.live._aim_at - now))
    assert c.steer.kind == "await" and -1.25 < c.steer.target_now - 28.5 <= 1.0 and abs(c.live._aim_at - (now + 40 - 14)) < 1
    c.steer.clock.t0 = time.time() + 10; c.live.update_target()
    assert c.steer.kind == "aimup" and c.steer.target_now >= 30, (c.steer.target_now, c.steer.target_reason)
    # reached (estimate at the wanted frequency): back inside the dead band
    c.steer.clock.aim = None
    c.steer.fest.reset(want, time.time()); hass.states.set("sensor.freq", round(want)); hass.states.set("sensor.outlet", 29.0)
    c.live.update_target()
    print("stop:", c.steer.target_now, c.steer.target_reason)
    assert c.steer.kind == "fhold" and -1.0 <= c.steer.target_now - 29.0 <= 0.5, (c.steer.target_now, c.steer.target_reason)
    # holding: a refinement (outlet drifted > 1 K) within 15 s waits ...
    hass.states.set("sensor.target_set", c.steer.target_now)
    held = c.steer.target_now
    c.steer.target_changed_at = time.time() - 5
    hass.states.set("sensor.outlet", 30.75); c.live.update_target()
    assert c.steer.target_now == held and "next change within 15 s" in c.steer.target_reason and c.steer.kind == "fhold", c.steer.target_reason
    # ... but a new plan step (to minimum load) goes through at once
    for s in c.planner.plan.steps: s["q_set"], s["mode"] = 2.2, "low"
    c.steer.clock.t0 = time.time() + 10; c.live.update_target()
    print("plan step:", c.steer.target_now, c.steer.target_reason)
    assert c.steer.kind == "aimdown" and "minimum" in c.steer.target_reason and c.steer.target_now < 30.75 - 1.25, c.steer.target_reason
    assert "freq_estimate" in c.live.target_info and c.live.target_info["check_clock"]["known"]

    # early start: next step needs ~7 Hz more; 25 s before the boundary it already steers to it
    steps = c.planner.plan.steps
    now = time.time()
    dt = steps[1]["ts"] - steps[0]["ts"]
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 25 + k * dt          # current step ends in 25 s
        s["q_set"], s["mode"] = (2.9, "normal") if k == 0 else (4.4, "normal")
    hass.states.set("sensor.freq", 21); hass.states.set("sensor.outlet", 31.0)
    c.steer.fest.reset(21.0, time.time()); c.steer.target_changed_at = 0; c.steer.kind = "fhold"; c.steer.clock.aim = None
    c.live.update_target()
    print("early:", c.steer.target_now, c.steer.target_reason, c.live.target_info["freq_wanted"])
    assert "early for" in c.steer.target_reason and c.steer.target_reason.startswith("rising"), c.steer.target_reason
    for k, s in enumerate(steps):
        s["ts"] = now - dt + 600 + k * dt          # 10 min left: not yet
    c.steer.fest.reset(21.0, time.time()); c.steer.target_changed_at = 0; c.steer.kind = "fhold"; c.live.update_target()
    assert "early" not in c.steer.target_reason, c.steer.target_reason
    # just after a restart the frequency reading is unknown: a restored clock is kept; a stopped compressor forgets it
    now = time.time(); c.steer.clock.aim = None; c.steer.clock.t0, c.steer.clock.confirmed = now + 30, now - 600
    hass.states.set("sensor.freq", "unknown"); c.live.update_target()
    assert c.steer.clock.known(time.time()), c.live.target_info["check_clock"]
    hass.states.set("sensor.freq", 0); c.live.update_target()
    assert not c.steer.clock.known(time.time())
    print("frequency control (coordinator) tests ok")

if __name__ == "__main__":
    asyncio.run(main())
