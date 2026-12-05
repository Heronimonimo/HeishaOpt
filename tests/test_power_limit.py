"""Load balancing (0.28): *Power limit now* caps the current step's heat at limit × COP × trim, switches the heat
pump off when not even the minimum load fits (on again from minimum load × 1.1), and the trim learns from the
measured power."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
PL = importlib.import_module("wpo.powerlimit")

# a model of the electricity at heat q: COP 6 at the minimum load (2.9 kW) falling to 3.5 at 7 kW
def pel(q):
    if q > 9.0:
        return None                                              # beyond what the radiators take
    cop = 6.0 - 2.5 * (q - 2.9) / (7.0 - 2.9)
    return q / cop

L = PL.PowerLimiter()
step = {"q_set": 5.0, "mode": "normal", "cop": 4.0, "flow": 36.0}
assert L.apply(step, 0, 2.9, pel) is step                        # no limit
assert L.apply(step, 2000, 2.9, pel) is step                     # 5 kW needs ~1.07 kW: fits
out = L.apply(step, 900, 2.9, pel)                               # the most heat whose expected electricity fits 900 W
assert out["q_set"] < 5.0 and abs(pel(out["q_set"]) - 0.9) < 0.005 and out["power_cap"] == out["q_set"], out
assert "expected 900 W" in out["guard"] or "expected 899 W" in out["guard"], out["guard"]
assert L.apply({**step, "q_set": 12.0}, 1500, 2.9, pel)["q_set"] < 9.0     # undeliverable heat counts as too much
# the minimum load: expected 2.9 / 6 = 483 W until measured; at or above it runs (minimum load), below it off
mn = L.apply(step, 500, 2.9, pel)                                # 500 W: just above the minimum load
assert 2.9 < mn["q_set"] < 3.0 and not L.off, mn
off = L.apply(step, 480, 2.9, pel)
assert off["q_set"] == 0 and off["mode"] == "off" and off["flow"] is None and L.off and "483 W" in off["guard"], off
assert L.apply(step, 484, 2.9, pel)["q_set"] == 2.9 and not L.off   # on again at once: no margin
L.pmin_kw = 0.52                                                 # measured at the minimum frequency: 520 W
assert L.apply(step, 600, 2.9, pel)["q_set"] > 2.9               # 600 W: above the minimum load, it runs
assert L.apply(step, 515, 2.9, pel)["q_set"] == 0 and L.off      # below the measured minimum: off
L.pmin_kw = 0.45                                                 # measured below the model's 483 W
mn = L.apply(step, 470, 2.9, pel)                                # fits the measured minimum, not the model: minimum load
assert mn["q_set"] == 2.9 and mn["mode"] == "low" and "minimum load (450 W)" in mn["guard"] and not L.off, mn
assert L.apply({**step, "q_set": 0.0}, 500, 2.9, pel)["q_set"] == 0.0     # planned off stays off
assert L.apply(None, 500, 2.9, pel) is None
# the correction: measured 10 % above the model → the cap comes down to fit the limit really
L = PL.PowerLimiter()
for i in range(200):
    L.sample(30.0 * i, 1.10, 1.0, True)
assert abs(L.k - 1.10) < 0.01, L.k
c1 = L.apply(step, 900, 2.9, pel)["q_set"]
assert abs(pel(c1) * 1.10 - 0.9) < 0.005, c1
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
    await c.async_replan()
    now = _t.time()
    st = c.step_at(now)
    st.update(q_set=5.0, mode="normal", cop=4.0, flow=38.0)
    c._was_running, c._start_ts, c._stop_ts, c.dhw_now, c.cop_now = True, now - 3600, None, False, None
    assert c.current_step()["q_set"] == 5.0 and "guard" not in c.current_step()
    exp5 = c.pel_model(st)(5.0)                                  # the plan's model: 5 kW costs this much electricity
    assert exp5 is not None and 0.5 < exp5 < 3.0, exp5
    lim = round(exp5 * 0.8 * 1000)                               # a limit 20 % below it
    c.set_setting("power_limit", float(lim))
    g = c.current_step()
    assert g["q_set"] < 5.0 and g["power_cap"] == g["q_set"] and g["flow"] < 38.0 and g["guard"].startswith("power limit"), g
    assert abs(c.pel_model(st)(g["q_set"]) * c.plimit.k - lim / 1000) < 0.01, (g, c.plimit.k)
    c.set_setting("power_limit", 300.0)
    c.plimit.pmin_kw = 0.6                                       # the minimum load draws 600 W: 300 W is below it
    c._start_ts = now - 60                                       # just started: min on time would keep it at minimum ...
    g = c.current_step()
    assert g["q_set"] == 0.0 and g["mode"] == "off" and g["guard"].startswith("power limit"), g   # ... the limit wins
    c.update_target()
    info = c._power_limit_info(g)
    assert info["limit_w"] == 300.0 and info["off"] and info["capped"], info
    c.set_setting("power_limit", 0.0)
    assert c.current_step()["q_set"] > 0 and c._power_limit_info(c.current_step()) is None
    c.set_setting("power_limit", 300.0)
    c.dhw_now = True                                             # hot water: not limited (set after: the update reads it)
    assert "power_cap" not in (c.current_step() or {})
    print("power limit in the coordinator ok")

asyncio.run(_coord())


# the early ramp (the next step, just before a quarter hour) goes through the power limit too (5 Dec 12:28: the
# next step was read raw, so 46 Hz was wanted under an 800 W limit)
async def _early():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    await c.async_replan()
    c.settings["control_by"] = "frequency"
    now = _t.time()
    cur, nxt = c.step_at(now), None
    for st in c.plan.steps:
        if st["ts"] > cur["ts"]:
            nxt = st; break
    cur.update(q_set=3.0, mode="normal", cop=4.0); nxt.update(q_set=6.0, mode="normal", cop=4.0)
    c._was_running, c._start_ts, c._stop_ts, c.dhw_now, c.cop_now = True, now - 3600, None, False, None
    c._step_end = lambda st: now + 5                              # 5 s before the boundary: the early ramp is on
    c.step_at = (lambda f: (lambda t: nxt if t > now + 10 else f(t)))(c.step_at)
    hass.states.set("sensor.freq", 22)
    lim = round(c.pel_model(nxt)(6.0) * 0.7 * 1000)              # 30 % below what the next step's 6 kW needs
    c.set_setting("power_limit", float(lim))
    c.update_target()
    FC = importlib.import_module("wpo.freqctl")
    q_cap = c._guard_power(c._guard_on_off(nxt, now))["q_set"]
    hz_cap = FC.hz_for(q_cap, nxt.get("t_out"), c.params(), c.hz_corr.value)
    hz_raw = FC.hz_for(6.0, nxt.get("t_out"), c.params(), c.hz_corr.value)
    want = c.target_info["freq_wanted"]
    assert "early" in (c.target_reason or "") or want is not None, c.target_reason
    assert abs(want - round(hz_cap, 1)) < 0.11 and want < hz_raw - 3, (want, hz_cap, hz_raw, c.target_reason)
    print(f"early ramp within the power limit ok ({want} Hz wanted; uncapped it would be {hz_raw:.1f})")

asyncio.run(_early())
