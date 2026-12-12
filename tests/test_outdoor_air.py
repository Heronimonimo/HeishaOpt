"""The air at the outdoor unit (live.LiveControl.outdoor_air_now, sensor *Outdoor air at the unit*, the panel's outdoor
temperature): the station + the learned local shift (model.local_air); never the heat pump's own outdoor reading
(about 5 K low with the alternative sensor on): with that as the outdoor source, the weather entity's temperature."""
import importlib
import os
import sys
import types

sys.path.insert(0, os.path.dirname(__file__))
from parts_stub import flat  # noqa: E402
import ha_stub  # noqa: E402

ha_stub.install()
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo")
pkg.__path__ = [PKG]
sys.modules["wpo"] = pkg
L = importlib.import_module("wpo.heatpump.live")
M = importlib.import_module("wpo.models.house_model")


class Params:
    air_offset, air_sun, air_wind = 0.4, 0.3, -0.6


class C:
    def __init__(self, sources):
        self.sources = sources

    def params(self):
        return Params()

    outdoor_air_now = L.LiveControl.outdoor_air_now


def shift(irr, wind):
    return M.local_air(Params(), irr, wind)


# a station: station + shift (sun 200 W/m², wind 25 km/h)
c = flat(C({"outdoor": "sensor.knmi_temperature", "outdoor_hp": "sensor.hp_outside_temp"}))
r = c.live.outdoor_air_now(3.0, 2.0, 200.0, 25.0)
assert r["base"] == "station" and r["base_c"] == 3.0, r
assert abs(r["value"] - (3.0 + shift(200.0, 25.0))) < 0.01 and abs(r["offset_k"] - shift(200.0, 25.0)) < 0.01, r
# no station reading: the weather entity's temperature
r = c.live.outdoor_air_now(None, 2.0, None, None)
assert r["base"] == "weather entity" and abs(r["value"] - (2.0 + shift(None, None))) < 0.01, r
# the outdoor source is the heat pump's own reading: never used, the weather entity instead
own = flat(C({"outdoor": "sensor.hp_outside_temp", "outdoor_hp": "sensor.hp_outside_temp"}))
r = own.outdoor_air_now(-5.5, 0.5, 0.0, 15.0)
assert r["base"] == "weather entity" and r["base_c"] == 0.5, r
# nothing: None, not the heat pump's reading
r = own.outdoor_air_now(-5.5, None, 0.0, 15.0)
assert r["value"] is None and r["base"] is None, r
# Open-Meteo now: the base (the shift is fitted on it), with its wind and radiation; the station is not used
r = c.live.outdoor_air_now(3.0, 2.0, 200.0, 25.0, (4.5, 15.0, 0.0))
assert r["base"] == "Open-Meteo" and r["base_c"] == 4.5 and abs(r["value"] - (4.5 + shift(0.0, 15.0))) < 0.01, r
# also with the heat pump's reading as outdoor source; a missing Open-Meteo temperature falls back to the station
assert own.outdoor_air_now(-5.5, None, 0.0, 15.0, (1.0, None, None))["base"] == "Open-Meteo"
assert c.live.outdoor_air_now(3.0, 2.0, 200.0, 25.0, (None, 10.0, 0.0))["base"] == "station"


# Forecast.om_now: linear between the hours for temperature and wind, radiation of the hour holding t
F = importlib.import_module("wpo.plan.forecast").Forecast


class FC:
    om_now = F.om_now
f = flat(FC())
f._om = (7200.0, [(0.0, 2.0, 10.0, 0.0, 90), (3600.0, 4.0, 20.0, 100.0, 80), (7200.0, None, None, None, None)], None)
t, w, i = f.om_now(1800.0)
assert abs(t - 3.0) < 1e-9 and abs(w - 15.0) < 1e-9 and i == 100.0, (t, w, i)
assert f.om_now(9000.0) is None                      # beyond the forecast's temperatures
f._om = (0.0, f._om[1], None)
assert f.om_now(1e6) is None                         # too old
print("outdoor air ok")
