"""The air at the outdoor unit (live.LiveControl.outdoor_air_now, sensor *Outdoor air at the unit*, the panel's outdoor
temperature): Open-Meteo's temperature now + the learned local shift (model.local_air); never the heat pump's own
outdoor reading (about 5 K low with the alternative sensor on). Open-Meteo is the only weather source since 2026.12."""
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


# Open-Meteo now: the base (the shift is fitted on it), with its wind and radiation (sun 0 W/m², wind 15 km/h)
c = flat(C({"outdoor": "sensor.hp_outside_temp", "outdoor_hp": "sensor.hp_outside_temp"}))
r = c.live.outdoor_air_now((4.5, 15.0, 0.0))
assert r["base"] == "Open-Meteo" and r["base_c"] == 4.5 and abs(r["value"] - (4.5 + shift(0.0, 15.0))) < 0.01, r
assert abs(r["offset_k"] - shift(0.0, 15.0)) < 0.01, r
# without Open-Meteo (or its temperature): None, never the heat pump's own reading; no station or weather entity
for om in (None, (None, 10.0, 0.0)):
    r = c.live.outdoor_air_now(om)
    assert r["value"] is None and r["base"] is None, r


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
assert f.om_now(1e6) is None                         # beyond the (stored) forecast
assert f.om_now(1800.0)[0] == t                      # an old forecast still holds its hours (kept while Open-Meteo is down)
print("outdoor air ok")
