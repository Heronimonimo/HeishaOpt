"""Load balancing (0.28): *Power limit now* caps the current step's heat at limit × COP × trim, switches the heat
pump off when not even the minimum load fits (on again from minimum load × 1.1), and the trim learns from the
measured power."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
PL = importlib.import_module("wpo.powerlimit")

L = PL.PowerLimiter()
step = {"q_set": 5.0, "mode": "normal", "cop": 4.0, "flow": 36.0}
assert L.apply(step, 0, 4.0, 2.9) is step                        # no limit
assert L.apply(step, 2000, 4.0, 2.9) is step                     # 2 kW × COP 4 = 8 kW: room enough
out = L.apply(step, 1000, 4.5, 2.9)                              # the lower COP (planned 4.0): 4 kW
assert out["q_set"] == 4.0 and out["power_cap"] == 4.0 and "power limit 1000 W" in out["guard"], out
out = L.apply(step, 1000, None, 2.9)                             # no measured COP: the planned one
assert out["q_set"] == 4.0
out = L.apply({**step, "cop": None}, 1000, None, 2.9)            # neither: the fallback COP
assert out["q_set"] == PL.COP_FALLBACK, out
# below the minimum load: the minimum load's electricity decides (estimate qmin ÷ COP = 725 W until it is measured)
off = L.apply(step, 700, 4.0, 2.9)
assert off["q_set"] == 0 and off["mode"] == "off" and off["flow"] is None and L.off and "off" in off["guard"], off
mn = L.apply(step, 730, 4.0, 2.9)                                # just above it: runs (730 W × 4 = 2.92 kW), no margin
assert mn["q_set"] == 2.92 and not L.off, mn
L.pmin_kw = 0.52                                                 # measured at the minimum frequency: 520 W
mn = L.apply(step, 600, 4.0, 2.9)                                # 600 W runs at minimum load (600 × 4 < 2.9 kW, but it fits)
assert mn["q_set"] == 2.9 and mn["mode"] == "low" and "minimum load (520 W)" in mn["guard"], mn
assert L.apply(step, 520, 4.0, 2.9)["q_set"] == 2.9
assert L.apply(step, 510, 4.0, 2.9)["q_set"] == 0 and L.off      # below it: off ...
assert L.apply(step, 520, 4.0, 2.9)["q_set"] == 2.9 and not L.off   # ... and on again at once, no margin
back = L.apply(step, 800, 4.0, 2.9)
assert back["q_set"] == 3.2 and back["mode"] == "normal", back
# learning the minimum load's electricity at the minimum frequency
P = PL.PowerLimiter()
P.learn_pmin(0, 0.6, True); assert P.pmin_kw == 0.6
for i in range(1, 200):
    P.learn_pmin(30 * i, 0.5, True)
assert abs(P.pmin_kw - 0.5) < 0.01
P.learn_pmin(7000, 1.2, False); assert abs(P.pmin_kw - 0.5) < 0.01   # not at the minimum frequency: not learned
assert L.apply({**step, "q_set": 0.0}, 500, 4.0, 2.9)["q_set"] == 0.0    # planned off stays off
assert L.apply(None, 500, 4.0, 2.9) is None

# the trim: measured 1.2 kW against a 1 kW limit while capped → the cap comes down; uncapped → back to 1
L = PL.PowerLimiter()
t = 0.0
for _ in range(120):                                             # an hour, every 30 s; the heat pump draws 1.2 kW × trim
    L.sample(t, 1.2 * L.k, 1000, True, True); t += 30
assert 0.82 < L.k < 0.86, L.k                                    # → 1/1.2 = 0.83
L.sample(t, 1.2, 1000, True, False); k0 = L.k; L.sample(t + 30, 1.2, 1000, True, True)
assert L.k == k0                                                 # not steady (start ramp, defrost): no learning, clock restarts
L.sample(t + 60, 0.5, 1000, True, True)
assert L.k > k0                                                  # below the limit: the cap goes up again ...
for i in range(200):
    L.sample(t + 90 + 30 * i, 0.3, 1000, True, True)
assert L.k == PL.TRIM_RANGE[1]                                   # ... within the range
L.sample(t + 10_000, 0.8, 1000, False, True)
assert L.k == 1.0                                                # no cap in force: no trim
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
    c.set_setting("power_limit", 1000.0)
    g = c.current_step()
    assert g["q_set"] == 4.0 and g["power_cap"] == 4.0 and g["flow"] < 38.0 and g["guard"].startswith("power limit"), g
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
    c.set_setting("power_limit", 1000.0)                          # 1 kW × COP 4: 4 kW, also for the next step
    c.update_target()
    FC = importlib.import_module("wpo.freqctl")
    hz_cap = FC.hz_for(4.0, nxt.get("t_out"), c.params(), c.hz_corr.value)
    hz_raw = FC.hz_for(6.0, nxt.get("t_out"), c.params(), c.hz_corr.value)
    want = c.target_info["freq_wanted"]
    assert "early" in (c.target_reason or "") or want is not None, c.target_reason
    assert abs(want - round(hz_cap, 1)) < 0.11 and want < hz_raw - 3, (want, hz_cap, hz_raw, c.target_reason)
    print(f"early ramp within the power limit ok ({want} Hz wanted; uncapped it would be {hz_raw:.1f})")

asyncio.run(_early())
