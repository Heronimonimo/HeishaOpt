"""heatpump/model_bytes.py: HeishaMon's model bytes from MQTT while the HeishaMon integration's model sensor says
"Unknown model for HeishaMon" (its own list lacks the bytes; Tweakers 18 Dec 2026, an L All-in-One 9 kW)."""
import importlib
import test_coordinator_smoke  # noqa: F401  stand-in HA, the package as "wpo"
MB = importlib.import_module("wpo.heatpump.model_bytes")
CAT = importlib.import_module("wpo.models.catalogue")

SIG = "E2 D5 0C 29 99 83 92 0D 29 98"          # not in HeishaMon's list; in HeishaOpt's catalogue (WDG09LE5)
UNK = "Unknown model for HeishaMon"

# the bytes are used only while the sensor has no name
assert MB.effective_raw(UNK, SIG) == SIG
assert MB.effective_raw("unknown", SIG) == SIG and MB.effective_raw(None, SIG) == SIG
assert MB.effective_raw("WH-MDC05J3E5 5 1ph HP - J-series", SIG) == "WH-MDC05J3E5 5 1ph HP - J-series"
assert MB.effective_raw(UNK, None) == UNK and MB.effective_raw("unavailable", None) is None
assert MB.effective_raw(UNK, "garbage") == UNK
# and then they identify the Model
assert CAT.identify(MB.effective_raw(UNK, SIG))["code"] == "WDG09LE5"
assert CAT.identify(UNK) is None

# a message: stored once, a change re-resolves the Model, junk ignored
calls = []
m = MB.ModelBytes(None, lambda: calls.append(1))
m.on_message(b"E2 D5 0C 29 99 83 92 0D 29 98")
m.on_message(SIG)
m.on_message("not bytes")
assert m.signature == SIG and calls == [1], (m.signature, calls)

# the topic: from the model sensor's HeishaMon entry (its discovery prefix), with or without the trailing slash
class _Reg:
    def __init__(self, ents): self.ents = ents
    def async_get(self, eid): return self.ents.get(eid)
class _Ent:
    config_entry_id = "hm1"
class _Entry:
    def __init__(self, prefix): self.data = {"discovery_prefix": prefix}
class _CE:
    def __init__(self, prefix): self.e = _Entry(prefix)
    def async_get_entry(self, i): return self.e if i == "hm1" else None
class _Hass:
    def __init__(self, prefix): self.config_entries = _CE(prefix)
import sys, types
er = types.ModuleType("homeassistant.helpers.entity_registry")
er.async_get = lambda hass: _Reg({"sensor.aquarea_heatpump_model": _Ent()})
sys.modules["homeassistant.helpers.entity_registry"] = er
import homeassistant.helpers as _h
_h.entity_registry = er
assert MB.topic_for(_Hass("panasonic_heat_pump/"), "sensor.aquarea_heatpump_model") == "panasonic_heat_pump/main/Heat_Pump_Model"
assert MB.topic_for(_Hass("panasonic_heat_pump"), "sensor.aquarea_heatpump_model") == "panasonic_heat_pump/main/Heat_Pump_Model"
assert MB.topic_for(_Hass("x/"), "sensor.other") is None and MB.topic_for(_Hass("x/"), None) is None
print("model bytes ok")
