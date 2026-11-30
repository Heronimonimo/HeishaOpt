"""Open-Meteo parsing: radiation placed mid-hour, current values, empty input."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer"))
import openmeteo

d = {"hourly": {"time": [3600, 7200, 10800], "temperature_2m": [4.1, 4.5, None],
                "wind_speed_10m": [15.8, 13.7, 12.0], "shortwave_radiation": [0.0, 50.0, 100.0]},
     "current": {"temperature_2m": 4.3, "wind_speed_10m": 14.0}}
fc, cur = openmeteo.parse(d)
assert cur == (4.3, 14.0, None), cur
assert fc[0] == (1800.0, None, None, 0.0), fc
assert (3600.0, 4.1, 15.8, None) in fc
assert (5400.0, None, None, 50.0) in fc and (9000.0, None, None, 100.0) in fc
assert [x[0] for x in fc] == sorted(x[0] for x in fc)
assert openmeteo.parse({}) == ([], (None, None, None))
q = openmeteo.query(52.1234, 5.1789)
assert q["latitude"] == 52.1 and q["longitude"] == 5.2
print("ok")
