"""5-minute model history: time-weighted means, gaps, trimming, round trip."""
import importlib, os, sys, types
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
MH = importlib.import_module("wpo.measured_history")

h = MH.ModelHistory()
t = 1_000_000.0
h.sample(t, 4.0, 1.0, False)
h.sample(t + 60, 2.0, 0.5, False)          # 4 kW for 60 s, then 2 kW for 240 s
row = h.close(t + 300, 21.2, 5.0, 14.4, 120.0)
assert row[0] == int(t + 300) and row[1:5] == [21.2, 5.0, 14.4, 120.0], row
assert abs(row[5] - (4 * 60 + 2 * 240) / 300) < 1e-3 and abs(row[6] - (1 * 60 + 0.5 * 240) / 300) < 1e-3 and row[7] == 0.0
# hot water for the whole next slot: heat 0, dhw 1
h.sample(t + 300, 0.0, 1.8, True)
row = h.close(t + 600, 21.1, 5.0, 10.0, 0.0)
assert row[5] == 0.0 and row[7] == 1.0, row
# a gap (HA down) is not integrated: no heat value, but the room is still recorded
h.sample(t + 2000, 3.0, 0.8, False)
row = h.close(t + 2100, 21.0, 4.0, None, None)
assert row[5] is None and row[1] == 21.0, row
# trimming and round trip
old = MH.ModelHistory([[int(t - 200 * 86400), 20, 1, 0, 0, 1, 0.3, 0]] + h.rows)
old.close(t + 2400, 21.0, 4.0, 0.0, 0.0)
assert all(r[0] >= t - MH.KEEP_DAYS * 86400 for r in old.rows)
back = MH.ModelHistory.from_dict(old.to_dict())
assert back.rows == old.rows and len(back.rows) == len(old.rows) > 0
# heat-pump fields (0.25): humidity, Hz mean (0 when off), pipe mean, defrost share and starts
h2 = MH.ModelHistory()
h2.sample(t, 3.0, 0.8, False); h2.sample_hp(t, 30.0, -6.0, False)
h2.sample_hp(t + 120, 40.0, -7.0, True)                 # a defrost starts after 2 min, lasts the rest
row = h2.close(t + 300, 21.0, 2.0, 10.0, 0.0, 91.0)
assert len(row) == len(MH.FIELDS) and row[8] == 91.0, row
assert abs(row[9] - (30 * 120 + 40 * 180) / 300) < 0.1 and abs(row[11] - 0.6) < 0.01 and row[12] == 1, row
row = h2.close(t + 600, 21.0, 2.0, 10.0, 0.0)            # still in defrost: no new start; humidity unknown
assert row[12] == 0 and row[11] == 1.0 and row[8] is None, row
# older 8-field rows are kept and padded
# 0.26: the heat pump's outdoor reading (5-min mean) and the alternative sensor's judged share on
h3 = MH.ModelHistory()
h3.sample(t, 3.0, 0.8, False); h3.sample_hp(t, 30.0, -6.0, False, 4.0, False)
h3.sample_hp(t + 150, 30.0, -6.0, False, -1.0, True)
row = h3.close(t + 300, 21.0, 2.0, 10.0, 0.0)
assert abs(row[13] - 1.5) < 0.01 and abs(row[14] - 0.5) < 0.01, row
# older 8- and 13-field rows are kept and padded
r13 = [int(t), 21, 1, 0, 0, 1, 0.3, 0, 90, 20.0, -5.0, 0.0, 0]
mixed = MH.ModelHistory.from_dict({"rows": [[int(t), 21, 1, 0, 0, 1, 0.3, 0], r13] + h2.rows})
assert len(mixed.rows) == 4 and mixed.rows[0][8:] == [None] * 13 and mixed.rows[1][13:] == [None] * 8
# the corrected water (step 3): outlet, inlet and flow per 5-minute row; 15-field rows (0.26) padded
h4 = MH.ModelHistory()
h4.sample(t, 3.0, 0.8, False); h4.sample_water(t, 30.0, 26.0, 14.0)
h4.sample_water(t + 150, 32.0, 27.0, 16.0)
row = h4.close(t + 300, 21.0, 2.0, 10.0, 0.0)
assert len(row) == 21 and row[18] is None and abs(row[15] - 31.0) < 0.01 and abs(row[16] - 26.5) < 0.01 and abs(row[17] - 15.0) < 0.01, row
r15 = r13 + [1.5, 0.0]
assert MH.ModelHistory.from_dict({"rows": [r15]}).rows[0][15:] == [None] * 6
# the Heat power (all water, the tank included) next to the house's heat (0 while heating the tank)
h5 = MH.ModelHistory()
h5.sample(t, 0.0, 0.8, True, 4.0); h5.sample(t + 150, 0.0, 0.8, True, 5.0)
row = h5.close(t + 300, 21.0, 2.0, 10.0, 0.0)
assert row[5] == 0.0 and abs(row[18] - 4.5) < 0.01 and row[7] == 1.0, row
assert MH.ModelHistory.from_dict({"rows": [row[:18]]}).rows[0][18] is None          # 18-field rows (0.28 dev) padded
# the hybrid's second source: planned heat and Boiler active per row
h6 = MH.ModelHistory()
h6.sample(t, 3.0, 0.8, False, 3.0); h6.sample_boiler(t, 0.0, 0.0); h6.sample_boiler(t + 150, 4.0, 1.0)
row = h6.close(t + 300, 21.0, 2.0, 10.0, 0.0)
assert abs(row[19] - 2.0) < 0.01 and abs(row[20] - 0.5) < 0.01, row
# the Water loop model's rows from the own history: only rows with the corrected water (and, hybrid, the source)
D = 86400
own = [[int(5 * D + k * 300), 21.0, 3.0, 5.0, 0.0, 2.5, 0.7, 0.0, 85.0, 30.0, -2.0, 0.0, 0, 2.0, 0.0, 33.0, 30.0, 15.0, 2.5,
        0.0, 0.0] for k in range(3)]
own[1][11] = 0.5                                                           # a defrost: flow_min below the inlet
own[2][7], own[2][18] = 1.0, 4.0                                           # on the tank: dhw = the tank's heat
old = [[int(4 * D), 21.0, 3.0, 5.0, 0.0, 2.5, 0.7, 0.0]]                   # an old row: no water, not used
rr, days = MH.house_rows_own(old + own, 3, 6 * D, False)
assert len(rr) == 3 and days == {5} and rr[0]["q"] == 2.5 and rr[0]["flow"] == 33.0 and rr[0]["lpm"] == 15.0, rr
assert rr[1]["flow_min"] < rr[1]["inlet"] and rr[0]["flow_min"] == 33.0 and rr[2]["dhw"] == 4.0
assert MH.house_rows_own(own, 3, 6 * D, True)[0] and not MH.house_rows_own([r[:19] for r in own], 3, 6 * D, True)[0]
rec = [{"ts": 4 * D + 600, "q": 1.0}, {"ts": 5 * D + 600, "q": 9.9}]       # the recorder only fills day 4
m = MH.merge_house_rows(rr, days, rec)
assert [r["q"] for r in m] == [1.0, 2.5, 2.5, 2.5], m
print("ok")
