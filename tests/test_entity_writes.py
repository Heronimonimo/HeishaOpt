"""Entity writes: a changed state at once, attribute-only changes at most every ATTR_WRITE_S; the fast
diagnostics stay out of the recorder; the small frequency sensors exist."""
import os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T
import importlib, types
# the stand-in HA has no entity platform modules: minimal ones for the base classes
def _mod(name, **kw):
    m = types.ModuleType(name); m.__dict__.update(kw); sys.modules[name] = m; return m
class _Entity:
    _unrecorded_attributes = frozenset()
    @property
    def state(self):
        return getattr(self, "native_value", None)
class _SensorEntity(_Entity):
    pass
_mod("homeassistant.helpers.device_registry", DeviceInfo=dict)
_mod("homeassistant.helpers.entity", Entity=_Entity)
_mod("homeassistant.components.sensor", SensorEntity=_SensorEntity,
     SensorStateClass=types.SimpleNamespace(MEASUREMENT="measurement"))
_mod("homeassistant.const", EntityCategory=types.SimpleNamespace(DIAGNOSTIC="diagnostic"))
E = importlib.import_module("wpo.ha.entity")
SN = importlib.import_module("wpo.sensor")

hass, c = T.setup(T.fc)
val = {"v": 1, "a": 0}
s = SN.WpoLiveSensor(c, "t_sensor", "T", lambda c: val["v"], attrs=lambda c: {"freq_estimate": val["a"]})
writes = []
s.async_write_ha_state = lambda: writes.append((s.state, val["a"]))
clock = [1000.0]
E._time.monotonic = lambda: clock[0]
s._refresh(); assert len(writes) == 1                       # first: written
for k in range(10):                                         # attributes change every 5 s: not written ...
    clock[0] += 5; val["a"] += 1; s._refresh()
assert len(writes) == 2, writes                             # ... except once after ATTR_WRITE_S (30 s)
val["v"] = 2; clock[0] += 1; s._refresh()
assert len(writes) == 3 and writes[-1][0] == 2               # a new state: at once
assert {"freq_estimate", "check_clock", "rule", "plan_age_min"} <= SN.WpoLiveSensor._unrecorded_attributes
assert SN._half(20.26) == 20.5 and SN._half(None) is None
# heat into the house: the radiator law on the live water node
M = importlib.import_module("wpo.models.house_model")
c.live.water_x = None
assert SN._radiator_heat(c) is None
c.live.water_x = 10.0
_p = c.local_fit.params()
assert SN._radiator_heat(c) == (round(M.emit(_p, 10.0), 3) if _p.water_mass > 0 else None), (SN._radiator_heat(c), _p.water_mass)
# the Reference table tells the panel how the alternative sensor shifts the reading the frequency steps go by
ar = SN._alt_reading_attrs(c)
assert set(ar) == {"available", "in_use", "offset_k", "slope", "offset_from", "reading_offset_off", "state"}, ar
assert ar["offset_k"] == float(c.settings.get("alt_offset_k", -6.0)) and ar["slope"] == float(c.settings.get("alt_slope", -0.16)), ar
# ... and the Frequency limits of the Model, each value with where it came from
c.local_fit.model_code = "MDC05J3E5"
tab = SN._table_attrs(c)
assert tab["frequency_steps"][-1] == {"reading_up_to": None, "max_hz": 33.5} and len(tab["frequency_limits"]) == 10, tab
assert tab["frequency_limits"][0] == {"outdoor_c": -20, "min_hz": 19.5, "max_hz": 68.5, "min_stable_hz": None,
                                      "origin": {"min_hz": "model file", "max_hz": "model file"}}, tab
# the device page shows the version (Dylantje2 asked, Tweakers 18 Dec 2026)
import json as _json, os as _os
_man = _json.load(open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer", "manifest.json"), encoding="utf-8"))
di = s._attr_device_info
assert di["sw_version"] == _man["version"] and di["manufacturer"] == "HeishaOpt", di
print("entity write tests ok")
