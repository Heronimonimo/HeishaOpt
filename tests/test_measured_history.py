"""The measured history (history/measured_history.py): the one correction every path uses (the flow sensor's zero, the water
sensors' offset of each row's own day on outlet, inlet and lowest outlet) on recorder rows, the heat
counters (delivered, removed by cooling, removed by defrost) and the rename of the net heat entity."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T                    # stand-in HA, the package as "wpo"
MH = importlib.import_module("wpo.history.measured_history")
RC = importlib.import_module("wpo.history.recorder")
CO = importlib.import_module("wpo.const")

D = 86400.0
# -------------------------------------------------- 1. the one correction: flow zero + the water offset of each day
fz = MH.FlowZero(); fz.add_event(0.0, 0.13 + 0.5)                 # 0.5 l/min of zero offset from the start
wc = MH.WaterCal(); wc.days = [(0.0, 1.0, 10), (3 * D, 2.0, 10)]  # a change on day 3 (menu): 1.0 K, then 2.0 K
rows = [{"ts": 1 * D + 600, "lpm": 15.0, "q": 3.0, "flow": 33.0, "inlet": 29.0, "flow_min": 32.0},
        {"ts": 4 * D + 600, "lpm": 15.0, "q": 3.0, "flow": 33.0, "inlet": 29.0, "flow_min": 28.0}]
n = MH.correct_history_rows(rows, fz, wc)
assert n == {"flow": 2, "water": 2}, n
assert abs(rows[0]["lpm"] - 14.5) < 1e-9 and abs(rows[0]["q"] - 3.0 * 14.5 / 15) < 1e-9
assert (rows[0]["flow"], rows[0]["inlet"], rows[0]["flow_min"]) == (32.0, 28.0, 31.0)          # day 1: its own 1.0 K
assert (rows[1]["flow"], rows[1]["inlet"], rows[1]["flow_min"]) == (31.0, 27.0, 26.0)          # day 4: 2.0 K
# the same as the two corrections the fits applied before, one after the other
old = [dict(r, flow=33.0, inlet=29.0, flow_min=f, lpm=15.0, q=3.0) for r, f in zip(rows, (32.0, 28.0))]
MH.correct_rows(old, fz); wc.correct_rows(old)
assert old == rows
# water off (setting off / no estimate): only the flow
r2 = [{"ts": D, "lpm": 15.0, "q": 3.0, "flow": 33.0, "inlet": 29.0}]
assert MH.correct_history_rows(r2, fz, None) == {"flow": 1, "water": 0} and r2[0]["flow"] == 33.0
# heat power recorded after the live flow correction keeps its heat
r3 = [{"ts": 2 * D, "lpm": 15.0, "q": 3.0, "q_house": True}]
MH.correct_history_rows(r3, fz, None, house_since=D)
assert r3[0]["q"] == 3.0 and abs(r3[0]["lpm"] - 14.5) < 1e-9

# -------------------------------------------------- 2. recorder 5-minute rows: each row its own day's offset
def row5(ts, flow, inlet, flow_min=None):
    return {"ts": ts, "f": 30.0, "fmin": 29.0, "fmax": 31.0, "q": 3.0, "pel": 0.8, "flow": flow, "inlet": inlet,
            "flow_min": flow_min if flow_min is not None else flow, "lpm": 15.0, "out": 3.0, "dhw": 0.0}
hist = [row5(1 * D + k * 300, 33.0, 29.0) for k in range(3)]
new_rows = [dict(r) for r in hist]; MH.correct_history_rows(new_rows, MH.FlowZero(), wc)
assert [r["flow"] for r in new_rows] == [32.0, 32.0, 32.0]          # day 1 had 1.0 K (its own day's offset)
# a defrost (lowest outlet below the inlet) is still seen after the correction: both move together
dfr = [row5(D, 33.0, 29.0), row5(D + 300, 33.0, 29.0, 28.5)]
MH.correct_history_rows(dfr, MH.FlowZero(), wc)
assert dfr[1]["flow_min"] < dfr[1]["inlet"]                          # outlet and inlet move together

# -------------------------------------------------- 3. the heat counters
hc = MH.HeatCounters()
hc.sample(0, 3.6, True, False); hc.sample(500, 3.6, True, False)       # 1000 s at 3.6 kW: 1.0 kWh delivered
hc.sample(1000, -1.8, True, True)
hc.sample(1200, -3.6, True, False)                                      # 200 s defrost at −1.8: 0.1 kWh
hc.sample(1300, -0.05, False, False)                                    # 100 s cooling at −3.6: 0.1 kWh
hc.sample(1400, 1.8, True, False)                                       # circulation, compressor off: not counted
hc.sample(1400 + 2000, 1.8, True, False)                                # a gap (HA down): not integrated
assert [round(x, 4) for x in hc.to_list()] == [1.0, 0.1, 0.1, 1.0, 0.0], hc.to_list()
hc.sample(3500, None, True, False); hc.sample(3600, 1.0, True, False)   # no reading: nothing carried over it
assert round(hc.delivered, 4) == round(1.0 + 1.8 * 100 / 3600, 4)
assert MH.HeatCounters.from_list(hc.to_list()).to_list() == hc.to_list()
assert MH.HeatCounters.from_list("bad").to_list() == [0.0] * 5
assert MH.HeatCounters.from_list([2.0, 0.1, 0.2]).to_list() == [2.0, 0.1, 0.2, 0.0, 0.0]   # a store from before the split
# delivered = house + hot water: the tank's heat counts to hot water
hs = MH.HeatCounters()
hs.sample(0, 3.6, True, False, False); hs.sample(500, 7.2, True, False, True); hs.sample(1000, 1.0, True, False, False)
assert [round(x, 4) for x in hs.to_list()] == [1.5, 0.0, 0.0, 0.5, 1.0], hs.to_list()
# the House heat power's statistics, completed before they begin by the Heat power's (it meant the house until 0.28)
st = lambda ts, v: {"start": float(ts), "mean": v}
merged = RC.house_heat_stats([st(300, 2.0), st(600, 0.0)], [st(0, 1.0), st(300, 5.0), st(600, 5.0)])
assert [(r["start"], r["mean"]) for r in merged] == [(0.0, 1.0), (300.0, 2.0), (600.0, 0.0)], merged
assert len(RC.house_heat_stats([], [st(0, 1.0)])) == 1                # no house statistics yet: the old ones
print("heat split ok (counters, house statistics)")

# -------------------------------------------------- 4. the rename and the live values
assert ("sensor", "net_heat_power", "house_heat_power") in CO.RENAMED_ENTITIES   # the house's heat keeps its history
assert RC.HEAT_POWER_ENTITY == "sensor.wpo_heat_power" and RC.HOUSE_HEAT_POWER_ENTITY == "sensor.wpo_house_heat_power"
print("measured history ok")
