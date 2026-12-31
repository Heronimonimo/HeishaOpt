"""The panel's Settings tab (ha/panel_settings.py, the websocket commands in ha/panel.py): the controls per setting, an
advanced value stored in the entry's options (the reload follows from the update listener), setup values refused
(Reconfigure), refused values with the reason, a learned value set at once, the alternative-sensor boost behind its
defrost guard, the schedules parsed like the options flow did, the panel's visibility, the HeishaMon actions, and the
websocket commands: admin only, validated, an error with the reason."""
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
print("meta ok")

# an advanced value: stored in the options' settings (the update listener reloads, as the options flow did)
hass, entry = fresh()
n = K.NUM_BY_KEY["flow_max"]
assert run(PS.set_setting(hass, entry, "flow_max", n.min)) is None
assert entry.options[K.OPT_SETTINGS]["flow_max"] == n.min and len(hass.config_entries.updates) == 1
assert run(PS.set_setting(hass, entry, "flow_max", n.min)) is None and len(hass.config_entries.updates) == 1   # unchanged
# refused: out of range, not a setting, a wrong value; nothing stored
assert "outside" in run(PS.set_setting(hass, entry, "flow_max", n.max + 1))
assert "takes a number" in run(PS.set_setting(hass, entry, "flow_max", "warm"))
assert "not a setting" in run(PS.set_setting(hass, entry, "target_temp", 21))   # an entity: through its service
assert "not a valid value" in run(PS.set_setting(hass, entry, "fit_auto_apply", "maybe"))
assert run(PS.set_setting(hass, entry, "fit_auto_apply", False)) is None and entry.options[K.OPT_SETTINGS]["fit_auto_apply"] is False
assert len(hass.config_entries.updates) == 2
# every advanced value can be written (with its default)
for k in K.OPTION_KEYS:
    if k == "use_alt":
        continue
    v = K.NUM_BY_KEY[k].default if k in K.NUM_BY_KEY else K.SWITCHES[k][1] if k in K.SWITCHES \
        else K.TIMES[k][1] if k in K.TIMES else K.SELECTS[k][2]
    assert run(PS.set_setting(hass, entry, k, v)) is None, k
# hot-water hours no quarter hour fits in are refused, the stored ones stay
for k, v, ok in (("dhw_until", "16:00", True), ("dhw_from", "15:50", False), ("dhw_from", "12:00", True), ("dhw_until", "12:10", False),
                 ("dhw_until", "00:00", True), ("dhw_from", "00:00", True)):
    r = run(PS.set_setting(hass, entry, k, v))
    assert (r is None) == ok and (ok or "too short" in r) and (entry.options[K.OPT_SETTINGS][k] == v) == ok, (k, v, r)
# the comfort hours likewise: hours no quarter hour fits in would leave the plan without a target
for k, v, ok in (("comfort_until", "23:00", True), ("comfort_from", "22:50", False), ("comfort_from", "17:00", True), ("comfort_until", "17:10", False),
                 ("comfort_until", "00:00", True), ("comfort_from", "00:00", True)):
    r = run(PS.set_setting(hass, entry, k, v))
    assert (r is None) == ok and (ok or "comfort hours are too short" in r) and (entry.options[K.OPT_SETTINGS][k] == v) == ok, (k, v, r)
# the Tank floor: not below where the heat pump starts by itself, 40 °C less its reheat delta (#146)
for delta, low in ((-8.0, 32), (8.0, 32), (None, 32), (-12.0, 30), (-2.0, 38)):
    h2, e2 = fresh()
    e2.runtime_data.hot_water.delta = delta
    assert PS.setting_meta(e2.runtime_data)["tank_floor"]["min"] == low, (delta, low)
    assert run(PS.set_setting(h2, e2, "tank_floor", low)) is None and e2.options[K.OPT_SETTINGS]["tank_floor"] == low
    r = run(PS.set_setting(h2, e2, "tank_floor", low - 1))
    assert r and (f"lower than {low} °C" in r or low == 30) and e2.options[K.OPT_SETTINGS]["tank_floor"] == low, (delta, r)
# the tank targets: not above what the heat pump heats the tank to by itself (the catalogue's tank_max_c), and not above 60 °C
for own, high in ((51, 51), (52, 52), (65, 60), (None, 60)):
    h2, e2 = fresh()
    e2.runtime_data.local_fit = types.SimpleNamespace(tank_own_max=lambda own=own: own)
    for key in ("tank_target_normal", "tank_target_max"):
        assert PS.setting_meta(e2.runtime_data)[key]["max"] == high, (own, key)
        assert run(PS.set_setting(h2, e2, key, high)) is None and e2.options[K.OPT_SETTINGS][key] == high
        r = run(PS.set_setting(h2, e2, key, high + 1))
        assert r and (f"higher than {high} °C" in r or high == 60) and e2.options[K.OPT_SETTINGS][key] == high, (own, r)
# setup values: set during setup, refused here (Reconfigure), nothing stored
for k in ("markup", "tariff", "tariff_offpeak_start", "hp_model", "hybrid"):
    assert "Reconfigure" in run(PS.set_setting(hass, entry, k, K.NUM_BY_KEY[k].min if k in K.NUM_BY_KEY else "x")), k
before = dict(entry.options[K.OPT_SETTINGS])
for k in ("markup", "tariff", "hp_model"):
    run(PS.set_setting(hass, entry, k, "x"))
assert entry.options[K.OPT_SETTINGS] == before
print("advanced values ok, setup values refused")

# learned: set at once through the coordinator, no options change
n_up = len(hass.config_entries.updates)
assert run(PS.set_setting(hass, entry, "p_heat_loss", 0.2)) is None
assert entry.runtime_data.learned == [{"p_heat_loss": 0.2}] and len(hass.config_entries.updates) == n_up
print("learned ok")

# the boost only with the defrost guard
hass, entry = fresh(gate="the defrost guard is missing")
assert run(PS.set_setting(hass, entry, "use_alt", True)) == "the defrost guard is missing"
assert hass.config_entries.updates == []
hass, entry = fresh(gate=None)
assert run(PS.set_setting(hass, entry, "use_alt", True)) is None and entry.options[K.OPT_SETTINGS]["use_alt"] is True
print("alt gate ok")

# sources: set during setup only (no editor here any more)
assert not hasattr(PS, "set_source")
hass, entry = fresh()

# the lists, parsed like the config flow
from wpo.heatpump.power_limit_schedule import OPT_KEY as SCHED  # noqa: E402
from wpo.models.other_heat import OPT_KEY as HEAT  # noqa: E402
assert PS.set_list(hass, entry, SCHED, [{"entity_id": "schedule.cooking", "kw": 2}, {"entity_id": "switch.x", "kw": 1},
                                         {"entity_id": "schedule.cooking", "kw": 1.5}]) is None
assert entry.options[SCHED] == [{"entity_id": "schedule.cooking", "kw": 1.5}]
assert "Reconfigure" in PS.set_list(hass, entry, HEAT, [{"name": "Stove", "on_entity": "switch.heater", "kind": "fuel"}])
assert HEAT not in entry.options                                                 # the Other heat sources: setup
assert "not a list setting" in PS.set_list(hass, entry, "other", [])
assert "takes a list" in PS.set_list(hass, entry, SCHED, {"entity_id": "schedule.cooking"})
print("lists ok")

# the view the editors start from
v = PS.options_view(entry)
assert v["schedules"] == entry.options[SCHED] and v["schedules_key"] == SCHED
info = {x["key"]: x for x in v["source_info"]}
assert info["room"]["required"] and info["room"]["domains"] == ["sensor"] and info["outdoor_hp"]["required"]
assert not {"weather", "outdoor", "wind", "irradiance", "humidity"} & set(info), "no weather sources (Open-Meteo only)"
assert all(x["label"] for x in v["source_info"])
assert v["heat_meter"] is None                                 # only with the box ticked and its sensors set
assert PS.options_view(types.SimpleNamespace(options={"heat_meter": True, "meter_flow": "sensor.f", "meter_outlet": "sensor.o",
                                                      "meter_inlet": "sensor.i"}))["heat_meter"] == {
    "meter_flow": "sensor.f", "meter_outlet": "sensor.o", "meter_inlet": "sensor.i"}
# options stored before (by the old options flow) keep working: read as they are, untouched by a new change
hass, entry = fresh()
entry.options = {K.OPT_SETTINGS: {"markup": 0.03, "flow_max": 48.0}, SCHED: [{"entity_id": "schedule.cooking", "kw": 1.0}],
                 "room": "sensor.room2"}
assert run(PS.set_setting(hass, entry, "min_on", 20)) is None
st = entry.options[K.OPT_SETTINGS]
assert (st["markup"], st["flow_max"], st["min_on"]) == (0.03, 48.0, 20), st
assert entry.options["room"] == "sensor.room2" and entry.options[SCHED] == [{"entity_id": "schedule.cooking", "kw": 1.0}]
print("stored options ok")

# the HeishaMon actions: dispatched to the HeishaMon setup and the rules; an unknown one refused
W = importlib.import_module("wpo.heatpump.heishamon_web")
RD = importlib.import_module("wpo.heatpump.rules_delivery")
seen = []


async def fake_setup(h, e, turn_on=False, client_factory=None):
    seen.append(("setup", turn_on))
    return {"host": "192.0.2.10"}, None


async def fake_rules(h, coord, action, overwrite=False, sleep=None):
    seen.append(("rules", action, overwrite))
    return None, "not now"
W.panel_setup, RD.panel_rules = fake_setup, fake_rules
assert run(PS.heishamon(hass, entry, "setup_check")) == ({"host": "192.0.2.10"}, None)
assert run(PS.heishamon(hass, entry, "setup_turn_on"))[1] is None
assert run(PS.heishamon(hass, entry, "rules_install", overwrite=True)) == (None, "not now")
assert run(PS.heishamon(hass, entry, "rules_view"))[1] == "not now"
assert "not a HeishaMon action" in run(PS.heishamon(hass, entry, "format_flash"))[1]
assert seen == [("setup", False), ("setup", True), ("rules", "install", True), ("rules", "view", False)], seen
print("heishamon actions ok")

# the websocket commands: admin only, the message schema, an error with the reason or the result
P = importlib.import_module("wpo.ha.panel")
assert P.WS_HEISHAMON == "wp_optimizer/heishamon" and not hasattr(P, "WS_SET_SOURCE")


class Conn:
    def __init__(self):
        self.out = []

    def send_result(self, i, r):
        self.out.append(("result", i, r))

    def send_error(self, i, code, msg):
        self.out.append(("error", i, code, msg))
hass, entry = fresh()
P._entry = lambda h: entry
c = Conn()
run(P.ws_set(hass, c, {"id": 1, "type": P.WS_SET_SETTING, "key": "flow_max", "value": 50}))
run(P.ws_set(hass, c, {"id": 2, "type": P.WS_SET_SETTING, "key": "markup", "value": 0.02}))
run(P.ws_set(hass, c, {"id": 3, "type": P.WS_HEISHAMON, "action": "setup_check"}))
run(P.ws_set(hass, c, {"id": 4, "type": P.WS_HEISHAMON, "action": "rules_check"}))
assert c.out[0] == ("result", 1, {"ok": True}) and entry.options[K.OPT_SETTINGS]["flow_max"] == 50
assert c.out[1][:3] == ("error", 2, "invalid") and "Reconfigure" in c.out[1][3]
assert c.out[2] == ("result", 3, {"host": "192.0.2.10"}) and c.out[3] == ("error", 4, "invalid", "not now")
P._entry = lambda h: None
run(P.ws_set(hass, c, {"id": 5, "type": P.WS_SET_SETTING, "key": "flow_max", "value": 50}))
assert c.out[4][:3] == ("error", 5, "not_loaded")
# the schemas and admin only: a stand-in voluptuous and websocket_api record what the commands declare
vol = types.ModuleType("voluptuous")


class _Key(str):
    def __new__(cls, k):
        o = str.__new__(cls, k)
        o.required = cls is vol.Required
        return o
vol.Required = type("Required", (_Key,), {})
vol.Optional = type("Optional", (_Key,), {})
vol.In = lambda opts: ("in", tuple(opts))
sys.modules["voluptuous"] = vol
wsapi = sys.modules["homeassistant.components.websocket_api"] = types.ModuleType("websocket_api")
sys.modules["homeassistant.components"].websocket_api = wsapi
wsapi.websocket_command = lambda schema: (lambda f: setattr(f, "schema", schema) or f)
wsapi.async_response = lambda f: f


def _admin(f):
    f.admin = True
    return f
wsapi.require_admin = _admin
cmds = {h.schema["type"]: h for h in P._make_set_ws()}
assert set(cmds) == {"wp_optimizer/set_setting", "wp_optimizer/set_list", "wp_optimizer/heishamon"}, set(cmds)
assert all(getattr(h, "admin", False) for h in cmds.values())                       # admin only, every one
hm = cmds["wp_optimizer/heishamon"].schema
assert hm["action"] == ("in", PS.HEISHAMON_ACTIONS) and [k for k in hm if k == "action"][0].required
assert not [k for k in hm if k == "overwrite"][0].required
print("websocket commands ok")
print("panel settings tests ok")
