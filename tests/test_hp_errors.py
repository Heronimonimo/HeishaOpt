"""Heat-pump errors (heatpump/errors.py): TOP44 parsed, a new code shown for 24 h with its meaning per Series (service-manual
table with source), a code present at the first start kept without a banner, the same code after a restart not new,
the repair issue created and deleted, the table complete for every listed code."""
import importlib, os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
E = importlib.import_module("wpo.heatpump.errors")
H = 3600

assert E.parse("H62") == "H62" and E.parse(" f12 ") == "F12" and E.parse("No error") is None and E.parse("H00") is None
assert E.parse("unknown") is None and E.parse(None) is None
t = E.TABLE
assert "PAPAMY2003034CE" in t["source"] and "PAPAMY2307068CE" in t["source"] and "manuals" not in t and "series" not in t
assert all(c[0] in "HF" and len(c) == 3 and txt for c, txt in t["codes"].items()), "one list: code -> meaning"
m = E.meaning("H62")
assert m["meaning"] == "Water flow switch abnormality" and "PAPAMY2003034CE" in m["source"], m
assert E.meaning("H21")["meaning"] == "Abnormal water pressure"          # an L-only code, in the one list
assert E.meaning("H01")["meaning"].startswith("not in")

# fresh install with an old code: kept, no banner
w = E.ErrorWatch()
assert not w.update("H75", 0) and w.showing(10) is None and w.history[0]["new"] is False
assert not w.update("H75", 100)                           # unchanged
assert not w.update("No error", 200) and w.reading is None
assert w.update("H62", 300) and w.showing(400)["code"] == "H62"
assert not w.update("H62", 500) and w.history[-1]["last_seen"] == 500
assert w.showing(300 + 23 * H)["code"] == "H62" and w.showing(300 + 25 * H) is None
assert not w.update("unavailable", 600) and w.reading == "H62"
# a restart: the same code is not new; a different one is
w2 = E.ErrorWatch(); w2.load(w.to_dict())
assert not w2.update("H62", 1000) and len(w2.history) == len(w.history)
w3 = E.ErrorWatch(); w3.load(w.to_dict())
assert w3.update("F12", 1000) and w3.showing(1001)["code"] == "F12"
# the same code coming back after "No error" is new again
assert not w3.update("No error", 2000) and w3.update("F12", 3000) and len([h for h in w3.history if h["code"] == "F12"]) == 2
assert len(E.ErrorWatch().to_dict()["history"]) == 0
# #45: the banner goes as soon as HeishaMon reports "No error" again, within the 24 h; the history keeps it as cleared
w4 = E.ErrorWatch(); w4.update("No error", 0)
assert w4.update("H67", 100) and w4.showing(200)["code"] == "H67"
assert not w4.update("No error", 300) and w4.showing(301) is None and w4.history[-1]["cleared"] == 300
w5 = E.ErrorWatch(); w5.load(w4.to_dict())
assert w5.update("H67", 400) and w5.showing(401)["code"] == "H67"      # after a clear the same code is new again, also after a restart

# the coordinator's part: the sensor's state and attributes, the repair issue
import test_coordinator_smoke as T
hass, c = T.setup(T.fc)
hass.states.set("sensor.hp_error", "No error")
c.sources; c._sources["error"] = "sensor.hp_error"
ir = sys.modules["homeassistant.helpers.issue_registry"]
assert not c.errors.read(1000) and c.errors.state(1000) == "ok"
hass.states.set("sensor.hp_error", "H62")
assert c.errors.read(2000) and c.errors.state(2001) == "H62"
a = c.errors.attrs(2001)
assert a["code"] == "H62" and a["meaning"] and a["first_seen"] and a["history"][0]["seen"] == "appeared", a
assert any(i[1] == "heat_pump_error" and i[2]["translation_placeholders"]["code"] == "H62" for i in ir.ISSUES)
c.errors.issue(2000 + 25 * H)
assert ("wp_optimizer", "heat_pump_error") in ir.DELETED and c.errors.state(2000 + 25 * H) == "ok"
assert c._stored()["errors"]["history"][-1]["code"] == "H62"
hass.states.set("sensor.hp_error", "H67")
assert c.errors.read(3000) and c.errors.state(3001) == "H67"
hass.states.set("sensor.hp_error", "No error")
assert not c.errors.read(3100) and c.errors.state(3101) == "ok" and c.errors.attrs(3101)["history"][0]["cleared"]
print("heat pump error tests ok")
