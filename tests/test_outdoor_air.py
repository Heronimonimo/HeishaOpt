"""The air at the outdoor unit (live.LiveMixin.outdoor_air_now, sensor *Outdoor air at the unit*, the panel's outdoor
temperature): the station + the learned local shift (model.local_air); never the heat pump's own outdoor reading
(about 5 K low with the alternative sensor on): with that as the outdoor source, the weather entity's temperature."""
import importlib
import os
import sys
import types

sys.path.insert(0, os.path.dirname(__file__))
import ha_stub  # noqa: E402

ha_stub.install()
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo")
pkg.__path__ = [PKG]
sys.modules["wpo"] = pkg
L = importlib.import_module("wpo.live")
M = importlib.import_module("wpo.model")


class Params:
    air_offset, air_sun, air_wind = 0.4, 0.3, -0.6


class C:
    def __init__(self, sources):
        self.sources = sources

    def params(self):
        return Params()

    outdoor_air_now = L.LiveMixin.outdoor_air_now


def shift(irr, wind):
    return M.local_air(Params(), irr, wind)


# a station: station + shift (sun 200 W/m², wind 25 km/h)
c = C({"outdoor": "sensor.knmi_temperature", "outdoor_hp": "sensor.hp_outside_temp"})
r = c.outdoor_air_now(3.0, 2.0, 200.0, 25.0)
assert r["base"] == "station" and r["base_c"] == 3.0, r
assert abs(r["value"] - (3.0 + shift(200.0, 25.0))) < 0.01 and abs(r["offset_k"] - shift(200.0, 25.0)) < 0.01, r
# no station reading: the weather entity's temperature
r = c.outdoor_air_now(None, 2.0, None, None)
assert r["base"] == "weather entity" and abs(r["value"] - (2.0 + shift(None, None))) < 0.01, r
# the outdoor source is the heat pump's own reading: never used, the weather entity instead
own = C({"outdoor": "sensor.hp_outside_temp", "outdoor_hp": "sensor.hp_outside_temp"})
r = own.outdoor_air_now(-5.5, 0.5, 0.0, 15.0)
assert r["base"] == "weather entity" and r["base_c"] == 0.5, r
# nothing: None, not the heat pump's reading
r = own.outdoor_air_now(-5.5, None, 0.0, 15.0)
assert r["value"] is None and r["base"] is None, r
print("outdoor air ok")
