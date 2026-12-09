"""The local weather history (weather_history.py, step 7): Open-Meteo's past days on the first fetch (92) and after a gap,
one day otherwise; past hours added and merged, the future left out, kept 400 days; the coldest temperature; stored."""
import importlib, os, sys, types
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
W = importlib.import_module("wpo.weather_history")
OM = importlib.import_module("wpo.openmeteo")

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
print("weather history tests ok")
