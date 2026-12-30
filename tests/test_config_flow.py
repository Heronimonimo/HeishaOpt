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


# ---- the Model and whether it is supported (the catalogue: models/catalogue.json)
info = MS.describe("WH-MDC05J3E5 5 1ph HP")
assert info["model"] == "MDC05J3E5" and info["supported"] and info["model_version"], info
txt = MS.summary(info)
assert "MDC05J3E5" in txt and "**supported**" in txt and "Supported Models" in txt, txt
assert "no model reported" in MS.summary(MS.describe(None)).lower()
assert MS.describe("WH-MDC05J3E5 5 1ph HP", "none")["model"] is None
assert "**supported**" in MS.summary(MS.describe("WH-SDC0509L3E5 9 1 ph HP"))                  # L (maps 2026.12.13-3)
assert "shadow mode only" in MS.summary(MS.describe("WH-SDC0316M9E8 12 3ph T-CAP - M-series"))
u = MS.support_of("XYZ")
assert not u["supported"] and not u["user_validated"] and u["help_url"] == "https://heronimonimo.github.io/HeishaOpt/supported-models/", u

async def comfort(f, r):
    """Past the target and style of a first setup, if that is the screen."""
    return await f.async_step_comfort({"target_temp": 20.5, "comfort_style": "flexible"}) if r["step_id"] == "comfort" else r


async def main(f, answers):
    return await comfort(f, await f.async_step_main(answers))


# ---- fresh install: main → target and style → prices → entry
hass = make_hass()
f = flow(hass)
r = run(f.async_step_user())
assert r["type"] == "form" and r["step_id"] == "main", r
fl = flow_stub.fields(r)
assert list(fl) == ["heishamon_device", "hp_model", "room", "tariff", "hybrid", "heat_meter", "advanced"], list(fl)
assert fl["heishamon_device"][1] == "dev_hm", fl["heishamon_device"]           # the HeishaMon device suggested
assert fl["room"][1] == "sensor.living_room_temperature" and fl["tariff"][0] == "dynamic"
assert fl["hp_model"][0] == "auto"
assert "MDC05J3E5" in r["description_placeholders"]["model"], r["description_placeholders"]
r = run(f.async_step_main({"heishamon_device": "dev_hm", "hp_model": "auto", "room": "sensor.living_room_temperature",
                           "tariff": "dynamic", "advanced": False}))
assert r["step_id"] == "comfort" and list(flow_stub.fields(r)) == ["target_temp", "comfort_style"], r
assert flow_stub.fields(r)["target_temp"][0] == 21.5 and flow_stub.fields(r)["comfort_style"][0] == "balanced"   # no history
r = run(comfort(f, r))
assert f._opts["first_comfort"] == {"target_temp": 20.5, "comfort_style": "flexible"}
assert r["step_id"] == "tariff_sensor", r
dyn = flow_stub.fields(r)
assert list(dyn) == ["price", "price_incl", "price_forecast", "price_zone"] and dyn["price"][1] == "sensor.nordpool" and dyn["price_incl"][0] is False
r = run(f.async_step_tariff_sensor({"price": "sensor.nordpool", "price_incl": False, "price_forecast": False}))
assert r["type"] == "form" and r["step_id"] == "prices", r
assert list(flow_stub.fields(r)) == ["markup", "energy_tax", "vat"]
r = run(f.async_step_prices({"markup": 0.03, "energy_tax": 0.11, "vat": 21}))
assert r["type"] == "create_entry", r
opts = r["options"]
assert opts["room"] == "sensor.living_room_temperature" and opts["price"] == "sensor.nordpool" and opts["heishamon_device"] == "dev_hm"
assert opts["settings"]["tariff"] == "dynamic"
st = opts["settings"]
assert set(st) == set(C.SETUP_KEYS) | set(C.OPTION_KEYS), set(st) ^ (set(C.SETUP_KEYS) | set(C.OPTION_KEYS))
assert st["markup"] == 0.03 and st["energy_tax"] == 0.11 and st["price_incl"] is False and st["flow_max"] == 45
print("fresh install ok:", sorted(k for k in opts if k != "settings"))

# price including tax: no prices step
f = flow(make_hass()); run(f.async_step_user())
run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
r = run(f.async_step_tariff_sensor({"price_incl": True, "price_forecast": False}))
assert r["type"] == "create_entry" and r["options"]["settings"]["price_incl"] is True, r
# a country EpexPredictor covers: its prices, no price sensor; only what the bill adds (Denmark: the zone must be chosen)
PARTS = {"markup": 0.03, "energy_tax": 0.1, "vat": 21}
def dynamic(country):
    hc = make_hass(); hc.config.country = country
    f = flow(hc); run(f.async_step_user())
    return f, run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
f, r = dynamic("NL")
assert r["step_id"] == "tariff_dynamic", r
assert list(flow_stub.fields(r)) == ["markup", "energy_tax", "vat", "price_hourly", "own_price_sensor"] and flow_stub.fields(r)["own_price_sensor"][0] is False
r = run(f.async_step_tariff_dynamic({**PARTS, "price_hourly": True}))
st = r["options"]["settings"]
assert r["type"] == "create_entry" and st["price_source"] == "market" and st["price_incl"] is False and st["price_hourly"] is True and st["markup"] == 0.03, r
market_entry = r["options"]
f, r = dynamic("DK")
assert list(flow_stub.fields(r))[0] == "price_zone", r
r = run(f.async_step_tariff_dynamic({**PARTS, "price_zone": "auto"}))
assert r["step_id"] == "tariff_dynamic" and r["errors"] == {"price_zone": "choose_zone"}, r
r = run(f.async_step_tariff_dynamic({**PARTS, "price_zone": "dk2"}))
assert r["type"] == "create_entry" and r["options"]["settings"]["price_zone"] == "dk2", r
# an own price sensor instead: its form, with the forecast on; the price parts are not asked twice
f, r = dynamic("NL")
r = run(f.async_step_tariff_dynamic({**PARTS, "own_price_sensor": True}))
assert r["step_id"] == "tariff_sensor" and flow_stub.fields(r)["price_forecast"][0] is True, r
r = run(f.async_step_tariff_sensor({"price": "sensor.nordpool", "price_incl": False, "price_forecast": True, "price_zone": "auto"}))
st = r["options"]["settings"]
assert r["type"] == "create_entry" and st["price_source"] == "sensor" and st["energy_tax"] == 0.1 and st["price_forecast"] is True, r
# elsewhere: the price sensor straight away, without a forecast
for country in ("PL", None):
    f, r = dynamic(country)
    assert r["step_id"] == "tariff_sensor" and flow_stub.fields(r)["price_forecast"][0] is False, (country, r)
# Reconfigure: the choice stays as it was
for opts, own in ((market_entry, False), ({**market_entry, "settings": {**market_entry["settings"], "price_source": "sensor"}}, True)):
    hc = make_hass(); hc.config.country = "NL"; hc.config_entries.entries.append(flow_stub.Entry(dict(opts), "em"))
    f = flow(hc, context={"source": "reconfigure", "entry_id": "em"}); run(f.async_step_reconfigure())
    r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
    assert flow_stub.fields(r)["own_price_sensor"][0] is own and flow_stub.fields(r)["markup"][0] == 0.03, r
# ... unless the price forecast is on: its prices are without tax (#103)
f = flow(make_hass()); run(f.async_step_user())
run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
r = run(f.async_step_tariff_sensor({"price_incl": True, "price_forecast": True, "price_zone": "auto"}))
assert r["step_id"] == "tariff_sensor" and r["errors"] == {"price_zone": "price_zone"}, r    # no country: which zone?
r = run(f.async_step_tariff_sensor({"price_incl": True, "price_forecast": True, "price_zone": "dk1"}))
assert r["step_id"] == "prices" and f._settings()["price_zone"] == "dk1", r
r = run(f.async_step_prices({"markup": 0.02, "energy_tax": 0.09, "vat": 21}))
assert r["type"] == "create_entry" and r["options"]["settings"]["energy_tax"] == 0.09, r
assert r["options"]["settings"]["price_forecast"] is True

# a fixed tariff: one price, no price sensor needed (none found here either)
h = make_hass(); h.states.d.pop("sensor.nordpool"); h.registry.pop("sensor.nordpool")
f = flow(h); run(f.async_step_user())
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "fixed"}))
assert r["step_id"] == "tariff_fixed" and list(flow_stub.fields(r)) == ["tariff_price", "price_incl"], r
r = run(f.async_step_tariff_fixed({"tariff_price": 0.27, "price_incl": True}))
o = r["options"]
assert r["type"] == "create_entry" and o["settings"]["tariff"] == "fixed" and o["settings"]["tariff_price"] == 0.27 and "price" not in o, r
# the tariff as the backend reads it (plan/tariff.py)
TF = importlib.import_module("wpo.plan.tariff")
assert TF.kind(o["settings"]) == "fixed" and not TF.is_dynamic(o["settings"])
# two-rate: two prices and the hours
f = flow(make_hass()); run(f.async_step_user())
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "two_rate"}))
assert list(flow_stub.fields(r)) == [*TF.KEYS[1:], "price_incl"], list(flow_stub.fields(r))
r = run(f.async_step_tariff_two_rate({"tariff_price": 0.31, "tariff_offpeak_price": 0.24, "tariff_offpeak_start": "23:00:00",
                                      "tariff_offpeak_end": "07:00", "tariff_offpeak_weekend": True, "price_incl": True}))
st = r["options"]["settings"]
assert r["type"] == "create_entry" and st["tariff"] == "two_rate" and st["tariff_offpeak_price"] == 0.24, st
assert st["tariff_offpeak_start"] == "23:00" and st["tariff_offpeak_end"] == "07:00" and TF.windows(st), st
# without a price sensor a dynamic tariff needs one: the sources step
h = make_hass(); h.states.d.pop("sensor.nordpool"); h.registry.pop("sensor.nordpool")
f = flow(h); run(f.async_step_user())
run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
r = run(f.async_step_tariff_sensor({"price_incl": True}))
assert r["step_id"] == "sources", r

# More settings: sources → (hybrid: its own box) → other heat sources
f = flow(make_hass()); run(f.async_step_user())
run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "MDC07J3E5", "tariff": "dynamic", "advanced": True,
                       "hybrid": True}))
r = run(f.async_step_tariff_sensor({"price_incl": True, "price_forecast": False}))
assert r["step_id"] == "sources", r
srcf = flow_stub.fields(r)
assert "outlet" in srcf and srcf["outlet"][1] == "sensor.panasonic_heat_pump_main_main_outlet_temp"
assert not set(CF.heat_meter.METER_SOURCES) & set(srcf), "the meter's pickers only in its own step"
r = run(f.async_step_sources({"outlet": "sensor.other_outlet"}))
assert r["step_id"] == "hybrid", r
hyf = flow_stub.fields(r)
assert set(CF.HYBRID_STEP) <= set(hyf) and "hybrid" not in hyf, set(CF.HYBRID_STEP) - set(hyf)
r = run(f.async_step_hybrid({"hybrid_source": "pellet_stove", "hybrid_boiler_max_kw": 12, "boiler_active": "binary_sensor.flame"}))
assert r["step_id"] == "other_heat" and list(flow_stub.fields(r)) == ["heat_sources"], r      # More settings: other heat sources
r = run(f.async_step_other_heat({"heat_sources": [{"name": "Stove", "on_entity": "binary_sensor.stove", "kind": "fuel"},
                                                  {"name": "no entity"}]}))
assert r["type"] == "create_entry", r
assert [e["name"] for e in r["options"]["heat_sources"]] == ["Stove"], r["options"]["heat_sources"]
o = r["options"]
assert o["outlet"] == "sensor.other_outlet" and o["settings"]["hp_model"] == "MDC07J3E5" and o["settings"]["price_forecast"] is False
assert o["settings"]["hybrid"] is True and o["settings"]["hybrid_source"] == "pellet_stove" and o["settings"]["hybrid_boiler_max_kw"] == 12
assert "price_incl" in o["settings"] and "markup" in o["settings"] and o["boiler_active"] == "binary_sensor.flame"
assert o["heat_meter"] is False and not set(CF.heat_meter.METER_SOURCES) & set(o)

# the hybrid and the heat meter: each only with its own box on the first screen (not via More settings)
f = flow(make_hass()); run(f.async_step_user())
run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "MDC07J3E5", "tariff": "fixed", "advanced": True}))
r = run(f.async_step_tariff_fixed({"tariff_price": 0.27, "price_incl": True}))
assert r["step_id"] == "sources", r
r = run(f.async_step_sources({}))
assert r["step_id"] == "other_heat", r                           # no hybrid, no heat meter step
r = run(f.async_step_other_heat({}))
assert r["type"] == "create_entry" and r["options"]["settings"]["hybrid"] is False
# heat meter ticked: its step, the three pickers needed, the flow's unit checked; the heat optional
h = make_hass()
h.states.set("sensor.mid_flow", 1.02, {"unit_of_measurement": "m³/h"}); h.states.set("sensor.mid_t_out", 35.2)
h.states.set("sensor.mid_t_in", 30.1); h.states.set("sensor.mid_kwh", 3.1, {"unit_of_measurement": "kWh"})
f = flow(h); run(f.async_step_user())
run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "MDC07J3E5", "tariff": "fixed", "heat_meter": True}))
r = run(f.async_step_tariff_fixed({"tariff_price": 0.27, "price_incl": True}))
assert r["step_id"] == "heat_meter" and list(flow_stub.fields(r)) == CF.heat_meter.METER_SOURCES, r
r = run(f.async_step_heat_meter({"meter_flow": "sensor.mid_flow", "meter_outlet": "sensor.mid_t_out"}))
assert r["step_id"] == "heat_meter" and r["errors"] == {"base": "meter_needed"}, r
r = run(f.async_step_heat_meter({"meter_flow": "sensor.mid_kwh", "meter_outlet": "sensor.mid_t_out", "meter_inlet": "sensor.mid_t_in"}))
assert r["errors"] == {"meter_flow": "meter_flow_unit"}, r
r = run(f.async_step_heat_meter({"meter_flow": "sensor.mid_flow", "meter_outlet": "sensor.mid_t_out", "meter_inlet": "sensor.mid_t_in"}))
o = r["options"]
assert r["type"] == "create_entry" and o["heat_meter"] is True and o["meter_flow"] == "sensor.mid_flow" and "meter_heat" not in o
HM = CF.heat_meter
assert HM.active(o) and not HM.active({**o, "heat_meter": False}) and not HM.active({**o, "meter_inlet": None})
# Reconfigure: unticking the heat meter drops its sources, nothing about it is asked
hass = make_hass(); entry = flow_stub.Entry(dict(o), "e9"); hass.config_entries.entries.append(entry)
f = flow(hass, context={"source": "reconfigure", "entry_id": "e9"})
r = run(f.async_step_reconfigure())
assert flow_stub.fields(r)["heat_meter"][0] is True                # the box shows the entry's choice
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "MDC07J3E5", "tariff": "fixed"}))
r = run(f.async_step_tariff_fixed({"tariff_price": 0.27, "price_incl": True}))
assert r["type"] == "abort" and entry.options["heat_meter"] is False and not set(HM.METER_SOURCES) & set(entry.options), entry.options
print("hybrid and heat meter boxes ok")

# a required source not found (HeishaMon's outdoor sensor): the sources step with the error, not an entry
h = make_hass(with_weather=False); OUT = "sensor.panasonic_heat_pump_main_outside_temp"
h.states.d.pop(OUT); h.registry.pop(OUT)
f = flow(h); run(f.async_step_user())
run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
r = run(f.async_step_tariff_sensor({"price_incl": True}))
assert r["step_id"] == "sources", r
gone = {"weather", "outdoor", "wind", "irradiance", "humidity"}
assert not gone & set(flow_stub.fields(r)), "the sources step asks no weather sources (Open-Meteo only)"
r = run(f.async_step_sources({}))
assert r["step_id"] == "sources" and r["errors"] == {"base": "missing"} and "outdoor_hp" in r["description_placeholders"]["missing"], r
r = run(f.async_step_sources({"outdoor_hp": "sensor.other_outside"}))
assert r["type"] == "create_entry" and r["options"]["outdoor_hp"] == "sensor.other_outside" and not gone & set(r["options"])
# no weather entity needed: a fresh install without one ends without the sources step
f = flow(make_hass(with_weather=False)); run(f.async_step_user())
run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "MDC07J3E5", "tariff": "dynamic"}))
r = run(f.async_step_tariff_sensor({"price_incl": True}))
assert r["type"] == "create_entry" and not gone & set(r["options"]), r
# the entry migration v1 → v2 drops the removed weather sources and keeps everything else
assert CF.WpoConfigFlow.VERSION == C.ENTRY_VERSION == 2
v1 = {"room": "sensor.r", "weather": "weather.knmi", "outdoor": "sensor.knmi_t", "wind": "sensor.w", "irradiance": "sensor.i",
      "humidity": "sensor.h", "elec_power": "sensor.s0", "boiler_active": "binary_sensor.b", "settings": {"x": 1}}
m = C.migrate_options(v1, 1)
assert m == {"room": "sensor.r", "elec_power": "sensor.s0", "boiler_active": "binary_sensor.b", "settings": {"x": 1}}, m
assert C.migrate_options(m, 2) == m and C.migrate_options({}, 1) == {} and "weather" in v1   # the input is not changed
print("inputs (Open-Meteo only) and migration ok")
# a second instance is refused
hass2 = make_hass(); hass2.config_entries.entries.append(flow_stub.Entry({}))
assert run(flow(hass2).async_step_user())["reason"] == "single_instance_allowed"

# ---- Reconfigure: the same questions with the entry's values; data and other options kept
hass = make_hass()
old = {"room": "sensor.old_room", "outlet": "sensor.my_outlet",
       "settings": {**SM.entry_settings({}), "markup": 0.05, "flow_max": 45.0, "price_incl": False}}
entry = flow_stub.Entry(old, "e1"); hass.config_entries.entries.append(entry)
f = flow(hass, context={"source": "reconfigure", "entry_id": "e1"})
r = run(f.async_step_reconfigure())
assert r["step_id"] == "main" and flow_stub.fields(r)["room"][1] == "sensor.old_room", flow_stub.fields(r)["room"]
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
assert r["step_id"] == "tariff_sensor" and flow_stub.fields(r)["price_incl"][0] is False   # an existing install: dynamic
assert flow_stub.fields(r)["price_forecast"][0] is False           # ... and its price forecast stays off
r = run(f.async_step_tariff_sensor({"price_incl": False, "price_forecast": False}))
assert r["step_id"] == "prices" and flow_stub.fields(r)["markup"][0] == 0.05
r = run(f.async_step_prices({"markup": 0.04, "energy_tax": 0.1016, "vat": 21}))
assert r["type"] == "abort" and r["reason"] == "reconfigure_successful", r
new = entry.options
assert new["room"] == "sensor.living_room_temperature" and new["outlet"] == "sensor.my_outlet"
assert new["settings"]["markup"] == 0.04 and new["settings"]["flow_max"] == 45.0, new["settings"]
print("reconfigure ok")

# ---- no Configure screen: every other setting is on the panel's Settings tab
setup_keys = [*CF.MAIN_SETTINGS, *CF.DYNAMIC_SETTINGS, *CF.MARKET_SETTINGS, *CF.PRICE_SETTINGS, *CF.SOURCES_SETTINGS, *CF.HYBRID_SETTINGS,
              *TF.KEYS]
assert sorted(setup_keys) == sorted(C.SETUP_KEYS), set(setup_keys) ^ set(C.SETUP_KEYS)
assert len(C.ENTITY_KEYS) == 13, sorted(C.ENTITY_KEYS)     # the target and its style, no bands or night
assert not hasattr(CF.WpoConfigFlow, "async_get_options_flow")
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
co.learned_load({"p_sun_heat_gain": 0.03472, "p_sun_heat_gain_slow": -0.02872})   # once two values: the same total
assert abs(2 * co.settings["p_sun_heat_gain"] - 0.006) < 1e-9 and "p_sun_heat_gain_slow" not in co.settings
assert co.local_fit.params_set().sun_heat_gain_slow == co.settings["p_sun_heat_gain"]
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
assert "Reconfigure" in C.REPLACED_ENTITIES["markup"] and "panel → Settings" in C.REPLACED_ENTITIES["flow_max"]
assert "panel → Settings → Learned values" in C.REPLACED_ENTITIES["p_heat_loss"]
print("migration ok")

# ---- newcomers (2026.12): a Model HeishaOpt does not steer gets a clear warning (continue anyway, or back); a new
# install ends with a notification; fixed / two-rate default to an all-in price; prices in HA's currency
PN = types.ModuleType("homeassistant.components.persistent_notification"); PN.CREATED = []
PN.async_create = lambda hass, message, title=None, notification_id=None: PN.CREATED.append((title, message, notification_id))
sys.modules["homeassistant.components.persistent_notification"] = PN
sys.modules["homeassistant.components"].persistent_notification = PN
assert MS.level(MS.describe("WH-MDC05J3E5 5 1ph HP")) == "steerable" and MS.level(MS.describe(None)) == "unknown"
assert MS.level(MS.describe("WH-SDC99X9E8 12 3ph HP")) == "unsupported" and MS.level(MS.describe(None, "none")) == "unsupported"
assert "not yet confirmed on a user's own unit" in MS.summary(MS.describe("WH-SDC0509L3E5 9 1 ph HP"))   # L: Steerable, untried
assert "not yet confirmed" not in MS.summary(MS.describe("WH-MDC05J3E5 5 1ph HP"))
# an unsupported Model: the warning, then back to the first screen or on to the tariff
f = flow(make_hass(model="WH-SDC99X9E8 12 3ph HP")); run(f.async_step_user())
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "fixed"}))
assert r["type"] == "menu" and r["step_id"] == "model_check" and r["menu_options"] == ["model_continue", "main"], r
w = r["description_placeholders"]["warning"]
assert "not supported yet" in w and "no plan" in w and "Share heat pump data" in w and "heronimonimo.github.io" in w, w
assert run(f.async_step_main())["step_id"] == "main"                                           # back
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "fixed"}))
r = run(comfort(f, run(f.async_step_model_continue())))
assert r["step_id"] == "tariff_fixed", r                                                        # continue anyway
# no Model reported, or a Supported (shadow only) one: the same step with its own text
f = flow(make_hass(model="unknown")); run(f.async_step_user())
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
assert r["step_id"] == "model_check" and "reports no Model yet" in r["description_placeholders"]["warning"], r
assert "shadow mode only" in CF.model_warning({"model": "WDG07LE5", "supported": True, "steerable": False})
# a Steerable Model: no warning step (above: main → tariff_dynamic)
# fixed / two-rate: "Price already includes tax and VAT" on by default (a contract price is all-in); prices in HA's currency
h = make_hass(); h.config.currency = "GBP"
f = flow(h); run(f.async_step_user())
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "fixed"}))
fx = flow_stub.fields(r)
assert fx["price_incl"][0] is True and fx["tariff_price"][2].config["unit_of_measurement"] == "£/kWh", fx
assert r["description_placeholders"]["currency"] == "£"
r = run(f.async_step_tariff_fixed({"tariff_price": 0.27, "price_incl": False}))
assert r["step_id"] == "prices" and flow_stub.fields(r)["energy_tax"][2].config["unit_of_measurement"] == "£/kWh", r
f = flow(make_hass()); run(f.async_step_user())
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "two_rate"}))
assert flow_stub.fields(r)["price_incl"][0] is True and flow_stub.fields(r)["tariff_price"][2].config["unit_of_measurement"] == "€/kWh"
f = flow(make_hass()); run(f.async_step_user())
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "dynamic"}))
assert flow_stub.fields(r)["price_incl"][0] is False                                          # dynamic: settings.yaml's off
# Reconfigure of a fixed tariff keeps the stored choice
hr = make_hass(); e3 = flow_stub.Entry({"settings": {**SM.entry_settings({}), "tariff": "fixed", "price_incl": False}}, "e3")
hr.config_entries.entries.append(e3)
f = flow(hr, context={"source": "reconfigure", "entry_id": "e3"}); run(f.async_step_reconfigure())
r = run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "fixed"}))
assert flow_stub.fields(r)["price_incl"][0] is False, flow_stub.fields(r)
PN.CREATED.clear()
r = run(f.async_step_tariff_fixed({"tariff_price": 0.3, "price_incl": True}))
assert r["type"] == "abort" and not PN.CREATED                                                  # Reconfigure: no welcome
# a new install: the welcome notification (shadow, nothing sent, the panel, first plan and fit, the First days page)
f = flow(make_hass()); run(f.async_step_user())
run(main(f, {"room": "sensor.living_room_temperature", "hp_model": "auto", "tariff": "fixed"}))
r = run(f.async_step_tariff_fixed({"tariff_price": 0.3, "price_incl": True}))
assert r["type"] == "create_entry" and len(PN.CREATED) == 1, PN.CREATED
title, msg, nid = PN.CREATED[0]
assert "shadow" in title and "sends nothing" in msg and "sidebar" in msg and "first plan" in msg and "every night" in msg
assert "https://heronimonimo.github.io/HeishaOpt/first-days/" in msg and nid == "wp_optimizer_welcome"
assert "no plan" in CF.welcome_text("unsupported")
# the Sources step's "Found" is what is used: the chosen sources and HeishaMon device, not discovery alone
f = flow(make_hass()); run(f.async_step_user())
run(main(f, {"heishamon_device": "dev_hm", "room": "sensor.living_room_temperature", "hp_model": "auto",
                       "tariff": "dynamic", "advanced": True, "hybrid": True}))
r = run(f.async_step_tariff_sensor({"price_incl": True}))
assert "set by you: sensor.living_room_temperature" in r["description_placeholders"]["found"], r["description_placeholders"]
r = run(f.async_step_sources({}))
assert r["step_id"] == "hybrid" and r["description_placeholders"]["docs"] == "https://heronimonimo.github.io/HeishaOpt/hybrid/"
print("newcomer setup ok")

# the Sources step stores only what differs from the automatic choice (#148), and drops what was stored before
OUTLET, HEAT = (f"sensor.panasonic_heat_pump_main_{x}" for x in ("main_outlet_temp", "heat_power_production"))
hass = make_hass()
entry = flow_stub.Entry({"heishamon_device": "dev_hm", "room": "sensor.living_room_temperature", "outlet": OUTLET,
                         "heat_power": HEAT, "settings": {"tariff": "dynamic"}}, "e148")      # pinned by an earlier version
hass.config_entries.entries.append(entry)
f = flow(hass, context={"source": "reconfigure", "entry_id": "e148"}); run(f.async_step_reconfigure())
run(main(f, {"heishamon_device": "dev_hm", "room": "sensor.living_room_temperature", "hp_model": "auto",
                       "tariff": "dynamic", "advanced": True}))
r = run(f.async_step_tariff_sensor({"price": "sensor.nordpool", "price_incl": True}))
assert r["step_id"] == "sources", r
shown = {k: v[1] for k, v in flow_stub.fields(r).items() if k in CF.SOURCE_KEYS and v[1]}
assert shown["outlet"] == OUTLET and shown["heat_power"] == HEAT, shown
r = run(f.async_step_sources({**shown, "heat_power": "sensor.other_heat"}))
r = run(f.async_step_other_heat({}))
assert r["type"] == "abort", r
assert {k: v for k, v in entry.options.items() if k in CF.SOURCE_KEYS} == {
    "room": "sensor.living_room_temperature", "price": "sensor.nordpool", "heat_power": "sensor.other_heat"}, entry.options
# the outlet's entity is renamed: found again, and the chosen heat stays
e = hass.registry.pop(OUTLET); NEW = "sensor.renamed_main_outlet_temp"
hass.states.d[NEW] = hass.states.d.pop(OUTLET); e.entity_id = NEW; hass.registry[NEW] = e
src, _ = CF.resolve(hass, entry.options)
assert src["outlet"] == NEW and src["heat_power"] == "sensor.other_heat", src
print("sources stay automatic ok")

# ---- every field of every form has a label (strings.json = translations/en.json)
S = json.load(open(os.path.join(PKG, "strings.json"), encoding="utf-8"))
assert S == json.load(open(os.path.join(PKG, "translations", "en.json"), encoding="utf-8"))
cs = S["config"]["step"]
assert "options" not in S
assert set(cs["main"]["data"]) == set(fl), set(fl) ^ set(cs["main"]["data"])
assert set(srcf) <= set(cs["sources"]["data"]), set(srcf) - set(cs["sources"]["data"])
assert set(hyf) <= set(cs["hybrid"]["data"]) and set(CF.PRICE_SETTINGS) <= set(cs["prices"]["data"])
assert set(dyn) <= set(cs["tariff_sensor"]["data"]) and set(CF.TARIFF_FIELDS["two_rate"]) <= set(cs["tariff_two_rate"]["data"])
assert set(S["selector"]["tariff"]["options"]) == set(TF.KINDS)
assert set(CF.TARIFF_FIELDS["fixed"]) <= set(cs["tariff_fixed"]["data"])
assert "heishamon_host" in cs["sources"]["data"]
assert "heat_sources" in cs["other_heat"]["data"]
assert "Configure" not in json.dumps(S["issues"], ensure_ascii=False).replace("Reconfigure", "")
for reason in ("reconfigure_successful", "single_instance_allowed"):
    assert reason in S["config"]["abort"]
assert "{model}" in cs["main"]["description"]
assert set(cs["model_check"]["menu_options"]) == {"model_continue", "main"} and "{warning}" in cs["model_check"]["description"]
assert "Tibber" not in cs["tariff_sensor"]["data"]["price"] and "docs/" not in json.dumps(cs)
assert all("Dutch" in cs["prices"]["data_description"][k] for k in CF.PRICE_SETTINGS) and "€" not in json.dumps(cs["prices"])
assert all("{currency}" in cs[k]["description"] for k in ("prices", "tariff_fixed", "tariff_two_rate", "tariff_sensor"))
assert "{docs}" in cs["hybrid"]["description"]
u = S["issues"]["untested_model_on"]
assert "{model}" in u["title"] and "{model}" in u["fix_flow"]["step"]["confirm"]["description"] and "description" not in u
n = S["issues"]["no_safety_net"]
pp = S["issues"]["panaproxy_no_safety_net"]
assert "panaproxy_no_frost_guard" in S["issues"]
assert "at your own risk" in pp["fix_flow"]["step"]["confirm"]["description"]
assert "own risk" in n["fix_flow"]["step"]["confirm"]["description"] and "description" not in n
# every number setting's form field builds as Home Assistant takes it (#14: energy_tax's step 0.0001 failed the
# Price parts step with a bare 400; flow_stub's NumberSelectorConfig checks HA's rule, step >= 0.001 or "any")
for k in CF.NUM_BY_KEY:
    sel = CF.setting_selector(k, "€")
    st = sel.config["step"]
    assert st == "any" or st >= 1e-3, (k, st)
assert CF.setting_selector("energy_tax").config["step"] == "any"
print("config flow tests ok")
