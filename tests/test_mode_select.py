"""The Mode select (select.py): "on" is offered only for a Steerable Model (ADR-0011: a Supported one runs in shadow mode,
with a repair issue while "on" is chosen); once the Model's support is known the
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
assert co.frequency_report.steering_live()                    # the J monobloc is Steerable (verified limits)

# a Supported Model whose limits are not verified (ADR-0011; none ships today: a stand-in entry): "on" not offered, a
# chosen "on" runs as shadow and a repair issue says why and how to help; leaving mode on clears it
ir = sys.modules["homeassistant.helpers.issue_registry"]
ir.ISSUES.clear(); ir.DELETED.clear()
UM = importlib.import_module("wpo.models.catalogue")
_entry_for = UM.entry_for
UM.entry_for = lambda code, man=None: dict(_entry_for("WDG07LE5"), state="supported") if code == "WDG07LE5" else _entry_for(code, man)
co.local_fit.model_code = "WDG07LE5"
assert co.frequency_report.steering_support()["state"] == "supported"
assert ent.current_option == "shadow" and "on" not in ent.options and ent.extra_state_attributes == {"chosen": "on"}
assert not co.frequency_report.steering_live() and not co.frequency_report.steering_live()
assert [i for _d, i, _k in ir.ISSUES] == [FR.ISSUE], ir.ISSUES                       # raised once
kw = ir.ISSUES[0][2]
assert kw["translation_key"] == FR.ISSUE and kw["translation_placeholders"]["model"] == "WH-WDG07LE5"
assert "not verified" in kw["translation_placeholders"]["reason"]
co.settings["mode"] = "shadow"
assert not co.frequency_report.steering_live() and [i for _d, i in ir.DELETED] == [FR.ISSUE]
co.settings["mode"] = "on"
UM.entry_for = _entry_for

# a Steerable Model not yet tried on a user's own unit (the L Series: user_validated false in the catalogue): mode on
# steers, and a fixable repair issue warns once; leaving mode on clears it, confirming it (repairs.py) stores the Model
# and it is not raised again; a user-validated Model (MDC05J3E5) raises nothing
ir.ISSUES.clear(); ir.DELETED.clear()
co.local_fit.model_code, co.frequency_report._support_cache = "WDG07LE5", None      # the real catalogue entry again
assert co.frequency_report.steering_live() and co.frequency_report.steering_live()
assert [i for _d, i, _k in ir.ISSUES] == [FR.UNTESTED], ir.ISSUES
kw = ir.ISSUES[0][2]
assert kw["is_fixable"] and kw["data"] == {"model": "WDG07LE5"} and kw["translation_placeholders"]["model"] == "WH-WDG07LE5"
assert "first-days" in kw["translation_placeholders"]["first_days"]
co.settings["mode"] = "shadow"
co.frequency_report.steering_live()
assert [i for _d, i in ir.DELETED] == [FR.UNTESTED]
co.settings["mode"] = "on"
co.frequency_report.steering_live()
assert [i for _d, i, _k in ir.ISSUES] == [FR.UNTESTED, FR.UNTESTED]            # on again before confirming: again
saves = []
co._store = types.SimpleNamespace(async_delay_save=lambda fn, d: saves.append(d)); co._stored = lambda: {}
class _Flow:
    def async_show_form(self, step_id, description_placeholders=None, **kw):
        return {"type": "form", "step_id": step_id, "description_placeholders": description_placeholders or {}}
    def async_create_entry(self, data=None, **kw):
        return {"type": "create_entry", "data": data}
_mod("homeassistant.components.repairs", RepairsFlow=_Flow, ConfirmRepairFlow=type("ConfirmRepairFlow", (_Flow,), {}))
RP = importlib.import_module("wpo.repairs")
flow = RP.UntestedModelAck("WDG07LE5")
flow.hass = types.SimpleNamespace(config_entries=types.SimpleNamespace(async_entries=lambda d: [types.SimpleNamespace(runtime_data=co)]))
r = asyncio.run(flow.async_step_init())
assert r["type"] == "form" and r["description_placeholders"]["model"] == "WH-WDG07LE5", r
assert asyncio.run(flow.async_step_confirm({}))["type"] == "create_entry"
assert co.frequency_report.untested_ack == {"WDG07LE5"} and saves
n = len(ir.ISSUES)
co.settings["mode"] = "shadow"; co.frequency_report.steering_live()
co.settings["mode"] = "on"; co.frequency_report.steering_live()
assert len(ir.ISSUES) == n and not co.frequency_report.support_panel()["untested"]          # confirmed: never again
assert isinstance(asyncio.run(RP.async_create_fix_flow(None, FR.UNTESTED, {"model": "X"})), RP.UntestedModelAck)
co.frequency_report.untested_ack = set()
assert co.frequency_report.support_panel()["untested"]                       # the panel asks before it selects on
co.local_fit.model_code = "MDC05J3E5"; ir.ISSUES.clear()
co.frequency_report.steering_live()
assert not [i for _d, i, _k in ir.ISSUES if i == FR.UNTESTED] and not co.frequency_report.support_panel()["untested"]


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
