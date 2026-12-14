"""Step 8: the setup flow for a fresh install (first screen: HeishaMon device, the Model with its support level, room,
price + tax switch; the rest automatic or under More settings), Reconfigure for an existing install (data kept), the
Configure menu (expert settings in groups, learned values, panel), the one-time move of the settings out of the
entities, and every form field labelled in strings.json."""
import asyncio, importlib, json, os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from parts_stub import flat  # noqa: E402
import flow_stub
flow_stub.install()
import ha_stub
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
CF = importlib.import_module("wpo.config_flow")
C = importlib.import_module("wpo.const")
SM = importlib.import_module("wpo.ha.settings_migrate")
MS = importlib.import_module("wpo.models.model_support")
NS = types.SimpleNamespace
run = lambda c: asyncio.get_event_loop().run_until_complete(c)
asyncio.set_event_loop(asyncio.new_event_loop())


class Reg:
    """Entity registry stand-in: entries by entity id; unique ids '<entry>_<key>' for HeishaOpt's own."""
    def __init__(self, hass):
        self.entities = hass.registry

    def async_get_entity_id(self, platform, domain, uid):
        return next((e.entity_id for e in self.entities.values() if e.unique_id == uid and e.entity_id.startswith(platform + ".")), None)


sys.modules["homeassistant.helpers.entity_registry"].async_get = lambda hass: Reg(hass)


def ent(eid, platform, uid, dev="dev_hm", entry="hm_entry"):
    return NS(entity_id=eid, platform=platform, unique_id=uid, disabled_by=None, device_class=None,
              original_device_class=None, config_entry_id=entry, device_id=dev)


def make_hass(model="WH-MDC05J3E5 5 1ph HP", with_weather=True):
    hass = ha_stub.Hass()
    hass.config_entries = flow_stub.ConfigEntries()
    s = hass.states
    hp = {"outlet": ("sensor.panasonic_heat_pump_main_main_outlet_temp", "TOP6"),
          "heat_power": ("sensor.panasonic_heat_pump_main_heat_power_production", "TOP15"),
          "elec_power": ("sensor.panasonic_heat_pump_main_heat_power_consumption", "TOP16"),
          "outdoor_hp": ("sensor.panasonic_heat_pump_main_outside_temp", "TOP14"),
          "model": ("sensor.panasonic_heat_pump_main_heat_pump_model", "TOP92")}
    for key, (eid, top) in hp.items():
        hass.registry[eid] = ent(eid, "aquarea", f"hm_entry-{top}")
        s.set(eid, model if key == "model" else 20)
    s.set("sensor.nordpool", 0.2, {"raw_today": [{"value": 0.2}]})
    hass.registry["sensor.nordpool"] = ent("sensor.nordpool", "nordpool", "np1", dev="", entry="np")
    if with_weather:
        s.set("weather.home", "cloudy")
        hass.registry["weather.home"] = ent("weather.home", "met", "w1", dev="", entry="met")
    s.set("sensor.living_room_temperature", 20.5)
    return hass


def flow(hass, cls=CF.WpoConfigFlow, context=None):
    f = cls()
    f.hass, f.context = hass, context or {}
    return f


# ---- the Model and whether it is supported (the manifest: maps/manifest.json)
info = MS.describe("WH-MDC05J3E5 5 1ph HP")
assert info["model"] == "MDC05J3E5" and info["supported"] and info["map_version"], info
txt = MS.summary(info)
assert "MDC05J3E5" in txt and "**supported**" in txt and "Supported Models" in txt, txt
assert "no model reported" in MS.summary(MS.describe(None)).lower()
assert MS.describe("WH-MDC05J3E5 5 1ph HP", "none")["model"] is None
assert "**supported**" in MS.summary(MS.describe("WH-SDC0509L3E5 9 1 ph HP"))                  # L (maps 2026.12.13-3)
assert "not supported" in MS.summary(MS.describe("WH-MDC05H3E5 5 1ph HP")), MS.summary(MS.describe("WH-MDC05H3E5 5 1ph HP"))
u = MS.support_of("XYZ")
assert not u["supported"] and not u["oem_validated"] and u["help_url"].endswith("supported-models.md"), u

# ---- fresh install: main → prices → entry
hass = make_hass()
f = flow(hass)
r = run(f.async_step_user())
assert r["type"] == "form" and r["step_id"] == "main", r
fl = flow_stub.fields(r)
assert list(fl) == ["heishamon_device", "hp_model", "room", "tariff", "advanced"], list(fl)
assert fl["heishamon_device"][1] == "dev_hm", fl["heishamon_device"]           # the HeishaMon device suggested
assert fl["room"][1] == "sensor.living_room_temperature" and fl["tariff"][0] == "dynamic"
assert fl["hp_model"][0] == "auto"
assert "MDC05J3E5" in r["description_placeholders"]["model"], r["description_placeholders"]
r = run(f.async_step_main({"heishamon_device": "dev_hm", "hp_model": "auto", "room": "sensor.living_room_temperature",
                           "tariff": "dynamic", "advanced": False}))
assert r["step_id"] == "tariff_dynamic", r
dyn = flow_stub.fields(r)
assert list(dyn) == ["price", "price_incl", "price_forecast"] and dyn["price"][1] == "sensor.nordpool" and dyn["price_incl"][0] is False
r = run(f.async_step_tariff_dynamic({"price": "sensor.nordpool", "price_incl": False, "price_forecast": False}))
assert r["type"] == "form" and r["step_id"] == "prices", r
assert list(flow_stub.fields(r)) == ["markup", "energy_tax", "vat"]
r = run(f.async_step_prices({"markup": 0.03, "energy_tax": 0.11, "vat": 21}))
assert r["type"] == "create_entry", r
opts = r["options"]
assert opts["room"] == "sensor.living_room_temperature" and opts["price"] == "sensor.nordpool" and opts["heishamon_device"] == "dev_hm"
assert opts["settings"]["tariff"] == "dynamic"
st = opts["settings"]
assert set(st) == set(C.SETUP_KEYS) | set(C.OPTION_KEYS), set(st) ^ (set(C.SETUP_KEYS) | set(C.OPTION_KEYS))
assert st["markup"] == 0.03 and st["energy_tax"] == 0.11 and st["price_incl"] is False and st["flow_max"] == 40
print("fresh install ok:", sorted(k for k in opts if k != "settings"))

# price including tax: no prices step
f = flow(make_hass()); run(f.async_step_user())
run(f.async_step_main({"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
r = run(f.async_step_tariff_dynamic({"price_incl": True, "price_forecast": True}))
assert r["type"] == "create_entry" and r["options"]["settings"]["price_incl"] is True, r
assert r["options"]["settings"]["price_forecast"] is True

# a fixed tariff: one price, no price sensor needed (none found here either)
h = make_hass(); h.states.d.pop("sensor.nordpool"); h.registry.pop("sensor.nordpool")
f = flow(h); run(f.async_step_user())
r = run(f.async_step_main({"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "fixed"}))
assert r["step_id"] == "tariff_fixed" and list(flow_stub.fields(r)) == ["tariff_price", "price_incl"], r
r = run(f.async_step_tariff_fixed({"tariff_price": 0.27, "price_incl": True}))
o = r["options"]
assert r["type"] == "create_entry" and o["settings"]["tariff"] == "fixed" and o["settings"]["tariff_price"] == 0.27 and "price" not in o, r
# the tariff as the backend reads it (plan/tariff.py)
TF = importlib.import_module("wpo.plan.tariff")
assert TF.kind(o["settings"]) == "fixed" and not TF.is_dynamic(o["settings"])
# two-rate: two prices and the hours
f = flow(make_hass()); run(f.async_step_user())
r = run(f.async_step_main({"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "two_rate"}))
assert list(flow_stub.fields(r)) == [*TF.KEYS[1:], "price_incl"], list(flow_stub.fields(r))
r = run(f.async_step_tariff_two_rate({"tariff_price": 0.31, "tariff_offpeak_price": 0.24, "tariff_offpeak_start": "23:00:00",
                                      "tariff_offpeak_end": "07:00", "tariff_offpeak_weekend": True, "price_incl": True}))
st = r["options"]["settings"]
assert r["type"] == "create_entry" and st["tariff"] == "two_rate" and st["tariff_offpeak_price"] == 0.24, st
assert st["tariff_offpeak_start"] == "23:00" and st["tariff_offpeak_end"] == "07:00" and TF.windows(st), st
# without a price sensor a dynamic tariff needs one: the sources step
h = make_hass(); h.states.d.pop("sensor.nordpool"); h.registry.pop("sensor.nordpool")
f = flow(h); run(f.async_step_user())
run(f.async_step_main({"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
r = run(f.async_step_tariff_dynamic({"price_incl": True}))
assert r["step_id"] == "sources", r

# More settings: sources → hybrid
f = flow(make_hass()); run(f.async_step_user())
run(f.async_step_main({"room": "sensor.living_room_temperature", "hp_model": "MDC07J3E5", "tariff": "dynamic", "advanced": True}))
r = run(f.async_step_tariff_dynamic({"price_incl": True, "price_forecast": True}))
assert r["step_id"] == "sources", r
srcf = flow_stub.fields(r)
assert "outlet" in srcf and srcf["outlet"][1] == "sensor.panasonic_heat_pump_main_main_outlet_temp"
r = run(f.async_step_sources({"outlet": "sensor.other_outlet"}))
assert r["step_id"] == "hybrid", r
hyf = flow_stub.fields(r)
assert set(CF.HYBRID_SETTINGS) <= set(hyf), set(CF.HYBRID_SETTINGS) - set(hyf)
r = run(f.async_step_hybrid({"hybrid": True, "hybrid_source": "pellet_stove", "hybrid_boiler_max_kw": 12}))
assert r["step_id"] == "other_heat" and list(flow_stub.fields(r)) == ["heat_sources"], r      # More settings: other heat sources
r = run(f.async_step_other_heat({"heat_sources": [{"name": "Stove", "on_entity": "binary_sensor.stove", "kind": "fuel"},
                                                  {"name": "no entity"}]}))
assert r["type"] == "create_entry", r
assert [e["name"] for e in r["options"]["heat_sources"]] == ["Stove"], r["options"]["heat_sources"]
o = r["options"]
assert o["outlet"] == "sensor.other_outlet" and o["settings"]["hp_model"] == "MDC07J3E5" and o["settings"]["price_forecast"] is True
assert o["settings"]["hybrid"] is True and o["settings"]["hybrid_source"] == "pellet_stove" and o["settings"]["hybrid_boiler_max_kw"] == 12
assert "price_incl" in o["settings"] and "markup" in o["settings"]

# a required source not found (no weather): the sources step with the error, not an entry
f = flow(make_hass(with_weather=False)); run(f.async_step_user())
run(f.async_step_main({"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
r = run(f.async_step_tariff_dynamic({"price_incl": True}))
assert r["step_id"] == "sources", r
r = run(f.async_step_sources({}))
assert r["step_id"] == "sources" and r["errors"] == {"base": "missing"} and "weather" in r["description_placeholders"]["missing"], r
r = run(f.async_step_sources({"weather": "weather.other"}))
assert r["type"] == "create_entry" and r["options"]["weather"] == "weather.other"
# a second instance is refused
hass2 = make_hass(); hass2.config_entries.entries.append(flow_stub.Entry({}))
assert run(flow(hass2).async_step_user())["reason"] == "single_instance_allowed"

# ---- Reconfigure: the same questions with the entry's values; data and other options kept
hass = make_hass()
old = {"room": "sensor.old_room", "outlet": "sensor.my_outlet", "hide_panel": True,
       "settings": {**SM.entry_settings({}), "markup": 0.05, "flow_max": 45.0, "price_incl": False}}
entry = flow_stub.Entry(old, "e1"); hass.config_entries.entries.append(entry)
f = flow(hass, context={"source": "reconfigure", "entry_id": "e1"})
r = run(f.async_step_reconfigure())
assert r["step_id"] == "main" and flow_stub.fields(r)["room"][1] == "sensor.old_room", flow_stub.fields(r)["room"]
r = run(f.async_step_main({"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
assert r["step_id"] == "tariff_dynamic" and flow_stub.fields(r)["price_incl"][0] is False   # an existing install: dynamic
r = run(f.async_step_tariff_dynamic({"price_incl": False, "price_forecast": False}))
assert r["step_id"] == "prices" and flow_stub.fields(r)["markup"][0] == 0.05
r = run(f.async_step_prices({"markup": 0.04, "energy_tax": 0.1016, "vat": 21}))
assert r["type"] == "abort" and r["reason"] == "reconfigure_successful", r
new = entry.options
assert new["room"] == "sensor.living_room_temperature" and new["outlet"] == "sensor.my_outlet" and new["hide_panel"] is True
assert new["settings"]["markup"] == 0.04 and new["settings"]["flow_max"] == 45.0, new["settings"]
print("reconfigure ok")

# ---- Configure: the menu, the expert settings in groups, the panel, the learned values
grouped = [k for keys in CF.OPTION_GROUPS.values() for k in keys]
assert sorted(grouped) == sorted(C.OPTION_KEYS), set(grouped) ^ set(C.OPTION_KEYS)
setup_keys = [*CF.MAIN_SETTINGS, *CF.DYNAMIC_SETTINGS, *CF.PRICE_SETTINGS, *CF.SOURCES_SETTINGS, *CF.HYBRID_SETTINGS,
              *TF.KEYS]
assert sorted(setup_keys) == sorted(C.SETUP_KEYS), set(setup_keys) ^ set(C.SETUP_KEYS)
assert len(C.ENTITY_KEYS) == 17, sorted(C.ENTITY_KEYS)
of = CF.WpoOptionsFlow(); of.hass = hass; of.config_entry = entry
r = run(of.async_step_init())
assert r["type"] == "menu" and r["menu_options"] == ["settings", "schedules", "learned", "heishamon", "rules", "panel"], r
r = run(of.async_step_settings())
sf = flow_stub.fields(r)
assert sf["water.flow_max"][0] == 45.0 and sf["alt_sensor.use_alt"][0] is False, sf["water.flow_max"]
new_set = {"water": {"flow_max": 50, "flow_min": 22, "target_low": 20, "fallback_target": 35},
           "alt_sensor": {"use_alt": True, "control_alt": False, "alt_offset_k": -5.5, "alt_slope": -0.16}}
# the boost on only with HeishaOpt's defrost guard on HeishaMon (heatpump/defrost_guard.py): refused (not running / no guard) ...
r = run(of.async_step_settings(new_set))
assert r["type"] == "form" and r["errors"] == {"base": "use_alt_refused"} and "not running" in r["description_placeholders"]["reason"], r


class GateCoord:
    def __init__(self, refuse):
        flat(self)
        self.settings, self.refuse, self.seen = {}, refuse, None

    async def async_use_alt_gate(self):
        self.seen = dict(self.settings)
        return self.refuse
entry.runtime_data = GateCoord("The alternative-sensor boost stays off: HeishaOpt's rules are missing")
entry.runtime_data.settings = {"alt_offset_k": -6.0, "alt_slope": -0.16}
r = run(of.async_step_settings(new_set))
assert r["errors"] == {"base": "use_alt_refused"} and "missing" in r["description_placeholders"]["reason"]
assert entry.runtime_data.seen == {"alt_offset_k": -5.5, "alt_slope": -0.16}        # checked with the new offset and slope
assert entry.runtime_data.settings == {"alt_offset_k": -6.0, "alt_slope": -0.16}    # refused: the running values kept
entry.runtime_data = GateCoord(None)                                                # ... allowed with the guard
r = run(of.async_step_settings(new_set))
assert r["type"] == "create_entry" and r["data"]["settings"]["flow_max"] == 50 and r["data"]["settings"]["use_alt"] is True
assert r["data"]["settings"]["markup"] == 0.04 and r["data"]["room"] == "sensor.living_room_temperature"   # the rest kept
r = run(of.async_step_panel({"hide_panel": False}))
assert r["data"]["hide_panel"] is False and r["data"]["settings"]["markup"] == 0.04
r = run(of.async_step_schedules({"power_schedules": [{"entity_id": "schedule.cook", "kw": 1.5}]}))
assert r["data"]["power_schedules"] and r["data"]["settings"]["markup"] == 0.04, r["data"]


class FakeCoord:
    def __init__(self):
        flat(self)
        self.settings, self.set = {"p_heat_loss": 0.2}, None

    async def async_set_learned(self, values):
        self.set = values
        return list(values)
entry.runtime_data = FakeCoord()
r = run(of.async_step_learned())
lf = flow_stub.fields(r)
assert list(lf) == list(C.LEARNED_KEYS) and lf["p_heat_loss"][1] == 0.2
r = run(of.async_step_learned({"p_heat_loss": 0.25}))
assert entry.runtime_data.set == {"p_heat_loss": 0.25} and r["type"] == "create_entry" and r["data"] == entry.options
print("configure ok")

# ---- the coordinator's learned values: stored, overridden by hand, from the old entities once
ha_stub_C = importlib.import_module("wpo.coordinator")
co = ha_stub_C.WpoCoordinator(make_hass(), ha_stub.sys.modules["homeassistant.config_entries"].ConfigEntry(
    {"settings": {"flow_max": 48, "markup": 0.07}}))
assert co.settings["flow_max"] == 48 and co.settings["markup"] == 0.07 and co.settings["vat"] == 21
co.learned_migrated = {"p_heat_loss": 0.31}
co.learned_load(None)
assert co.settings["p_heat_loss"] == 0.31
co.learned_load({"p_heat_loss": 0.27})
assert co.settings["p_heat_loss"] == 0.27
co.learned_load({"p_internal_gain": 0.11, "p_sun_gain": 0.002, "p_gain_c1": 0.05})   # stored before the rename
assert co.settings["p_internal_heat_gain"] == 0.11 and co.settings["p_sun_heat_gain"] == 0.002
assert co.settings["p_internal_heat_gain_c1"] == 0.05 and "p_internal_gain" not in co.settings
co.settings["mode"] = "off"
ch = run(co.async_set_learned({"p_heat_loss": 0.29, "p_nonsense": 1, "flow_max": 30}))
assert ch == ["p_heat_loss"] and co._store.data["learned"]["p_heat_loss"] == 0.29 and co.settings["flow_max"] == 48

# ---- the one-time move out of the entities (restore data of the old entities)
hass = make_hass()
hass.config_entries = flow_stub.ConfigEntries()
for eid, uid in (("number.wpo_flow_max", "e2_flow_max"), ("switch.wpo_price_incl", "e2_price_incl"),
                 ("number.my_markup", "e2_markup"), ("number.wpo_p_heat_loss", "e2_p_heat_loss"),
                 ("select.wpo_hp_model", "e2_hp_model")):
    hass.registry[eid] = ent(eid, "wp_optimizer", uid)
old_states = {"number.wpo_flow_max": "44.5", "switch.wpo_price_incl": "on", "number.my_markup": "0.031",
              "number.wpo_p_heat_loss": "0.244", "select.wpo_hp_model": "MDC09J3E5", "number.wpo_vat": "unavailable"}
rs = types.ModuleType("homeassistant.helpers.restore_state")
rs.async_get = lambda h: NS(async_get_stored_state=lambda eid: NS(state=ha_stub.State(eid, old_states[eid])) if eid in old_states else None)
sys.modules["homeassistant.helpers.restore_state"] = rs
e2 = flow_stub.Entry({"room": "sensor.r"}, "e2"); hass.config_entries.entries.append(e2)
learned = run(SM.async_migrate(hass, e2))
s2 = e2.options["settings"]
assert s2["flow_max"] == 44.5 and s2["price_incl"] is True and s2["markup"] == 0.031 and s2["hp_model"] == "MDC09J3E5", s2
assert s2["vat"] == 21 and set(s2) == set(SM.ENTRY_KEYS) and e2.options["room"] == "sensor.r"
assert learned == {"p_heat_loss": 0.244}, learned
assert run(SM.async_migrate(hass, e2)) == {"p_heat_loss": 0.244} and len(hass.config_entries.updates) == 1   # once
# the moved entities are removed and listed with their new place
moved = {k for _, k in C.STEP8_MOVED}
assert {"flow_max", "price_incl", "hp_model", "p_heat_loss"} <= moved and not (moved & C.ENTITY_KEYS)
assert all(k in C.REPLACED_ENTITIES for k in moved) and set(C.STEP8_MOVED) <= set(C.REMOVED_ENTITIES)
assert "Reconfigure" in C.REPLACED_ENTITIES["markup"] and "Configure" in C.REPLACED_ENTITIES["flow_max"]
print("migration ok")

# ---- every field of every form has a label (strings.json = translations/en.json)
S = json.load(open(os.path.join(PKG, "strings.json"), encoding="utf-8"))
assert S == json.load(open(os.path.join(PKG, "translations", "en.json"), encoding="utf-8"))
cs, os_ = S["config"]["step"], S["options"]["step"]
assert set(cs["main"]["data"]) == set(fl), set(fl) ^ set(cs["main"]["data"])
assert set(srcf) <= set(cs["sources"]["data"]), set(srcf) - set(cs["sources"]["data"])
assert set(hyf) <= set(cs["hybrid"]["data"]) and set(CF.PRICE_SETTINGS) <= set(cs["prices"]["data"])
assert set(dyn) <= set(cs["tariff_dynamic"]["data"]) and set(CF.TARIFF_FIELDS["two_rate"]) <= set(cs["tariff_two_rate"]["data"])
assert set(S["selector"]["tariff"]["options"]) == set(TF.KINDS)
assert set(CF.TARIFF_FIELDS["fixed"]) <= set(cs["tariff_fixed"]["data"])
assert "{reason}" in S["options"]["error"]["use_alt_refused"] and "heishamon_host" in cs["sources"]["data"]
for g, keys in CF.OPTION_GROUPS.items():
    assert set(keys) <= set(os_["settings"]["sections"][g]["data"]), g
assert set(C.LEARNED_KEYS) <= set(os_["learned"]["data"])
assert set(os_["init"]["menu_options"]) == {"settings", "schedules", "learned", "heishamon", "rules", "panel"}
assert "heat_sources" in cs["other_heat"]["data"] and "power_schedules" in os_["schedules"]["data"]
for reason in ("reconfigure_successful", "single_instance_allowed"):
    assert reason in S["config"]["abort"]
assert "{model}" in cs["main"]["description"]
print("config flow tests ok")
