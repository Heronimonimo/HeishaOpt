"""Removed entities still used by automations or scripts (step 7 settings cleanup): after Home Assistant has started, a
repair issue lists them with their successor (the test mode's entities: the service wp_optimizer.test_run); it is
deleted when none is used. The ids checked: those just removed and the default ids of every removed entity."""
import asyncio, importlib, os, sys, types
sys.path.insert(0, os.path.dirname(__file__))
import ha_stub
ha_stub.install()
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg

hconst = sys.modules["homeassistant.const"]
if not hasattr(hconst, "Platform"):
    hconst.Platform = types.SimpleNamespace(NUMBER="number", SELECT="select", TIME="time", SWITCH="switch",
                                            SENSOR="sensor", BUTTON="button")
started = []
start = types.ModuleType("homeassistant.helpers.start")
start.async_at_started = lambda hass, cb: started.append(cb)
sys.modules["homeassistant.helpers.start"] = start
USES = {"number.wpo_horizon_h": ["automation.winter"], "switch.wpo_test_mode": ["script.identify"],
        "number.wpo_test_target": ["script.identify", "automation.test"], "sensor.wpo_plan_heat": ["automation.x"]}
auto = types.ModuleType("homeassistant.components.automation")
auto.automations_with_entity = lambda hass, eid: [u for u in USES.get(eid, []) if u.startswith("automation.")]
script = types.ModuleType("homeassistant.components.script")
script.scripts_with_entity = lambda hass, eid: [u for u in USES.get(eid, []) if u.startswith("script.")]
sys.modules["homeassistant.components.automation"] = auto
sys.modules["homeassistant.components.script"] = script

for name in ("homeassistant.config_entries",):
    sys.modules.setdefault(name, types.ModuleType(name))
if not hasattr(sys.modules["homeassistant.config_entries"], "ConfigEntry"):
    sys.modules["homeassistant.config_entries"].ConfigEntry = object
I = importlib.import_module("wpo.__init__")
K = importlib.import_module("wpo.const")
ir = sys.modules["homeassistant.helpers.issue_registry"]

ids = I.removed_ids(["number.my_horizon"])
assert "number.my_horizon" in ids and "number.wpo_horizon_h" in ids and "switch.wpo_test_mode" in ids
assert "select.wpo_forecast_source" in ids and "number.wpo_p_cop_k" in ids and "sensor.wpo_plan_heat" not in ids
assert all(f"{p}.wpo_{k}" in ids for p, k in K.STEP7_SETTINGS)

I._removed_in_use_issue(None, [])
assert len(started) == 1                                   # waits for Home Assistant to have started
asyncio.run(started[0](None))
dom, iid, kw = ir.ISSUES[-1]
lines = kw["translation_placeholders"]["used"].split("\n")
print("\n".join(lines))
assert iid == "removed_entities_in_use" and len(lines) == 3, lines            # not the entity that still exists
assert "number.wpo_horizon_h (removed): used by automation.winter" in lines
assert any(x.startswith("number.wpo_test_target (→ the service wp_optimizer.test_run") and
           x.endswith("used by automation.test, script.identify") for x in lines), lines
# none used any more: the issue is deleted
USES.clear()
asyncio.run(started[0](None))
assert ir.DELETED[-1] == ("wp_optimizer", "removed_entities_in_use")
print("removed entities in use ok")

# the config entry v1 → v2 (2026.12): the weather sources dropped, quietly (no repair issue), version bumped


class Entry:
    def __init__(self, version, options):
        self.version, self.options = version, options


class Hass:
    def __init__(self):
        self.config_entries = types.SimpleNamespace(async_update_entry=self.update)

    def update(self, entry, options=None, version=None):
        entry.options, entry.version = options, version


n_issues = len(ir.ISSUES)
e = Entry(1, {"room": "sensor.r", "weather": "weather.knmi", "outdoor": "sensor.knmi_t", "wind": "sensor.w",
              "humidity": "sensor.h", "elec_power": "sensor.s0"})
assert asyncio.run(I.async_migrate_entry(Hass(), e)) is True
assert e.version == 2 and e.options == {"room": "sensor.r", "elec_power": "sensor.s0"}, e.options
assert asyncio.run(I.async_migrate_entry(Hass(), e)) is True and e.version == 2        # already current: unchanged
assert asyncio.run(I.async_migrate_entry(Hass(), Entry(3, {}))) is False               # a newer entry: not downgraded
assert len(ir.ISSUES) == n_issues, "the migration raises no repair issue"
print("entry migration ok")
