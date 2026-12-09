"""Heat-pump errors (errors.py): TOP44 parsed, a new code shown for 24 h with its meaning per Series (service-manual
table with source), a code present at the first start kept without a banner, the same code after a restart not new,
the repair issue created and deleted, the table complete for every listed code."""
import importlib, os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
E = importlib.import_module("wpo.errors")
H = 3600

assert E.parse("H62") == "H62" and E.parse(" f12 ") == "F12" and E.parse("No error") is None and E.parse("H00") is None
assert E.parse("unknown") is None and E.parse(None) is None
t = E.TABLE
for key, man in t["manuals"].items():                     # every code a manual lists has a meaning and a source
    assert man["source"] and all(c in t["codes"] for c in man["codes"]), key
for sid, key in t["series"].items():
    assert key in t["manuals"], sid
    assert os.path.exists(os.path.join(PKG, "hardware", "series", f"{sid}.yaml")), sid
m = E.meaning("H62", "J")
assert m["meaning"] == "Water flow switch abnormality" and "PAPAMY2003034CE" in m["source"] and m["in_manual"]
assert E.meaning("H21", "L")["in_manual"] and not E.meaning("H21", "J")["in_manual"]
assert "default" in E.meaning("H62", "K")["source"] or "J monobloc" in E.meaning("H62", "K")["source"]
assert E.meaning("H01", "J")["meaning"].startswith("not in")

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

# the coordinator's part: the sensor's state and attributes, the repair issue
import test_coordinator_smoke as T
hass, c = T.setup(T.fc)
hass.states.set("sensor.hp_error", "No error")
c.sources; c._sources["error"] = "sensor.hp_error"
ir = sys.modules["homeassistant.helpers.issue_registry"]
assert not c.error_reading(1000) and c.error_state(1000) == "ok"
hass.states.set("sensor.hp_error", "H62")
assert c.error_reading(2000) and c.error_state(2001) == "H62"
a = c.error_attrs(2001)
assert a["code"] == "H62" and a["meaning"] and a["first_seen"] and a["history"][0]["seen"] == "appeared", a
assert any(i[1] == "heat_pump_error" and i[2]["translation_placeholders"]["code"] == "H62" for i in ir.ISSUES)
c.error_issue(2000 + 25 * H)
assert ("wp_optimizer", "heat_pump_error") in ir.DELETED and c.error_state(2000 + 25 * H) == "ok"
assert c._stored()["errors"]["history"][-1]["code"] == "H62"
print("heat pump error tests ok")
