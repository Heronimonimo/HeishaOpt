"""Entities a later version no longer provides are removed from the entity registry at start-up."""
import importlib, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ha_stub; ha_stub.install()
for name in ("homeassistant.config_entries", "homeassistant.const"):
    m = sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["homeassistant.config_entries"].ConfigEntry = object
if not hasattr(sys.modules["homeassistant.const"], "Platform"):
    sys.modules["homeassistant.const"].Platform = types.SimpleNamespace(NUMBER="number", SELECT="select", TIME="time",
                                                                         SWITCH="switch", SENSOR="sensor", BUTTON="button")
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
init = importlib.import_module("wpo.__init__")
K = importlib.import_module("wpo.const")


class Reg:
    def __init__(self, ids):
        self.ids = dict(ids)
        self.removed = []

    def async_get_entity_id(self, platform, domain, unique_id):
        return self.ids.get((platform, domain, unique_id))

    def async_remove(self, eid):
        self.removed.append(eid)


reg = Reg({("sensor", K.DOMAIN, "E1_next_defrost"): "sensor.wpo_next_defrost",
           ("number", K.DOMAIN, "E1_frost_cop_loss"): "number.wpo_frost_cop_loss",
           ("sensor", K.DOMAIN, "E1_plan_heat"): "sensor.wpo_plan_heat",
           ("sensor", K.DOMAIN, "E2_defrost_model"): "sensor.other_entry"})
sys.modules["homeassistant.helpers.entity_registry"].async_get = lambda hass: reg
gone = init._remove_old_entities(None, types.SimpleNamespace(entry_id="E1"))
assert sorted(gone) == ["number.wpo_frost_cop_loss", "sensor.wpo_next_defrost"] and reg.removed == gone, gone
assert "plan_heat" not in {k for _, k in K.REMOVED_ENTITIES}
# 0.29: the defrost advice sensor and the Steer defrosts switch are gone
assert {("sensor", "defrost_advice"), ("switch", "control_defrost")} <= set(K.REMOVED_ENTITIES)
# the unit level factors are gone (ADR-0009: no unit level factor on the map)
assert {("sensor", "unit_heat_factor"), ("sensor", "unit_defrost_factor")} <= set(K.REMOVED_ENTITIES)
print("removed entities tests ok")


# entities renamed to the glossary's terms: unique id and (default) entity id move; a taken new id is skipped
class Reg2(Reg):
    def __init__(self, ids):
        super().__init__(ids)
        self.updated = []

    def async_get(self, eid):
        return eid if eid in self.ids.values() else None

    def async_update_entity(self, eid, new_unique_id=None, new_entity_id=None):
        key = next(k for k, v in self.ids.items() if v == eid)
        del self.ids[key]
        self.ids[(key[0], key[1], new_unique_id)] = new_entity_id
        self.updated.append((eid, new_unique_id, new_entity_id))


reg2 = Reg2({("sensor", K.DOMAIN, "E1_series_model"): "sensor.wpo_series_model",
             ("sensor", K.DOMAIN, "E1_capacity_table"): "sensor.my_table"})
sys.modules["homeassistant.helpers.entity_registry"].async_get = lambda hass: reg2
moved, skipped = init._rename_entities(None, types.SimpleNamespace(entry_id="E1"))
assert moved == [("sensor.wpo_series_model", "sensor.wpo_fitted_model"), ("sensor.my_table", "sensor.my_table")], moved
assert skipped == [] and reg2.ids[("sensor", K.DOMAIN, "E1_fitted_model")] == "sensor.wpo_fitted_model"
assert reg2.ids[("sensor", K.DOMAIN, "E1_reference_table")] == "sensor.my_table"     # a user's own id is kept
reg3 = Reg2({("sensor", K.DOMAIN, "E1_series_model"): "sensor.wpo_series_model",
             ("sensor", K.DOMAIN, "E1_fitted_model"): "sensor.wpo_fitted_model"})
sys.modules["homeassistant.helpers.entity_registry"].async_get = lambda hass: reg3
moved, skipped = init._rename_entities(None, types.SimpleNamespace(entry_id="E1"))
assert moved == [] and skipped == ["sensor.wpo_series_model"] and reg3.updated == []
ir = importlib.import_module("homeassistant.helpers.issue_registry")
ir.ISSUES = []
init._renamed_issue(None, [("sensor.wpo_series_model", "sensor.wpo_fitted_model")], [])
assert ir.ISSUES and ir.ISSUES[0][1] == "entities_renamed" and "sensor.wpo_fitted_model" in ir.ISSUES[0][2]["translation_placeholders"]["renamed"]
print("renamed entities tests ok")
