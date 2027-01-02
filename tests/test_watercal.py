"""The water sensors' absolute offset (measured_history.WaterCal): estimated from circulation with the compressor off against the
exchanger sensor, checked against the condensing temperature, applied to the models' rows; the steering's water aim
converted back to the heat pump's readings."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
WC = importlib.import_module("wpo.history.measured_history")

def series(off: float, days: int = 3, outlet_over_tc: float = -1.5):
    """5-minute rows: per hour 40 min running at 19 Hz then 20 min off with the pump on; readings = true + off."""
    rows, ts = [], 1.79e9
    for k in range(12 * 24 * days):
        on = (k % 12) < 8
        water = 30.0
        tc = water + 3.0 - outlet_over_tc - 1.5 if on else None        # true outlet = water + 1.5
        p_g = (_psat(tc) - 0.101325) * 1000 if on else None
        rows.append({"ts": ts + k * 300, "f": 19.0 if on else 0.0, "lpm": 13.0, "dhw": 0.0,
                     "flow": (water + 1.5 if on else water) + off, "inlet": (water - 1.5 if on else water) + off,
                     "hex": (water + 1.5 if on else water), "hp_p": p_g, "flow_min": water + off})
    return rows

CAT = importlib.import_module("wpo.models.catalogue")
TSAT = WC.tsat_from(CAT.entry_for("MDC05J3E5")["refrigerant"]["tsat"])   # the Model's refrigerant (R32, the catalogue)


def _psat(tc: float) -> float:
    """MPa at which the catalogue's saturation temperature is tc (the inverse, by bisection)."""
    lo, hi = 0.05, 6.0
    for _ in range(60):
        mid = (lo * hi) ** 0.5
        lo, hi = (mid, hi) if TSAT(mid) < tc else (lo, mid)
    return (lo * hi) ** 0.5


def _wc():
    w = WC.WaterCal(); w.tsat = TSAT; w.set_model_range(15.6, 19.5)   # J: 15.6-27.3 Hz
    return w


w = _wc()
w.estimate(series(2.0))
assert w.days and abs(w.offset(1.79e9 + 86400) - 2.0) < 0.05, (w.days, w.note)
assert w.check["ok"] is True, w.check
assert "lower both" in w.advice(1.79e9) and "2.0 K" in w.advice(1.79e9), w.advice(1.79e9)
wl = _wc(); wl.estimate(series(-1.1)); low = wl.advice(1.79e9)                 # readings too low: the offsets up (#89)
assert low and "read -1.1 K" in low and "raise both" in low and "by 1.0 K" in low and "lower" not in low, low
rows = series(2.0); n = w.correct_rows(rows)
assert n == len(rows) and abs(rows[0]["flow"] - 31.5) < 1e-9 and abs(rows[0]["inlet"] - 28.5) < 1e-9
w0 = _wc(); w0.estimate(series(0.0)); assert abs(w0.offset(1.79e9)) < 0.05 and w0.advice(1.79e9) is None
# the physics bound: an offset that leaves the corrected outlet far above the condensing temperature is not used
wb = _wc(); rb = series(2.0)
for r in rb:
    if r["hex"] is not None: r["hex"] += 3.0                                   # a wrong exchanger reading
wb.estimate(rb); assert not wb.days and "not used" in wb.note, wb.note
# ... but only in steady heating: a start, a stop or the end of a tank run far above the bound says nothing (#100)
wt = _wc(); rt = series(0.3)
for k, r in enumerate(rt):
    if k % 12 in (0, 7): r["hp_p"] = (_psat(19.0) - 0.101325) * 1000            # start and stop: 12 K over the bound
wt.estimate(rt); assert wt.days and abs(wt.offset(1.79e9 + 86400) - 0.3) < 0.05 and wt.check["ok"] is True, (wt.note, wt.check)
wf = _wc(); wf.estimate([r for k, r in enumerate(rt) if k % 12 not in (2, 3, 4, 5, 6)])   # no steady heating: nothing to refuse by
assert wf.days and wf.check["ok"] is None and wf.check["periods"] == 0, (wf.note, wf.check)
# a change (the menu offset altered) is a step, the history before it keeps its own offset
r1, r2 = series(2.0, 3), series(0.0, 3)
for r in r2: r["ts"] += 3 * 86400
wc = _wc(); wc.estimate(r1 + r2)
assert abs(wc.offset(1.79e9 + 86400) - 2.0) < 0.05 and abs(wc.offset(1.79e9 + 5 * 86400)) < 0.05, wc.days
# #71: the sensors recalibrated by 0.7 K late on a day: that day half way (-0.57), the next one at the new value;
# against the stretch's median (-0.68) the new day is a change, so the offset now is the new one, not the old median
d0 = 1.79e9
wj = _wc(); wj.days = [(d0 + i * 86400, o, 20) for i, o in enumerate((-0.63, -0.69, -0.72, -0.59, -0.70, -0.68, -0.57, -0.13))]
assert abs(wj.offset(d0 + 7.5 * 86400) + 0.13) < 0.01 and abs(wj.offset(d0 + 86400) + 0.68) < 0.01, (wj.offset(d0 + 7.5 * 86400), wj._stretches(wj.days))
wn = _wc(); wn.days = [(d0 + i * 86400, o, 20) for i, o in enumerate((-0.63, -0.69, -0.72, -0.59, -0.70, -0.68))]
assert wn._stretches(wn.days) == [(0, 5)], wn._stretches(wn.days)        # the daily scatter is no change
print("water calibration ok")

async def _run():
    hass, c = T.setup(T.fc)
    assert c.settings["correct_water_temps"] is True and c.water_off() == 0.0      # no estimate yet: no correction
    c.watercal.days = [(_t.time() - 86400, 2.0, 12)]
    assert abs(c.water_off() - 2.0) < 1e-9
    c.settings["correct_water_temps"] = False
    assert c.water_off() == 0.0
    c.settings["correct_water_temps"] = True
    assert c._stored()["watercal"][0][1] == 2.0
    # the steering: the plan's (true) water aim goes to the target decision as the heat pump reads it (+ offset)
    import importlib as _il
    L = _il.import_module("wpo.heatpump.live"); seen = []
    real = L.decide
    L.decide = lambda step, qmn, live, ts: (seen.append(step), real(step, qmn, live, ts))[1]
    c._started = _t.time() - 3600
    await c.planner.async_replan()
    # the plan's water target is the one it would send: from the flow + the offset (the heat pump's raw scale)
    TG = _il.import_module("wpo.heatpump.water_target"); ts = c.planner.target_settings()
    for st in c.planner.plan.steps:
        cmd = {**st, "flow": st["flow"] + 2.0} if st.get("flow") is not None else st
        assert st["water_target"] == TG.planned_target(cmd, ts), st
    assert any(st.get("flow") is not None and st.get("q_set", 0) > 0 and st.get("mode") != "low"
               and st["water_target"] != TG.planned_target(st, ts)
               for st in c.planner.plan.steps), "no plan step where the offset shows in the target"
    print("plan water target on the heat pump's raw scale ok")
    c.settings["mode"] = "on"
    c.live.update_target()
    L.decide = real
    got = [x for x in seen if x is not None and x.get("flow") is not None]
    # the step decided on (the current one, or the next near its boundary: the early ramp)
    st = c.planner.step_at(got[-1]["ts"]) if got and got[-1].get("ts") is not None else c.planner.step_at(_t.time())
    if st is not None and st.get("flow") is not None and got:
        assert abs(got[-1]["flow"] - (st["flow"] + 2.0)) < 1e-9, (got[-1]["flow"], st["flow"])
        print("steering aim converted back to the heat pump's readings ok")
    print("water calibration in the coordinator ok")
asyncio.run(_run())
