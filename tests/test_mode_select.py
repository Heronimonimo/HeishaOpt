"""The Mode select (select.py): "on" is offered only for a supported Model; once the Model's support is known the
select is redrawn (11 Dec: it kept showing off/shadow, "on" not selectable); after a restart the chosen mode comes
back, not the shown one (a chosen "on" shown as "shadow" before the Model was known became shadow)."""
import asyncio, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # noqa: F401  stand-in HA, the package as "wpo"
from parts_stub import flat  # noqa: E402
import importlib
def _mod(name, **kw):
    m = types.ModuleType(name); m.__dict__.update(kw); sys.modules[name] = m; return m
class _Entity:
    _unrecorded_attributes = frozenset()
_mod("homeassistant.helpers.device_registry", DeviceInfo=dict)
_mod("homeassistant.helpers.entity", Entity=_Entity)
_mod("homeassistant.helpers.restore_state", RestoreEntity=type("RestoreEntity", (), {}))
_mod("homeassistant.components.select", SelectEntity=type("SelectEntity", (_Entity,), {}))
_mod("homeassistant.const", EntityCategory=types.SimpleNamespace(DIAGNOSTIC="diagnostic", CONFIG="config"))
S = importlib.import_module("wpo.select"); FR = importlib.import_module("wpo.heatpump.frequency_report")


class Coord(FR.FrequencyReport):
    def __init__(self):
        flat(self)
        self.settings, self._entities, self.model_code = {"mode": "on"}, {}, None
        self.hass = types.SimpleNamespace(loop=types.SimpleNamespace(call_soon_threadsafe=lambda f: f()))
    def set_setting(self, k, v, replan=True): self.settings[k] = v
    def register_entity(self, k, e): self._entities[k] = e


co = Coord()
assert hasattr(co.frequency_report, "steering_support"), "the frequency_report part has steering_support"
ent = object.__new__(S.WpoSelect)
ent.coordinator, ent.key, ent._attr_options, ent._default = co, "mode", ["off", "shadow", "on"], "shadow"
writes = []
ent.hass = object(); ent.async_write_ha_state = lambda: writes.append((ent.current_option, list(ent.options)))
co._entities["mode"] = ent
# before the Model is known: shown as shadow, "on" not offered, the choice kept in the attribute
assert ent.current_option == "shadow" and "on" not in ent.options and ent.extra_state_attributes == {"chosen": "on"}
# the Model becomes known (supported): the select is redrawn with "on"
co.local_fit.model_code = "MDC05J3E5"
co.frequency_report.steering_support()
assert writes and writes[-1] == ("on", ["off", "shadow", "on"]), writes


# after a restart: the chosen "on" comes back even though "shadow" was shown
class Last:
    state, attributes = "shadow", {"chosen": "on"}


co2 = Coord(); co2.settings["mode"] = None
e2 = object.__new__(S.WpoSelect)
e2.coordinator, e2.key, e2._attr_options, e2._default = co2, "mode", ["off", "shadow", "on"], "shadow"


async def _last(): return Last()


async def _super(): return None
e2.async_get_last_state = _last
orig = S.WpoEntity.async_added_to_hass if hasattr(S.WpoEntity, "async_added_to_hass") else None
S.WpoEntity.async_added_to_hass = lambda self: _super()
asyncio.run(e2.async_added_to_hass())
assert co2.settings["mode"] == "on", co2.settings
print("mode select ok")
