"""5-minute model history: time-weighted means, gaps, trimming, round trip."""
import importlib, os, sys, types
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
MH = importlib.import_module("wpo.modelhist")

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
print("ok")
