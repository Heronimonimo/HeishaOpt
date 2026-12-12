"""The local weather history (history/weather_history.py, step 7): Open-Meteo's past days on the first fetch (92) and after a gap,
one day otherwise; past hours added and merged, the future left out, kept 400 days; the coldest temperature; stored."""
import importlib, os, sys, types
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
W = importlib.import_module("wpo.history.weather_history")
OM = importlib.import_module("wpo.plan.open_meteo")

H = 3600
now = 1000 * 86400.0
h = W.WeatherHistory()
assert h.past_days(now) == 92 and h.coldest() is None
fc = [(now - k * H, 3.0 - k * 0.1, 10.0, 0.0, 90.0) for k in range(-24, 92 * 24)]   # 92 days back, a day ahead
assert h.add(fc, now) == 92 * 24 and max(h.rows) == now                              # the future is not history
assert abs(h.coldest() - (3.0 - (92 * 24 - 1) * 0.1)) < 1e-9
assert h.past_days(now + 6 * H) == 1 and h.past_days(now + 40 * H) == 92             # a gap: ask far back again
# merged: a later fetch fills in what was missing, keeps what it lacks
h.add([(now, None, None, None, None), (now - H, 2.0, None, 50.0, None)], now)
assert h.rows[int(now - H)] == [2.0, 10.0, 50.0, 90.0]
# kept 400 days
h.add([(now + 401 * 86400, 5.0, 1.0, 0.0, 80.0)], now + 401 * 86400)
assert min(h.rows) >= now + 401 * 86400 - 400 * 86400
h2 = W.WeatherHistory(); h2.load(h.to_list())
assert h2.rows == h.rows
# the query asks past_days only when wanted; the location rounded
q = OM.query(52.1234, 5.6789, 92)
assert q["past_days"] == 92 and q["latitude"] == 52.1 and "past_days" not in OM.query(52.1, 5.6)
# the fit's weather from the history: temperature / wind at the period's middle, radiation of the hour before its stamp
w = W.WeatherHistory()
w.add([(10 * H, 2.0, 10.0, 0.0, 80.0), (11 * H, 4.0, 20.0, 300.0, 90.0), (12 * H, 6.0, 30.0, 100.0, 70.0)], 12 * H)
rows = [{"ts": 10 * H, "out": 9.0, "wind": 1.0, "irr": 5.0, "rh": 50.0},          # hourly row
        {"ts": 11 * H + 1800, "out": 9.0, "wind": 1.0, "irr": 5.0},                # 5-minute row
        {"ts": 50 * H, "out": 9.0, "wind": 1.0, "irr": 5.0}]                       # not covered: measured kept
assert w.apply(rows[:1], 3600) == 1 and w.apply(rows[1:], 300) == 1
assert rows[0]["out"] == 3.0 and rows[0]["wind"] == 15.0 and rows[0]["irr"] == 300.0 and rows[0]["rh"] == 90.0
assert rows[0]["out_sensor"] == 9.0 and rows[0]["irr_sensor"] == 5.0
assert abs(rows[1]["out"] - (4.0 + 2.0 * 1950 / 3600)) < 1e-9 and rows[1]["irr"] == 100.0
assert rows[2]["out"] == 9.0 and "out_sensor" not in rows[2]
print("weather history tests ok")
