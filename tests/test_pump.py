"""Pump duty: the curve fit on the calibration measured on 3 Dec 2026 (WH-MDC05J3E5, compressor off), the plan's pump
flow (step_physics.pump_choice: least heat pump + pump electricity), the calibration sequence against a simulated pump,
and steering through the coordinator (the duty for the plan's flow)."""
import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
import importlib
import numpy as np
P = importlib.import_module("wpo.models.pump_model")

# (duty, rpm, l/min, S0 watts incl. ~7 W idle), measured: below 80 the pump stays at its floor
PTS = [(64, 1400, 11.25, 17.0), (72, 1400, 11.23, 17.0), (80, 1400, 11.30, 17.1), (84, 1553, 13.06, 20.7),
       (88, 1750, 15.02, 22.3), (92, 1853, 16.30, 25.0), (96, 2049, 18.00, 29.0), (100, 2200, 19.51, 33.0),
       (104, 2350, 21.11, 38.0), (108, 2500, 22.63, 44.0), (112, 2637, 23.93, 49.0), (116, 2750, 25.15, 54.0),
       (120, 2866, 26.18, 58.7)]

c = P.PumpCurve.fit(PTS, 1.0)
assert c is not None and c.floor_duty == 80 and abs(c.floor_rpm - 1400) < 1, c
assert abs(c.flow(96) - 18.0) < 0.3 and abs(c.flow(80) - 11.3) < 0.3 and abs(c.flow(70) - c.flow(80)) < 1e-9
assert c.p0 is not None and abs(c.watts(96) - 29.0) < 1.5 and abs(c.watts(120) - 58.7) < 3.0 and c.rms_w < 1.5, c.summary()   # the speed bends a little below the line at the top
assert P.PumpCurve.from_dict(c.to_dict()).to_dict() == c.to_dict()
# without watts (no meter): no power curve (the plan then takes the fitted model's own pump power)
c2 = P.PumpCurve.fit([(d, r, f, None) for d, r, f, _ in PTS])
assert c2.p0 is None
# a meter in 200 W steps (HeishaMon's own consumption): no usable power curve
c3 = P.PumpCurve.fit([(d, r, f, 200.0 * (i % 2)) for i, (d, r, f, _) in enumerate(PTS)])
assert c3 is not None and c3.p0 is None
# not a pump curve: flat readings
assert P.PumpCurve.fit([(d, 1400, 11.3, 17) for d, *_ in PTS]) is None


# ---- the plan's pump flow: the least heat pump + pump electricity over the curve's flows
O = importlib.import_module("wpo.plan.optimizer"); M = importlib.import_module("wpo.models.house_model")
SP = importlib.import_module("wpo.plan.step_physics")


class FlowUnit:
    """A stand-in map with a flow axis: the compressor's electricity rises 3 % per K of outlet (a lower pump flow:
    a higher outlet for the same mean water); the pump's power at each flow from the calibrated curve, as the
    integration's map has it (unit.pump_kw_at)."""
    def by_heat(self, q, air, flow=None, rh=None, irr=None, wind=None, lpm=None):
        return 30.0, q / 4.0 * (1 + 0.03 * (flow - 30.0)) + self.pump_kw(lpm)

    def pump_kw(self, lpm):
        return np.vectorize(c.watts_at_flow)(lpm) / 1000.0


pp = M.Params(unit=FlowUnit())
flows = tuple((round(c.flow(d), 2), c.watts(d) / 1000.0) for d in range(80, 121, 4))
lpm, e = SP.pump_choice(pp, O.Settings(pump_flows=flows), 4.5, 35.0, 5.0)
cost = lambda q, l, w: FlowUnit().by_heat(q, 5.0, 35.0 + q / (4.186 * l / 60) / 2, lpm=l)[1]     # (no loop_dt: mean = 35)
assert 13.0 < lpm < 26.5 and all(e <= cost(4.5, l, w) + 1e-12 for l, w in flows), (lpm, e, [round(cost(4.5, l, w), 4) for l, w in flows])
lo_q = SP.pump_choice(pp, O.Settings(pump_flows=flows), 2.0, 30.0, 5.0)[0]
assert lo_q <= lpm, (lo_q, lpm)                                        # less heat: a lower flow is enough
assert SP.pump_choice(pp, O.Settings(), 4.5, 35.0, 5.0) is None          # no pump steering: the usual flow
table = SP.pump_choice(pp, O.Settings(pump_flows=flows), np.array([[2.0], [4.5]]), np.array([30.0, 35.0, 40.0]), 5.0)
assert table[0].shape == table[1].shape == (2, 3) and (table[0][1, 1], table[1][1, 1]) == (lpm, e) and table[0][0, 0] == lo_q
assert abs(SP.cop_at(pp, O.Settings(pump_flows=flows), 4.5, 35.0, 5.0) - 4.5 / e) < 1e-9
print(f"plan's pump flow: {lpm:.1f} l/min at 4.5 kW, {lo_q:.1f} at 2 kW")

# ---- the calibration against a simulated pump (the measured curve, an S0 meter lagging 90 s)
def sim(duty_hist, t):
    d = next(v for ts, v in reversed(duty_hist) if ts <= t)
    lag = next(v for ts, v in reversed(duty_hist) if ts <= t - 90) if t - 90 >= duty_hist[0][0] else d
    return c.rpm(d), c.flow(d), c.watts(lag)


cal = P.Calibration.start(0.0, 96, 64, 254)
assert cal.grid == [76, 112, 80, 84, 88, 92, 96, 100, 104, 108], cal.grid
hist, t = [(0.0, cal.duty_now())], 0.0
while not cal.done:
    t += 5.0
    r, f, w = sim(hist, t)
    d = cal.update(t, r, f, None)                      # about a minute per duty: no watts (#72)
    if d != hist[-1][1]:
        hist.append((t, d))
assert cal.duty_now() == 96 and len(cal.points) == 10 and abs(t - P.Calibration.duration_s(10)) <= 5 * 10, (t, cal.points)
assert P.Calibration.duration_s(10) <= 12 * 60                    # with the compressor's stop: about 15 minutes in all
cf = P.PumpCurve.fit(cal.points)
assert cf.floor_duty == 80 and abs(cf.flow(96) - c.flow(96)) < 0.1 and cf.p0 is None, cf.summary()
cf.keep_power(c)                                                   # watts per speed: the earlier calibration's
assert cf.p0 == c.p0 and cf.p3 == c.p3 and abs(cf.watts(100) - c.watts(100)) < 1.0, cf.summary()
assert P.PumpCurve.fit(cal.points).keep_power(None).p0 is None
# #72: the pump runs its own speed whatever the duty (ΔT mode, compressor off): stopped after two duties
cal = P.Calibration.start(0.0, 138, 64, 254); t = 0.0
while not cal.done:
    t += 5.0; cal.update(t, 1550.0, 9.5, None)
assert cal.why == P.STUCK_WHY and len(cal.points) == 2 and cal.duty_now() == 138, (cal.why, cal.points)
# ... looked lower too, when allowed: still one speed down to the lowest duty, so it does not follow
cal = P.Calibration.start(0.0, 138, 64, 254, search=True); t = 0.0
while not cal.done:
    t += 5.0; cal.update(t, 1550.0, 9.5, None)
assert cal.why == P.STUCK_WHY and cal.duty_now() == 138 and len(cal.points) == 3, (cal.why, t)


# #145: the user's duty (200) far above the pump's top speed: the lowest and the highest duty give one flow, and
# it measures below them, in the same time
def ceiling_run(base, top_duty, hi=254, floor=None):
    """A calibration of the measured pump with a top speed at top_duty; (the calibration, seconds)."""
    cal, t = P.Calibration.start(0.0, base, 64, hi, floor=floor, search=True), 0.0
    while not cal.done:
        t += 5.0
        d = min(cal.duty_now(), top_duty)
        cal.update(t, c.rpm(d), c.flow(d), None)
        assert cal.progress(t)["minutes_left"] >= 0 and t < 3600
    return cal, t


for base, top, floor in ((200, 130, 80), (200, 130, None), (250, 118, 80), (150, 128, None), (254, 175, 80), (130, 118, 80),
                         (153, 142, None)):
    cal, t = ceiling_run(base, top, floor=floor)
    cc = P.PumpCurve.fit(cal.points)
    assert cal.why is None and cal.duty_now() == base and t <= 11.8 * 60 and len(cal.points) == 10, (base, top, cal.why, t)
    assert cc is not None and -2 <= cc.duty_max - top <= 16, (base, top, cc and cc.summary(), cal.points)
    print(f"duty {base}, top speed at {top}: {t / 60:.0f} min, duties {[p[0] for p in cc.points]}, top found at {cc.duty_max}")
    for d in range(max(cc.floor_duty + 6, 90), top - 8, 4):
        assert abs(cc.flow(d) - c.flow(d)) < 0.8, (base, top, d, cc.flow(d), c.flow(d))
    assert abs(cc.flow(base) - c.flow(top)) < 0.8, (cc.flow(base), c.flow(top))     # above it: no more flow
    assert P.PumpCurve.from_dict(cc.to_dict()) == cc
    # running at the user's own high duty says nothing about the line below
    lt = P.LiveTrim()
    for k in range(200):
        lt.update(k * 10.0, cc, base, c.rpm(top), c.flow(top), True)
    assert abs(lt.apply(cc, 2000.0).flow(100) - cc.flow(100)) < 0.5, lt.info(cc, 2000.0)
assert [len(ceiling_run(96, x)[0].points) for x in (254, 104)] == [10, 10]     # a usual duty: the ten duties as before
assert P.PumpCurve.fit(ceiling_run(96, 254)[0].points).rpm_cap is None
cal = P.Calibration.start(0.0, 96, 64, 254); cal.update(10, 1400, 11, 17); cal.abort("the compressor started")
assert cal.done and cal.duty_now() == 96 and cal.why
# discovery: HeishaMon's max pump duty (SET15) and pump speed (TOP65), by topic id or by name
Dsc = importlib.import_module("wpo.ha.discovery")
E = [Dsc.Ent("number.panasonic_heat_pump_main_max_pump_duty", "aquarea", "abc-SET15"),
     Dsc.Ent("sensor.panasonic_heat_pump_main_pump_speed", "aquarea", "abc-TOP65"),
     Dsc.Ent("sensor.panasonic_heat_pump_main_pump_duty", "aquarea", "abc-TOP93")]
hp = Dsc.find_heat_pump(E)
assert hp["pump_duty_set"][0] == "number.panasonic_heat_pump_main_max_pump_duty" and hp["pump_speed"][0].endswith("pump_speed"), hp
hp = Dsc.find_heat_pump([Dsc.Ent("number.aquarea_max_pump_duty", "aquarea", "x"), Dsc.Ent("sensor.aquarea_pump_speed", "aquarea", "y")])
assert hp["pump_duty_set"][0] == "number.aquarea_max_pump_duty" and hp["pump_speed"][0] == "sensor.aquarea_pump_speed", hp
# HeishaMon's pump flow rate mode (#72): the select SET42 before the sensor TOP106
hp = Dsc.find_heat_pump([Dsc.Ent("sensor.panasonic_heat_pump_main_pump_flowrate_mode", "aquarea", "abc-TOP106"),
                         Dsc.Ent("select.panasonic_heat_pump_main_pump_flowrate_mode", "aquarea", "abc-SET42")])
assert hp["pump_mode"][0] == "select.panasonic_heat_pump_main_pump_flowrate_mode", hp
print("pump curve and calibration tests ok")


# ---- through the coordinator: steering per plan step, back to the user's duty, the calibration start and stop
async def main():
    T.src.update({"pump_duty_set": "number.pump_duty", "pump_speed": "sensor.pump_rpm", "water_target_set": "number.z1"})
    hass, co = T.setup(T.fc)
    st = hass.states
    st.set("number.pump_duty", 96.0, {"min": 64, "max": 254}); st.set("sensor.pump_rpm", 2050); st.set("number.z1", 30.0)
    co.live.update_target()
    await co.planner.async_replan()
    co.settings["mode"] = "on"
    calls = lambda: [x for x in hass.services.calls if x[2].get("entity_id") == "number.pump_duty"]

    async def tick():
        co.live.update_target(); await asyncio.sleep(0)

    # no curve: nothing sent, the user's duty is remembered
    co.settings["control_pump"] = True
    await tick()
    assert calls() == [] and co.pump.pump_base == 96, calls()
    co.pump.pump_curve = c
    # planned off, compressor off: the floor duty at once
    for s in co.planner.plan.steps: s["q_set"], s["mode"] = 0.0, "off"
    st.set("sensor.freq", 0); st.set("sensor.hp_heat", 0, {"unit_of_measurement": "W"})
    await tick()
    assert calls()[-1][2]["value"] == 80, calls()
    st.set("number.pump_duty", 80.0)
    # the plan heats again: the duty for the plan's pump flow at once (the lowest duty giving at least that flow)
    co.live.heating.stop = time.time() - 3600                            # past the min off time
    for s in co.planner.plan.steps: s["q_set"], s["mode"], s["pump_lpm_plan"] = 3.5, "normal", 15.0
    await tick()
    v = calls()[-1][2]["value"]
    assert v == min(d for d in c.duties() if c.flow(d) >= 14.95), (v, co.pump.pump_want)
    co._loop_dt = None                                          # steered, heating steps: the ΔT table's pump choice
    co.local_fit.params()                                                 # gets the fitted model (11 Dec: NoUnit on every update)
    st.set("number.pump_duty", float(v)); st.set("sensor.freq", 30)
    n = len(calls())
    # hot water: back to the user's duty
    st.set("sensor.valve", "Tank")
    await tick()
    assert calls()[-1][2]["value"] == 96 and len(calls()) == n + 1, calls()
    st.set("number.pump_duty", 96.0); st.set("sensor.valve", "Room")
    await tick()
    st.set("number.pump_duty", float(calls()[-1][2]["value"]))
    # steering switched off: back to the user's duty once
    co.settings["control_pump"] = False
    await tick()
    assert calls()[-1][2]["value"] == 96, calls()
    st.set("number.pump_duty", 96.0)
    n = len(calls())
    await tick()
    assert len(calls()) == n
    # calibration (#72): asked, it starts right away: the steering holds the compressor off until it has stopped,
    # whatever the plan; not in another mode
    co.settings["mode"] = "shadow"
    co.pump.request_pump_calibration()
    assert not co.pump.pump_cal_asked and "mode on" in co.pump.pump_cal_msg
    co.settings["mode"] = "on"
    co.pump.request_pump_calibration()
    await tick()
    assert co.pump.pump_cal is None and co.pump.pump_cal_asked and co.pump.cal_hold()     # the compressor runs
    assert "compressor still runs" in co.pump.pump_cal_msg and co.pump.cal_progress(time.time())["phase"] == "stopping"
    assert (co.planner.plan.steps[0].get("q_set") or 0) > 0                         # the plan still heats ...
    zc = [x for x in hass.services.calls if x[2].get("entity_id") == "number.z1"]   # ... but the target is the lowest
    assert zc and zc[-1][2]["value"] == co.planner.target_settings().t_low, (zc[-3:], co.planner.target_settings().t_low)
    st.set("sensor.freq", 0)
    await tick()
    assert co.pump.pump_cal is not None and calls()[-1][2]["value"] == co.pump.pump_cal.grid[0] == 76, (calls(), co.pump.pump_cal_msg)
    assert co.pump._pump_stored()["restore"] == 96                             # a restart would put 96 back
    st.set("number.pump_duty", 76.0); st.set("sensor.pump_rpm", 1400)
    st.set("sensor.freq", 30)                                             # the compressor starts: stop, back to 96
    await tick()
    assert co.pump.pump_cal is None and calls()[-1][2]["value"] == 96 and "stopped" in co.pump.pump_cal_msg, (calls(), co.pump.pump_cal_msg)
    assert not co.pump.cal_hold() and any(w["item"] == "pump" for w in co.write_log.since(0))   # duty writes logged
    # it may look lower (#145), but not where the heat pump sets the pump speed itself
    for cap in (False, True):
        co.pump.duty_is_cap = lambda: cap
        st.set("number.pump_duty", 96.0); st.set("sensor.freq", 0)
        co.pump.request_pump_calibration(); await tick()
        assert (co.pump.pump_cal.lowest is None) is cap, co.pump.pump_cal
        assert co.pump.pump_cal_msg.endswith("duties 76..112"), co.pump.pump_cal_msg
        st.set("sensor.freq", 30); await tick()
        assert co.pump.pump_cal is None
    del co.pump.duty_is_cap
    # an H series unit without TOP106 or a curve: the max duty is likely only a cap (#103); a J, or a calibrated one, not
    keep = (co.local_fit.model_code, co.pump.pump_curve)
    for code, curve, want in (("MDC05H3E5", None, True), ("MXC12H9E8", None, True), ("UD12HE8", None, True),
                              ("UD07JE5", None, False), ("MDC05H3E5", c, False), (None, None, False)):
        co.local_fit.model_code, co.pump.pump_curve = code, curve
        assert co.pump.duty_is_cap() is want and co.pump.pump_attrs()["duty_is_cap"] is want, code
    co.local_fit.model_code, co.pump.pump_curve = keep
    # the panel's pattern for the stopped message fits the text made here
    js = open("custom_components/wp_optimizer/frontend/heishaopt-panel.js", encoding="utf-8").read()
    from wpo.heatpump.pump_live import CAP_HINT
    assert f"({P.STUCK_WHY})" in js and CAP_HINT.lstrip("; ") in js
    # the pump flow rate mode (TOP106 / SET42): ΔT → the owner's press switches it to maximum flow, logged
    st.set("select.pump_mode", "DeltaT", {"options": ["DeltaT", "Maximum flow"]}); co._sources["pump_mode"] = "select.pump_mode"
    assert co.pump.pump_mode_delta_t()
    await co.pump.async_pump_max_duty_mode()
    sc = [x for x in hass.services.calls if x[2].get("entity_id") == "select.pump_mode"]
    assert sc and sc[-1][2]["option"] == "Maximum flow" and any(w["item"] == "pump_mode" for w in co.write_log.since(0)), sc
    st.set("select.pump_mode", "Maximum flow", {"options": ["DeltaT", "Maximum flow"]})
    try:
        await co.pump.async_pump_max_duty_mode(); raise AssertionError("switched twice")
    except ValueError as e:
        assert "already" in str(e)
    co._sources["pump_mode"] = "sensor.pump_mode"; st.set("sensor.pump_mode", "DeltaT")
    try:
        await co.pump.async_pump_max_duty_mode(); raise AssertionError("a sensor written")
    except ValueError as e:
        assert "read-only" in str(e)
    # the compressor does not stop within the wait: not started, the hold ends
    co.pump.request_pump_calibration(); co.pump._cal_asked_at = time.time() - P.CAL_STOP_WAIT_S - 1
    await tick()
    assert not co.pump.pump_cal_asked and not co.pump.cal_hold() and "not started" in co.pump.pump_cal_msg, co.pump.pump_cal_msg
    assert co.pump.pump_curve is c                                             # unchanged
    a = co.pump.pump_attrs()
    assert a["curve"]["floor_duty"] == 80 and a["user_duty"] == 96, a
    # the panel's graph: the measured points and the fitted curve as [l/min, W] over the calibrated duties
    cl = a["curve_line"]
    assert a["points"] and len(a["points"][0]) == 4
    assert c.p0 is not None and cl and cl[0][0] < cl[-1][0] and all(cl[i][1] <= cl[i + 1][1] for i in range(len(cl) - 1)), cl
    assert abs(cl[-1][0] - c.flow(c.duty_max)) < 0.1 and abs(cl[-1][1] - c.watts(c.duty_max)) < 0.6, (cl[-1], c.duty_max)
    from wpo.heatpump.pump_live import curve_line
    assert curve_line(None) is None
    # a restart during a calibration: the stored duty is put back
    hass2, co2 = T.setup(T.fc)
    hass2.states.set("number.pump_duty", 76.0, {"min": 64, "max": 254}); hass2.states.set("sensor.pump_rpm", 1400)
    co2.pump._pump_load({"curve": c.to_dict(), "base": 96, "restore": 96})
    co2.settings["mode"] = "on"
    co2.live.update_target(); await asyncio.sleep(0)
    assert ("number", "set_value", {"entity_id": "number.pump_duty", "value": 96}) in hass2.services.calls, hass2.services.calls
    # the curve from points measured by hand (service wp_optimizer.set_pump_curve)
    co2.pump.pump_curve = None
    msg = co2.pump.set_pump_curve([list(p) for p in PTS])
    assert co2.pump.pump_curve is not None and co2.pump.pump_curve.floor_duty == 80 and msg.startswith("pump curve set"), msg
    assert "unchanged" in co2.pump.set_pump_curve([[80, 1400, 11.3, None]]) and co2.pump.pump_curve.floor_duty == 80
    # the expected return temperature of a plan step (dashboard): mean flow − heat / (4.186 · l/min / 60)
    co2.pump.pump_curve = c; co2.pump.pump_base = 96; co2.settings["control_pump"] = False
    st = {"q": 2.9, "flow": 31.0, "t_out": 6.0, "rh": 85, "irr": 0, "wind": 10}
    lpm = c.flow(96)
    assert abs(co2.pump.plan_pump(st)[1] - round(31.0 - 2.9 / (lpm / 60 * 4.186), 2)) < 1e-9, (co2.pump.plan_pump(st)[1], lpm)
    co2.settings["control_pump"] = True                                   # the plan's pump flow
    st["pump_lpm_plan"] = 15.0
    r = co2.pump.plan_pump(st)[1]
    assert r is not None and 26.0 < r < 29.5, r
    assert co2.pump.plan_pump({"q": 0.0, "flow": None})[1] is None              # off: no return
    lo = co2.pump.plan_pump({"q": 0.0, "flow": None})[0]                       # off, steering: the lowest duty
    assert lo is not None and lo >= float(co2.settings["pump_min_flow"]) - 0.05, lo
    assert co2.pump.plan_pump(st)[0] is not None and co2.pump.plan_pump(st)[0] >= lo, co2.pump.plan_pump(st)
    # Pump: maximum flow while heating (#66, noise): the plan's flows and the duty for a step stay at or below it;
    # 0 is no limit; the minimum flow wins where the two leave nothing
    top = c.flow(c.duty_max)
    assert max(f for f, _ in co2.pump.pump_flows()) > 14.0 + 0.05 or top <= 14.0, (co2.pump.pump_flows(), top)
    co2.settings["pump_max_flow"] = 14.0
    assert co2.pump.pump_flows() and max(f for f, _ in co2.pump.pump_flows()) <= 14.0 + 0.05, co2.pump.pump_flows()
    d, _why = co2.pump._duty_for_plan(c, {"pump_lpm_plan": 30.0}, 96)
    assert c.flow(d) <= 14.0 + 0.05 and c.flow(d) >= float(co2.settings["pump_min_flow"]) - 0.05, (d, c.flow(d))
    co2.settings["pump_max_flow"] = 5.0                                       # below the minimum flow: the minimum wins
    d, _why = co2.pump._duty_for_plan(c, {"pump_lpm_plan": 30.0}, 96)
    assert c.flow(d) >= float(co2.settings["pump_min_flow"]) - 0.05, (d, c.flow(d))
    co2.settings["pump_max_flow"] = 0.0                                       # no limit: the highest duty again
    assert co2.pump._duty_for_plan(c, {"pump_lpm_plan": 99.0}, 96)[0] == c.duty_max
    co2.pump.pump_curve = None                                                 # no curve: the measured pump flow
    hass2.states.set(co2.sources.get("pump_flow") or "sensor.pump_flow", 12.0)
    co2.sources["pump_flow"] = co2.sources.get("pump_flow") or "sensor.pump_flow"
    assert abs(co2.pump.plan_pump(st)[1] - round(31.0 - 2.9 / (12.0 / 60 * 4.186), 2)) < 1e-9, co2.pump.plan_pump(st)
    print("pump steering (coordinator) tests ok")

    # a stale duty reading (HeishaMon republishing an old value, 6 Dec) is judged by the pump's flow, not taken as a
    # change by someone else; a real change (the flow follows it) is
    PM = importlib.import_module("wpo.heatpump.pump_live")
    co2.pump.pump_curve = c
    fsrc = co2.sources["pump_flow"]; ssrc = co2.sources.get("pump_speed") or "sensor.pump_rpm"
    co2.sources["pump_speed"] = ssrc; dsrc = co2.sources.get("pump_duty") or "number.pump_duty"; co2.sources["pump_duty"] = dsrc
    t0 = 1_000_000.0
    co2.live.controller.sent["pump"] = (t0 - 600, 83)
    hass2.states.set(dsrc, 83.0); assert co2.pump.duty_seen(t0) == 83.0
    hass2.states.set(dsrc, 96.0); hass2.states.set(ssrc, 1500); hass2.states.set(fsrc, c.flow(83))
    assert co2.pump.duty_seen(t0) is None and co2.pump.duty_seen(t0 + PM.DUTY_JUDGE_S - 1) is None       # judging
    assert co2.pump.duty_seen(t0 + PM.DUTY_JUDGE_S + 1) == 83.0                                      # the pump runs at 83: stale
    hass2.states.set(fsrc, c.flow(96))
    assert co2.pump.duty_seen(t0 + PM.DUTY_JUDGE_S + 2) == 96.0                                      # the flow follows: real
    hass2.states.set(ssrc, 0)
    assert co2.pump.duty_seen(t0 + PM.DUTY_JUDGE_S + 3) is None                                      # pump off: cannot tell
    print("stale duty reading judged by the pump ok")

    # the calibration records the water temperatures per step: the drop over the unit per flow
    PC2 = importlib.import_module("wpo.models.pump_model")
    cal = PC2.Calibration.start(0.0, 96, 64, 254)
    t = 0.0
    while not cal.done:
        d = cal.duty_now(); f = 8.0 + (d - 64) * 0.2
        drop = 0.3 + 0.6 * (12.0 / f)                      # a constant 0.3 K plus a loss ∝ 1/flow
        cal.update(t, 1000 + 10 * d, f, 20.0, (30.0 + drop / 2, 30.0 - drop / 2, 29.5, 18.0))
        t += 10.0
    assert len(cal.temps) == len(cal.points) and len(cal.temps) >= 3, (cal.temps, cal.points)
    sm = PM.cal_drop({"at": t, "points": cal.temps})
    assert abs(sm["constant_drop_k"] - 0.3) < 0.05 and sm["loss_w_per_k"] > 0, sm
    assert sm["inlet_minus_exchanger_change_k"] > 0 and "exchanger_minus_outlet_change_k" in sm, sm
    assert PC2.Calibration.make_grid(96, 64, 254, wide=True) == [76, 84, 92, 100, 108, 116, 124, 132, 140, 148], \
        PC2.Calibration.make_grid(96, 64, 254, wide=True)
    # a Model's duty floor (the L: 80, lower duties run as 80): the grid starts there and keeps its length
    assert PC2.Calibration.make_grid(96, 64, 254) == [76, 80, 84, 88, 92, 96, 100, 104, 108, 112]
    assert PC2.Calibration.make_grid(96, 64, 254, floor=80) == [80, 84, 88, 92, 96, 100, 104, 108, 112, 116]
    assert PC2.Calibration.make_grid(70, 64, 254, floor=80) == [80, 84, 88, 92, 96, 100, 104, 108, 112, 116]
    assert PC2.Calibration.make_grid(110, 64, 254, floor=80) == PC2.Calibration.make_grid(110, 64, 254)   # above it: as before
    assert PC2.Calibration.make_grid(96, 64, 254, wide=True, floor=80)[0] == 80
    assert PC2.Calibration.start(0.0, 70, 64, 254, floor=80).grid[0] == 80
    print("calibration temperatures and the drop per flow ok")


asyncio.run(main())

# ---- live correction while running (8 Dec flow steps, compressor on): duty 94 1888 rpm, 112 2546, 130 3100 (a ceiling)
L = P.LiveTrim()
t = 0.0
def hold(duty, rpm, flow, mins=10):
    global t
    for _ in range(int(mins * 6)):
        L.update(t, c, duty, rpm, flow, True); t += 10.0
for d, r in ((94, 1888), (112, 2546), (130, 3100)):
    hold(d, r, c.flow_c * r + c.flow_f0)
off, cap = L.offset_cap(c, t)
line = lambda d: c.rpm_a + c.rpm_b * d
assert abs(off - ((1888 - line(94)) + (2546 - line(112))) / 2) < 60 and cap is not None and abs(cap - 3100) < 5, (off, cap)
cl = L.apply(c, t)
assert abs(cl.rpm(94) - 1888) < 2 and abs(cl.rpm(130) - 3100) < 2 and cl.rpm(150) <= 3100.5    # no more speed above the ceiling
assert abs(cl.rpm(100) - (line(100) + off)) < 1                                          # an unmeasured duty: line + offset
assert abs(L.flow_k - 1.0) < 0.01
# the steering then asks a higher duty for the same flow when the pump runs slower than calibrated
want = 18.0
d_cal = next(d for d in c.duties() if c.flow(d) >= want); d_live = next(d for d in cl.duties() if cl.flow(d) >= want)
assert d_live >= d_cal, (d_cal, d_live)
# the circuit: 10 % less flow per speed (a valve closed) is followed, within the range
L2 = P.LiveTrim(); t = 0.0
for _ in range(600):
    L2.update(t, c, 96, 2049, 0.9 * (c.flow_c * 2049 + c.flow_f0), True); t += 10.0
assert abs(L2.flow_k - 0.9) < 0.02 and abs(L2.apply(c, t).flow(96) - 0.9 * c.flow(96)) < 0.3
# not learned while off, a duty just changed, or a stale reading; stored and restored
L3 = P.LiveTrim(); L3.update(0, c, 96, 2049, 18.0, False); L3.update(10, c, 96, 2049, 18.0, True); L3.update(100, c, 96, 2049, 18.0, True)
assert not L3.seen
assert P.LiveTrim.from_dict(L.to_dict()).to_dict() == L.to_dict() and P.LiveTrim.from_dict({"seen": {"x": 1}}).seen == {}
assert L.apply(c, t + 15 * 86400).rpm_seen == {}                                          # forgotten after 14 days
print("live pump correction ok")
