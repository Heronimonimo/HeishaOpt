"""An optional heat meter (history/heat_meter.py): its flow (units converted), outlet and inlet replace HeishaMon's
corrected readings as the measured truth; every write to the heat pump stays on HeishaMon's raw scale (the offset of
HeishaMon's outlet against the meter's, learned from the two in parallel); the fit takes the meter's history where
it has it and HeishaMon's corrected values before that."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import test_coordinator_smoke as T0   # noqa: E402   (its stand-in HA and setup; does not run its main)
import importlib   # noqa: E402

HM = importlib.import_module("wpo.history.heat_meter")
MH = importlib.import_module("wpo.history.measured_history")
RC = importlib.import_module("wpo.history.recorder")
WT = importlib.import_module("wpo.heatpump.water_target")

# ---- units: the flow in l/min from l/min, l/h, m³/h; anything else is not a flow
assert HM.to_lpm(12.0, "l/min") == 12.0 and HM.to_lpm(12.0, "L/min") == 12.0
assert abs(HM.to_lpm(720.0, "L/h") - 12.0) < 1e-9 and abs(HM.to_lpm(0.72, "m³/h") - 12.0) < 1e-9
assert abs(HM.to_lpm(0.72, "m3/h") - 12.0) < 1e-9 and abs(HM.to_lpm(0.2, "l/s") - 12.0) < 1e-9
assert HM.to_lpm(3.0, "kWh") is None and HM.to_lpm(3.0, None) is None and HM.to_lpm(None, "l/min") is None
assert abs(HM.heat_kw(12.0, 35.0, 30.0) - 12 / 60 * 4.186 * 5) < 1e-9 and HM.heat_kw(None, 35.0, 30.0) is None
assert HM.active({"heat_meter": True, "meter_flow": "a", "meter_outlet": "b", "meter_inlet": "c"})
assert not HM.active({"meter_flow": "a", "meter_outlet": "b", "meter_inlet": "c"})      # the box unticked
assert not HM.active({"heat_meter": True, "meter_flow": "a", "meter_outlet": "b"})     # a required picker empty
print("heat meter units ok")

# ---- the raw-scale offset: HeishaMon's outlet − the meter's, from steady parallel samples while water circulates
mo = HM.MeterOffset()
t = 1_000_000.0
mo.sample(t, 36.0, 35.2, 12.0)                       # the first reading only sets the meter's last value
for k in range(1, HM.MIN_SAMPLES):
    mo.sample(t + 60 * k, 36.0 + 0.01 * (k % 3), 35.2, 12.0)
assert mo.offset is None and len(mo.samples) == HM.MIN_SAMPLES - 1   # not enough yet: HeishaMon's own correction then
mo.sample(t + 60 * HM.MIN_SAMPLES, 36.0, 35.2, 12.0)
assert abs(mo.offset - 0.8) < 0.02, mo.offset
n = len(mo.samples)
mo.sample(t + 60 * HM.MIN_SAMPLES + 10, 40.0, 35.2, 12.0)           # within SAMPLE_S: not taken
mo.sample(t + 60 * (HM.MIN_SAMPLES + 2), 40.0, 35.2, 2.0)           # no circulation: not taken
mo.sample(t + 60 * (HM.MIN_SAMPLES + 3), 40.0, 35.2, 12.0, unsafe=True)   # defrost / unknown: not taken
mo.sample(t + 60 * (HM.MIN_SAMPLES + 4), 40.0, 37.0, 12.0)          # the meter's outlet jumped: a transient
assert len(mo.samples) == n, mo.samples[-3:]
m2 = HM.MeterOffset(); m2.load(mo.to_list())
assert m2.offset == mo.offset                         # stored with the rest
print("raw-scale offset ok")


# ---- the coordinator with a meter: the meter is the truth, writes on HeishaMon's raw scale
async def main():
    meter = {"heat_meter": True, "meter_flow": "sensor.mid_flow", "meter_outlet": "sensor.mid_t_out",
             "meter_inlet": "sensor.mid_t_in"}
    saved = dict(T0.src)
    T0.src.update(meter)
    try:
        hass, c = T0.setup(T0.fc)
        c.entry.options = dict(T0.src)                   # (setup's entry holds the module's dict itself)
    finally:
        T0.src.clear(); T0.src.update(saved)
    st = hass.states
    st.set("sensor.mid_flow", 0.72, {"unit_of_measurement": "m³/h"})    # 12 l/min
    st.set("sensor.mid_t_out", 27.2); st.set("sensor.mid_t_in", 24.6)   # HeishaMon: outlet 28.0, inlet 25.0, flow 14.0
    c.refresh_sources()
    assert c.meter_on and c.sources["meter_flow"] == "sensor.mid_flow"
    assert abs(c.flow_lpm() - 12.0) < 1e-9                              # the meter's flow, converted
    c.live.update_target()
    w = c.live.water_corrected
    assert w["flow"] == 27.2 and w["inlet"] == 24.6 and abs(w["lpm"] - 12.0) < 1e-9 and w["source"] == "heat meter", w
    assert abs(c.live.heat_power - 12 / 60 * 4.186 * 2.6) < 1e-6, c.live.heat_power   # flow × ΔT from the meter
    # until the offset is learned: HeishaMon's own correction (here none); then HeishaMon − the meter
    assert c.water_off() == 0.0
    import time
    t0 = time.time() - 60 * (HM.MIN_SAMPLES + 3)        # the last half hour or so, in parallel
    for k in range(HM.MIN_SAMPLES + 1):
        c.meter_offset.sample(t0 + 60 * k, 28.0, 27.2, 12.0)
    assert abs(c.water_off() - 0.8) < 1e-9
    # every write takes the plan's (true) water up to the raw scale: the water target ...
    step = {"flow": 33.0, "water": 31.0}
    assert abs(WT.as_sent(step, c.water_off())["flow"] - 33.8) < 1e-9
    await c.planner.async_replan()
    s0 = c.planner.plan.steps[0]
    assert s0.get("flow") is None or s0["water_target"] is not None
    # ... the plan's attributes and the heating curve go through the same water_off (sensor.py, heat_curve_live.py)
    assert abs(c.water_off() - 0.8) < 1e-9 and len(c._stored()["meter_offset"]) >= HM.MIN_SAMPLES   # kept, stored
    # the meter's heat power, when set, is its own measurement
    T0.src.update({**meter, "meter_heat": "sensor.mid_kw"})
    try:
        hass2, c2 = T0.setup(T0.fc)
        c2.entry.options = dict(T0.src)
    finally:
        T0.src.clear(); T0.src.update(saved)
    hass2.states.set("sensor.mid_flow", 12.0, {"unit_of_measurement": "l/min"})
    hass2.states.set("sensor.mid_t_out", 27.2); hass2.states.set("sensor.mid_t_in", 24.6)
    hass2.states.set("sensor.mid_kw", 2.05, {"unit_of_measurement": "kW"})
    c2.refresh_sources(); c2.live.update_target()
    assert c2.live.heat_power == 2.05, c2.live.heat_power
    # without the box: HeishaMon's readings, as before
    hass3, c3 = T0.setup(T0.fc)
    c3.live.update_target()
    assert not c3.meter_on and c3.live.water_corrected["flow"] == 28.0 and "source" not in c3.live.water_corrected
    print("coordinator with a heat meter ok")

    # ---- the fit's history: the meter's rows as measured, HeishaMon's corrected before the meter
    c.flow_zero.add_event(0.0, 1.13)                     # a flow-sensor zero of 1 l/min above the healthy 0.13
    rows = [{"ts": 3600.0, "lpm": 15.0, "flow": 30.0, "inlet": 26.0, "flow_min": 29.0, "q": 4.0},          # before the meter
            {"ts": 7200.0, "lpm": 15.0, "flow": 30.0, "inlet": 26.0, "flow_min": 29.0, "q": 4.0,           # with the meter
             "m_lpm": 12.0, "m_flow": 29.2, "m_inlet": 25.4, "m_q": None},
            {"ts": 10800.0, "lpm": 15.0, "flow": 30.0, "inlet": 26.0, "flow_min": 29.0, "q": 4.0,
             "m_lpm": 12.0, "m_flow": 29.2, "m_inlet": 25.4, "m_q": 3.3}]
    n = c.correct_history(rows)
    assert n["meter"] == 2 and n["flow"] == 1, n
    assert rows[0]["lpm"] == 14.0 and abs(rows[0]["q"] - 4.0 * 14 / 15) < 1e-9 and not rows[0].get("meter")   # zero-corrected
    r1, r2 = rows[1], rows[2]
    assert (r1["lpm"], r1["flow"], r1["inlet"]) == (12.0, 29.2, 25.4) and r1["meter"], r1    # the meter's, uncorrected
    assert abs(r1["q"] - HM.heat_kw(12.0, 29.2, 25.4)) < 1e-9 and abs(r1["flow_min"] - 28.2) < 1e-9, r1
    assert r2["q"] == 3.3                                # its own heat
    # the house heat power recorded since flow_corr_since (already from the meter live) keeps its heat
    rows = [{"ts": 7200.0, "lpm": 15.0, "flow": 30.0, "inlet": 26.0, "q": 2.0, "q_house": True,
             "m_lpm": 12.0, "m_flow": 29.2, "m_inlet": 25.4}]
    c.correct_history(rows, house_since=0.0)
    assert rows[0]["q"] == 2.0 and rows[0]["flow"] == 29.2
    # a meter added later (#118): the house heat recorded before it came from HeishaMon's sensors, so the meter's history
    # goes first there, for the hourly fit rows and the 5-minute ones; after it the recorded heat is kept
    assert HM.since(None, c.entry.options, 5000.0) == 5000.0                                  # just added, or not known since when
    assert HM.since([4000.0, HM.sensors(c.entry.options)], c.entry.options, 9000.0) == 4000.0   # the same sensors: kept
    assert HM.since([4000.0, ["sensor.old", "b", "c", None]], c.entry.options, 9000.0) == 9000.0   # another meter
    assert c._stored()["meter_since"][1] == HM.sensors(c.entry.options) and c3._stored()["meter_since"] is None
    c.meter_since, c.flow_corr_since = 10000.0, 0.0
    mk = lambda ts, **k: {"ts": ts, "lpm": 15.0, "flow": 30.0, "inlet": 26.0, "q": 2.0, **k}
    m = dict(m_lpm=12.0, m_flow=29.2, m_inlet=25.4)
    qm = HM.heat_kw(12.0, 29.2, 25.4)
    five = [mk(7200.0, q_house=True, **m), mk(10800.0, q_house=True, **m)]
    c.correct_history(five, house_since=0.0)
    assert abs(five[0]["q"] - qm) < 1e-9 and five[1]["q"] == 2.0, five
    rows = [mk(3600.0), mk(7200.0, **m), mk(10800.0, **m)]
    house = [{"ts": r["ts"], "q": q} for r, q in zip(rows, (2.2, 2.3, 2.9))]
    _used, _ratio, hq = c.local_fit._hourly_heat({}, house, rows, [], None, None)
    assert [round(r["q"], 3) for r in rows] == [2.2, round(qm, 3), 2.9] and set(hq) == {3600.0, 10800.0}, rows
    FIT = importlib.import_module("wpo.models.fit")
    rows = [{"ts": 1.0, "q": 2.0}, {"ts": 2.0, "q": 2.0, "meter": True}]
    FIT.scale_heat(rows, {}, 1.1)                        # HeishaMon's ratio is not for the meter's hours
    assert abs(rows[0]["q"] - 2.2) < 1e-9 and rows[1]["q"] == 2.0
    c.meter_since = None
    # without the box the meter's columns are ignored
    rows = [{"ts": 7200.0, "lpm": 15.0, "flow": 30.0, "inlet": 26.0, "q": 4.0, "m_lpm": 12.0, "m_flow": 29.2, "m_inlet": 25.4}]
    c3.flow_zero.add_event(0.0, 1.13)
    assert c3.correct_history(rows)["meter"] == 0 and rows[0]["lpm"] == 14.0
    # the statistics fetch knows the meter's sources (their rows: m_lpm, m_flow, m_inlet, m_q)
    assert {RC.ROW_KEYS[k] for k in HM.METER_SOURCES} == {"m_lpm", "m_flow", "m_inlet", "m_q"}
    assert set(HM.METER_SOURCES) <= RC.FIT_KEYS and HM.SRC_M_HEAT in RC.POWER_SOURCES
    print("fit history with a heat meter ok")


asyncio.run(main())
print("heat meter ok")
