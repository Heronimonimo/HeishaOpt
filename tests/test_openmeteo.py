"""Open-Meteo parsing: radiation placed mid-hour, humidity at the hour, current values, empty input."""
import importlib, os, sys, types
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")]
sys.modules["wpo"] = pkg
openmeteo = importlib.import_module("wpo.plan.open_meteo")      # a package module (it reads settings.yaml via config)

d = {"hourly": {"time": [3600, 7200, 10800], "temperature_2m": [4.1, 4.5, None],
                "wind_speed_10m": [15.8, 13.7, 12.0], "shortwave_radiation": [0.0, 50.0, 100.0],
                "relative_humidity_2m": [91, 88, None]},
     "current": {"temperature_2m": 4.3, "wind_speed_10m": 14.0, "relative_humidity_2m": 90}}
fc, cur = openmeteo.parse(d)
assert cur == (4.3, 14.0, None, 90), cur
assert fc[0] == (1800.0, None, None, 0.0, None), fc
assert (3600.0, 4.1, 15.8, None, 91) in fc
assert (5400.0, None, None, 50.0, None) in fc and (9000.0, None, None, 100.0, None) in fc
assert [x[0] for x in fc] == sorted(x[0] for x in fc)
assert openmeteo.parse({}) == ([], (None, None, None, None))
assert "relative_humidity_2m" in openmeteo.query(52.1, 5.2)["hourly"]
q = openmeteo.query(52.1234, 5.1789)
assert q["latitude"] == 52.1 and q["longitude"] == 5.2
print("ok")
