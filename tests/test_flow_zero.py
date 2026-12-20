"""The flow sensor's zero tracker (measured_history.FlowZero): zero samples only with the pump and compressor off and
settled; one event per stop; linear interpolation between stops, held after; the corrected flow; stale and alert."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T
HY = importlib.import_module("wpo.history.measured_history")

z = HY.FlowZero()
assert z.offset(0) == 0.0 and z.corrected(0, 17.0) == 17.0 and z.stale(0)
t = 0
for k in range(10):                                   # pump running: no zero samples
    z.sample(t, 17.0, 2000, 30); t += 10
for k in range(20):                                   # pump stop of 200 s: settles after 60 s, then samples 0.85
    z.sample(t, 0.85 if k % 3 else 1.20, 0, 0); t += 10
z.sample(t, 17.5, 2000, 0)                            # pump restarts: the stop closes as one event
assert len(z.events) == 1 and abs(z.events[0][1] - 0.85) < 1e-9, z.events
assert abs(z.offset(t) - 0.72) < 1e-9                 # 0.85 − 0.13
assert abs(z.corrected(t, 17.5) - 16.78) < 1e-9
z.sample(t + 10, 0.9, 0, 30)                          # compressor still running: not a zero sample
assert len(z.events) == 1
z.add_event(t + 30 * 86400, 1.45)                     # a month later the zero crept to 1.45
mid = (z.events[0][0] + z.events[1][0]) / 2                 # halfway between the two stops
assert abs(z.offset(mid) - ((0.85 + 1.45) / 2 - 0.13)) < 1e-6      # interpolated in time
assert abs(z.offset(t + 60 * 86400) - (1.45 - 0.13)) < 1e-9        # held after the last stop
assert z.stale(t + 40 * 86400) and not z.stale(t + 31 * 86400)
assert z.info(mid)["check_sensor"] and not HY.FlowZero().info(0)["check_sensor"]
z2 = HY.FlowZero(); z2.add_event(0, 0.13)
assert z2.offset(100) == 0.0 and z2.corrected(100, 17.0) == 17.0   # a healthy zero: no correction
ev = HY.zeros_from_hours([{"ts": 1, "lpm": 0.85, "rpm_max": 0, "hz_max": 0}, {"ts": 2, "lpm": 0.9, "rpm_max": 1500, "hz_max": 0},
                          {"ts": 3, "lpm": 0.8, "rpm_max": 0, "hz_max": 22}])
assert ev == [(1, 0.85)]
print("flow zero tracker ok")

# before the first known zero: no correction (an offset found now is never carried back into clean history)
z3 = HY.FlowZero(); z3.add_event(1000.0, 0.85)
assert z3.offset(999.0) == 0.0 and abs(z3.offset(1000.0) - 0.72) < 1e-9
# seeding from history rows (pump fully off and compressor off), skipping near-duplicates of live events
rows = [{"ts": 0, "lpm": 0.13, "prpm_max": 0, "fmax": 0}, {"ts": 3600, "lpm": 17.0, "prpm_max": 2000, "fmax": 30},
        {"ts": 7200, "lpm": 0.95, "prpm_max": 0, "fmax": 0}, {"ts": 7300, "lpm": 0.9, "prpm_max": 0, "fmax": 0}]
z4 = HY.FlowZero()
assert HY.seed_from_rows(z4, rows) == 2 and [e[0] for e in z4.events] == [0, 7200]
assert HY.seed_from_rows(z4, rows) == 0                                  # already known
# correcting history rows: flow and heat scale together; the net heat recorded since the live correction stays
hist = [{"ts": 7200, "lpm": 17.0, "q": 3.4}, {"ts": 7200, "lpm": 17.0, "q": 3.4, "q_house": True},
        {"ts": 7200 + 50, "lpm": 17.0, "q": 3.4, "q_house": True}, {"ts": 10, "lpm": 17.0, "q": 3.4}, {"ts": 7200, "lpm": 2.0, "q": 0.4}]
n = HY.correct_rows(hist, z4, skip_house_since=7200 + 50)
off = 0.95 - 0.13
assert n == 4, n                                                         # the ts 10 row: a tiny interpolated offset
assert abs(hist[0]["lpm"] - (17.0 - off)) < 1e-9 and abs(hist[0]["q"] - 3.4 * (17.0 - off) / 17.0) < 1e-9
assert abs(hist[1]["q"] - 3.4 * (17.0 - off) / 17.0) < 1e-9             # net heat from before the live correction
assert hist[2]["q"] == 3.4 and abs(hist[2]["lpm"] - (17.0 - off)) < 1e-9 # net heat recorded corrected already
o3 = (0.95 - 0.13) * 10 / 7200
assert abs(hist[3]["q"] - 3.4 * (17.0 - o3) / 17.0) < 1e-9
assert hist[4]["q"] == 0.4                                                # too little flow to correct
print("flow zero: history seeding and row correction ok")

# a zero not known well: far from any measurement with an offset around it → the heat is not trusted
z5 = HY.FlowZero(); z5.add_event(0, 0.80); z5.add_event(40 * 86400, 1.20)       # Dec 0.80 … Feb 1.20, nothing in between
assert z5.uncertain(20 * 86400) and not z5.uncertain(3 * 86400)
z6 = HY.FlowZero(); z6.add_event(0, 0.13); z6.add_event(40 * 86400, 0.13)       # a healthy winter without pump stops
assert not z6.uncertain(20 * 86400)
rows = [{"ts": 20 * 86400, "lpm": 17.0, "q": 3.4}]; HY.correct_rows(rows, z5)
assert rows[0]["q_ok"] is False
print("flow zero: uncertain periods ok")

# the fit's order (fitting._async_fit): the zero events from every row set first, then the one correction; a zero seen
# only in the 5-minute rows corrects the hourly rows too, and a second stage (flow_zero None) adds only the water part
z7 = HY.FlowZero()
hourly = [{"ts": 3600.0 * k, "lpm": 15.0, "q": 3.0} for k in range(1, 5)]
five = [{"ts": 0.0, "lpm": 1.0, "prpm_max": 0, "fmax": 0}]               # pump and compressor off: a zero of 1 l/min
assert HY.seed_history(z7, hourly, five) == 1 and (off := z7.offset(3600.0)) > 0.5
n = HY.correct_history_rows(hourly, z7, None)
assert n == {"flow": 4, "water": 0} and abs(hourly[0]["lpm"] - (15.0 - off)) < 1e-9, hourly[0]
assert abs(hourly[0]["q"] - 3.0 * (15.0 - off) / 15.0) < 1e-9, hourly[0]
assert HY.correct_history_rows(hourly, None, None) == {"flow": 0, "water": 0} and abs(hourly[0]["lpm"] - (15.0 - off)) < 1e-9
print("flow zero: one seeding before the correction ok")

# #50: the pump speed read 0 while the water still flowed (a zero of 20.77 l/min stored). The flow itself must be near 0:
# while it reads max_lpm or more there are no samples and the settle starts again; such a zero is refused everywhere.
z8 = HY.FlowZero(); z8.add_event(0, 0.85)
t = 1000
for k in range(12):                                   # "0 rpm" for 120 s, the water still at 20.5 l/min
    z8.sample(t, 20.5, 0, 0); t += 10
z8.sample(t, 20.6, 2000, 0)                           # the pump speed back: nothing recorded
assert z8.events == [(0, 0.85)], z8.events
t += 10
z8.sample(t, 20.4, 0, 0); t += 10                     # a real stop: the flow lags the pump speed by ~10 s
stop = t                                              # the settle counts from the first reading below max_lpm
z8.sample(t, 2.99, 0, 0); t += 10
for k in range(10):
    z8.sample(t, 0.86, 0, 0); t += 10
z8.sample(t, 0.86, 0, 0); z8.sample(t + 10, 18.0, 2000, 0)
assert len(z8.events) == 2 and abs(z8.events[1][0] - (stop + HY.SETTLE_S)) < 1e-9 and abs(z8.events[1][1] - 0.86) < 1e-9, z8.events
# the flow rising again during a stop (rpm still 0): the samples so far are dropped
z9 = HY.FlowZero(); t = 0
for f in [0.2] * 8 + [15.0] + [0.2] * 3:
    z9.sample(t, f, 0, 0); t += 10
z9.sample(t, 17.0, 2000, 0)
assert z9.events == [], z9.events                     # 3 samples after the rise, but not settled again: none taken
# a zero of max_lpm or more (live, history or restored): refused, the last accepted one stays, listed for diagnostics
z10 = HY.FlowZero(); z10.add_event(0, 0.85)
assert not z10.add_event(100, 20.77) and z10.events == [(0, 0.85)]
assert abs(z10.offset(200) - 0.72) < 1e-9 and z10.info(200)["rejected_zeros"] == [[100, 20.77]]
assert HY.seed_from_rows(z10, [{"ts": 9000, "lpm": 19.9, "prpm_max": 0, "fmax": 0}]) == 0 and len(z10.events) == 1
assert z10.add_event(9000, 1.56)                      # real drift (the developer's unit, 2024) is still a zero
print("flow zero ok")
