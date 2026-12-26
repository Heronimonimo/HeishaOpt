"""Load balancing (0.28): *Power limit now* caps the current step's heat at limit × COP × trim, switches the heat
pump off when not even the minimum load fits (on again from minimum load × 1.1), and the trim learns from the
measured power."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
PL = importlib.import_module("wpo.heatpump.power_limit")

# a model of the electricity per frequency: 19 Hz 0.48 kW rising to 3 kW at 70 Hz (none beyond 80 Hz)
def elec(hz):
    return None if hz > 80 else 0.48 + (hz - 19) * (3.0 - 0.48) / (70 - 19)

L = PL.PowerLimiter()
step = {"q_set": 5.0, "mode": "normal"}
assert L.hz_limit(0, 19, 70, elec) is None                      # no limit
assert L.hz_limit(3500, 19, 70, elec) is None                   # the whole range fits
hz = L.hz_limit(1000, 19, 70, elec)                             # the highest frequency expected within 1000 W
assert abs(elec(hz) - 1.0) < 0.002 and 29 < hz < 31, hz
assert L.hz_limit(400, 19, 70, elec) == 19                      # below the minimum: the minimum (off is apply's job)
assert L.hz_limit(2000, 19, 90, elec) < 80                      # beyond the model's range counts as too much
# off only below the minimum load's electricity (expected until measured); no margin; the step is not touched otherwise
assert L.apply(step, 0, 0.48) is step
assert L.apply(step, 500, 0.48) is step and not L.off
off = L.apply(step, 470, 0.48)
assert off["q_set"] == 0 and off["mode"] == "off" and off["flow"] is None and L.off and "480 W" in off["guard"], off
assert L.apply(step, 480, 0.48) is step and not L.off            # on again at once
L.pmin_kw = 0.55                                                 # measured at the minimum frequency
assert L.apply(step, 540, 0.48)["q_set"] == 0 and L.off
assert L.apply({**step, "q_set": 0.0}, 300, 0.48)["q_set"] == 0.0     # planned off stays off
assert L.apply(None, 500, 0.48) is None
# the correction: measured 10 % above the model → the frequency limit comes down to fit the limit really
L = PL.PowerLimiter()
for i in range(200):
    L.sample(30.0 * i, 1.10, 1.0, True)
assert abs(L.k - 1.10) < 0.01, L.k
hz = L.hz_limit(1000, 19, 70, elec)
assert abs(elec(hz) * 1.10 - 1.0) < 0.003, hz
L.sample(10_000, 1.10, 1.0, False); k0 = L.k
L.sample(10_030, 2.0, 1.0, True); assert L.k == k0                # not steady: the clock restarts, nothing learned
for i in range(400):
    L.sample(20_000 + 30.0 * i, 3.0, 1.0, True)
assert abs(L.k - PL.TRIM_RANGE[1]) < 1e-3 and L.k <= PL.TRIM_RANGE[1]   # within the range
# learning the minimum load's electricity at the minimum frequency
P = PL.PowerLimiter()
P.learn_pmin(0, 0.6, True); assert P.pmin_kw == 0.6
for i in range(1, 200):
    P.learn_pmin(30 * i, 0.5, True)
assert abs(P.pmin_kw - 0.5) < 0.01
P.learn_pmin(7000, 1.2, False); assert abs(P.pmin_kw - 0.5) < 0.01   # not at the minimum frequency: not learned
print("power limit tests ok")


# in the coordinator: the current step capped (with a lower flow), off below the minimum load, and the limit wins over
# min on time; the status shows it; update_target runs with it
import asyncio, time as _t


async def _coord():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    await c.planner.async_replan()
    now = _t.time()
    st = c.planner.step_at(now)
    st.update(q_set=5.0, mode="normal", cop=4.0, flow=38.0)
    c.live._was_running, c.live.heating.start, c.live.heating.stop, c.live.dhw_now, c.live.cop_now = True, now - 3600, None, False, None
    assert c.planner.current_step()["q_set"] == 5.0 and "guard" not in c.planner.current_step()
    hass.states.set("sensor.freq", 40)
    el = c.live._elec_of_hz(st)
    lim = round(el(30.0) * 1000)                                 # the limit is what 30 Hz is expected to draw
    c.set_setting("power_limit", float(lim))
    assert c.planner.current_step()["q_set"] == 5.0                      # the step itself is not touched
    info = c.live.target_info
    band = c.planner.target_settings().hz_band / 2                       # aimed half the dead band below the limit
    assert abs(c.live.hz_power - 30.0) < 0.2 and info["freq_cap"] is not None and abs(info["freq_cap"] - (c.live.hz_power - band)) < 1e-6, \
        (c.live.hz_power, info["freq_cap"])
    assert info["freq_wanted"] is None or info["freq_wanted"] <= round(c.live.hz_power - band, 1) + 0.05, info["freq_wanted"]
    assert c.live._power_limit_info(c.planner.current_step())["hz_limit"] == round(c.live.hz_power, 1)
    c.set_setting("power_limit", 300.0)
    c.plimit.pmin_kw = 0.6                                       # the minimum load draws 600 W: 300 W is below it
    c.live.heating.start = now - 60                                       # just started: min on time would keep it at minimum ...
    g = c.planner.current_step()
    assert g["q_set"] == 0.0 and g["mode"] == "off" and g["guard"].startswith("power limit"), g   # ... the limit wins
    c.live.update_target()
    info = c.live._power_limit_info(g)
    assert info["limit_w"] == 300.0 and info["off"] and info["capped"], info
    c.set_setting("power_limit", 0.0)
    assert c.planner.current_step()["q_set"] > 0 and c.live._power_limit_info(c.planner.current_step()) is None
    c.set_setting("power_limit", 300.0)
    c.live.dhw_now = True                                             # hot water: not limited (set after: the update reads it)
    assert "power_cap" not in (c.planner.current_step() or {})
    print("power limit in the coordinator ok")

asyncio.run(_coord())


# the early ramp (the next step, just before a quarter hour) goes through the power limit too (5 Dec 12:28: the
# next step was read raw, so 46 Hz was wanted under an 800 W limit)
async def _early():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    await c.planner.async_replan()
    c.settings["control_by"] = "frequency"
    now = _t.time()
    cur, nxt = c.planner.step_at(now), None
    for st in c.planner.plan.steps:
        if st["ts"] > cur["ts"]:
            nxt = st; break
    cur.update(q_set=3.0, mode="normal", cop=4.0); nxt.update(q_set=6.0, mode="normal", cop=4.0)
    c.live._was_running, c.live.heating.start, c.live.heating.stop, c.live.dhw_now, c.live.cop_now = True, now - 3600, None, False, None
    c.planner._step_end = lambda st: now + 5                              # 5 s before the boundary: the early ramp is on
    c.planner.step_at = (lambda f: (lambda t: nxt if t > now + 10 else f(t)))(c.planner.step_at)
    hass.states.set("sensor.freq", 22)
    lim = round(c.live._elec_of_hz(nxt)(28.0) * 1000)                # 28 Hz worth of electricity
    c.set_setting("power_limit", float(lim))
    c.live.update_target()
    FC = importlib.import_module("wpo.heatpump.frequency_control")
    hz_raw = FC.hz_for(6.0, nxt.get("t_out"), c.local_fit.params())
    want = c.live.target_info["freq_wanted"]
    assert want <= 28.1 - c.planner.target_settings().hz_band / 2 and want < hz_raw - 3, (want, hz_raw, c.steer.target_reason)
    print(f"early ramp within the power limit ok ({want} Hz wanted; without the limit {hz_raw:.1f})")

asyncio.run(_early())
