"""Every setting editable from the panel's Settings tab (ha/panel_settings.py): the controls per setting, a setup /
Configure value stored in the entry's options (the reload follows from the update listener), refused values with the
reason, a learned value set at once, the alternative-sensor boost behind its defrost guard, the sources checked by
domain and existence, the lists parsed like the config flow, and the panel's visibility."""
import asyncio
import importlib
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_coordinator_smoke as _T  # noqa: E402,F401  stand-in HA, the package as "wpo"
from parts_stub import flat  # noqa: E402

PS = importlib.import_module("wpo.ha.panel_settings")
K = importlib.import_module("wpo.const")


class Entries:
    def __init__(self):
        self.updates = []

    def async_update_entry(self, entry, options=None):
        entry.options = options
        self.updates.append(options)


class States:
    def __init__(self, ids):
        self.ids = set(ids)

    def get(self, eid):
        return types.SimpleNamespace(state="1") if eid in self.ids else None


class Coord:
    def __init__(self, gate=None):
        flat(self)
        self.learned, self.gate = [], gate

    async def async_set_learned(self, values):
        self.learned.append(values)

    async def async_use_alt_gate(self):
        return self.gate


def fresh(gate=None):
    hass = types.SimpleNamespace(config_entries=Entries(), states=States({"sensor.room2", "schedule.cooking", "switch.heater"}))
    entry = types.SimpleNamespace(options={K.OPT_SETTINGS: {}}, runtime_data=Coord(gate), entry_id="E1")
    return hass, entry


run = asyncio.run

# the controls: every setup, Configure and learned value setting, the panel switch
meta = PS.setting_meta()
for k in (*K.SETUP_KEYS, *K.OPTION_KEYS, *K.LEARNED_KEYS):
    assert k in meta, k
assert meta["markup"]["dom"] == "number" and meta["tariff"]["dom"] == "select" and meta["use_alt"]["dom"] == "switch"
assert meta["tariff_offpeak_start"]["dom"] == "time" and meta["p_heat_loss"]["place"] == "learned"
assert meta[PS.OPT_HIDE_PANEL] == {"dom": "switch", "place": "panel"}
print("meta ok")

# a setup value: stored in the options' settings (the update listener reloads)
hass, entry = fresh()
n = K.NUM_BY_KEY["markup"]
assert run(PS.set_setting(hass, entry, "markup", n.min)) is None
assert entry.options[K.OPT_SETTINGS]["markup"] == n.min and len(hass.config_entries.updates) == 1
# refused: out of range, not a setting, a wrong option; nothing stored
assert "outside" in run(PS.set_setting(hass, entry, "markup", n.max + 1))
assert "not a setting" in run(PS.set_setting(hass, entry, "target_temp", 21))   # an entity: through its service
assert "not a valid value" in run(PS.set_setting(hass, entry, "tariff", "cheap"))
assert run(PS.set_setting(hass, entry, "tariff", "fixed")) is None and entry.options[K.OPT_SETTINGS]["tariff"] == "fixed"
assert run(PS.set_setting(hass, entry, "tariff_offpeak_start", "22:30")) is None
assert len(hass.config_entries.updates) == 3
print("setup and Configure values ok")

# learned: set at once through the coordinator, no options change
assert run(PS.set_setting(hass, entry, "p_heat_loss", 0.2)) is None
assert entry.runtime_data.learned == [{"p_heat_loss": 0.2}] and len(hass.config_entries.updates) == 3
print("learned ok")

# the boost only with the defrost guard
hass, entry = fresh(gate="the defrost guard is missing")
assert run(PS.set_setting(hass, entry, "use_alt", True)) == "the defrost guard is missing"
assert hass.config_entries.updates == []
hass, entry = fresh(gate=None)
assert run(PS.set_setting(hass, entry, "use_alt", True)) is None and entry.options[K.OPT_SETTINGS]["use_alt"] is True
print("alt gate ok")

# sources: a known key, the right domain, an existing entity; empty clears
hass, entry = fresh()
assert PS.set_source(hass, entry, "room", "sensor.room2") is None and entry.options["room"] == "sensor.room2"
assert "not a source" in PS.set_source(hass, entry, "nonsense", "sensor.room2")
assert "takes an entity" in PS.set_source(hass, entry, "room", "switch.heater")
assert "does not exist" in PS.set_source(hass, entry, "room", "sensor.gone")
assert PS.set_source(hass, entry, "room", None) is None and "room" not in entry.options
print("sources ok")

# the lists, parsed like the config flow
from wpo.heatpump.power_limit_schedule import OPT_KEY as SCHED  # noqa: E402
from wpo.models.other_heat import OPT_KEY as HEAT  # noqa: E402
assert PS.set_list(hass, entry, SCHED, [{"entity_id": "schedule.cooking", "kw": 2}, {"entity_id": "switch.x", "kw": 1},
                                         {"entity_id": "schedule.cooking", "kw": 1.5}]) is None
assert entry.options[SCHED] == [{"entity_id": "schedule.cooking", "kw": 1.5}]
assert PS.set_list(hass, entry, HEAT, [{"name": "Stove", "on_entity": "switch.heater", "kind": "odd"}, {"name": "x"}]) is None
assert entry.options[HEAT] == [{"name": "Stove", "on_entity": "switch.heater", "kind": "fuel", "power_entity": None, "threshold": None}]
assert "not a list setting" in PS.set_list(hass, entry, "other", [])
print("lists ok")

# the panel's visibility, and the view the editors start from
assert run(PS.set_setting(hass, entry, PS.OPT_HIDE_PANEL, True)) is None and entry.options[PS.OPT_HIDE_PANEL] is True
v = PS.options_view(entry)
assert v["hide_panel"] is True and v["schedules"] == entry.options[SCHED] and v["schedules_key"] == SCHED
info = {x["key"]: x for x in v["source_info"]}
assert info["room"]["required"] and info["room"]["domains"] == ["sensor"] and "weather" in info["weather"]["domains"]
assert all(x["label"] for x in v["source_info"])
print("panel settings tests ok")
