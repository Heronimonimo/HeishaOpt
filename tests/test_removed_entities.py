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
assert all(key not in {k for _, k in K.REMOVED_ENTITIES} for key in ("plan_heat", "defrost_advice", "control_defrost"))
print("removed entities tests ok")
