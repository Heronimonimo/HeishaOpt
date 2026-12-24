"""Auto-discovery of HeishaMon, price and room entities; weather services (KNMI, Buienradar, a weather entity) are
not picked: Open-Meteo is the only weather source since 2026.12."""
import importlib, os, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
D = importlib.import_module("wpo.ha.discovery")
E = D.Ent

common = [
    E("weather.knmi_home", "knmi", "knmi-w"), E("weather.forecast_home", "met", "met-w"),
    E("sensor.knmi_home_temperatuur", "knmi", "k1"), E("sensor.knmi_home_windsnelheid", "knmi", "k2"),
    E("sensor.knmi_home_zonnestraling", "knmi", "k3", disabled=True),
    E("sensor.buienradar_humidity", "buienradar", "b1"),
    E("sensor.knmi_luchtvochtigheid", "knmi", "k4", disabled=True),     # disabled KNMI: Buienradar must win
    E("sensor.nordpool_kwh_nl_eur_3_10_021", "nordpool", "np", attributes={"raw_today": [{"start": "x", "value": 1}]}),
    E("sensor.electricity_price_b5", "template", "t1", attributes={}),
    E("sensor.average_indoor_temperature", "min_max", "mm"),
]
# older name-based ids (as in the Node-RED flow)
old = [E(f"sensor.aquarea_{n}", "aquarea", f"abc-{u}") for n, u in [
    ("outlet_temperature", "x1"), ("outlet_target_temperature", "x2"), ("inlet_temperature", "x3"),
    ("compressor_frequency", "x4"), ("heat_power_produced", "x5"), ("heat_power_produced_total", "x5_integration"),
    ("heat_power_consumed", "x6"), ("dhw_power_produced", "x7"), ("outdoor_ambient", "x8"),
    ("outdoor_pipe_temperature", "x9"), ("defrost_state", "x10"), ("heat_pump_model", "x11")]]
# newer key-based ids with topic unique ids
new = [E(f"sensor.panasonic_heat_pump_main_{n}", "aquarea", f"entry-{t}") for n, t in [
    ("main_outlet_temp", "TOP6"), ("z1_water_target_temp", "TOP42"), ("compressor_freq", "TOP8"),
    ("heat_power_production", "TOP15"), ("heat_power_consumption", "TOP16"), ("dhw_power_production", "TOP40"),
    ("outside_temp", "TOP14"), ("outside_pipe_temp", "TOP21"), ("defrosting_state", "TOP26"), ("heat_pump_model", "TOP92")]]

for name, hp, want in [
    ("old ids", old, {"outlet": "sensor.aquarea_outlet_temperature", "heat_power": "sensor.aquarea_heat_power_produced",
                      "elec_power": "sensor.aquarea_heat_power_consumed", "dhw_power": "sensor.aquarea_dhw_power_produced",
                      "compressor_freq": "sensor.aquarea_compressor_frequency", "defrost": "sensor.aquarea_defrost_state",
                      "model": "sensor.aquarea_heat_pump_model"}),
    ("new ids", new, {"outlet": "sensor.panasonic_heat_pump_main_main_outlet_temp",
                      "heat_power": "sensor.panasonic_heat_pump_main_heat_power_production",
                      "elec_power": "sensor.panasonic_heat_pump_main_heat_power_consumption",
                      "compressor_freq": "sensor.panasonic_heat_pump_main_compressor_freq",
                      "defrost": "sensor.panasonic_heat_pump_main_defrosting_state",
                      "model": "sensor.panasonic_heat_pump_main_heat_pump_model"}),
]:
    src, notes = D.discover(common + hp)
    for k, v in want.items():
        assert src.get(k) == v, (name, k, src.get(k))
    assert not {"weather", "wind", "irradiance", "humidity"} & (set(src) | set(notes)), "no weather service is picked"
    assert src.get("outdoor") == src.get("outdoor_hp") and src["outdoor"], "outdoor history: the heat pump's own sensor"
    assert src["price"] == "sensor.nordpool_kwh_nl_eur_3_10_021" and src["room"] == "sensor.average_indoor_temperature"
    print(f"{name}: {len(src)} sources found")
    for k in sorted(notes):
        print(f"   {k:16s} {notes[k]}")

# the outdoor history is always the heat pump's own sensor, even with a KNMI temperature sensor present
src, _ = D.discover(common + new)
assert src["outdoor"] == src["outdoor_hp"] == "sensor.panasonic_heat_pump_main_outside_temp"
# current integration: defrost state is the "Defrost routine" switch (SET12 = main/Defrosting_State)
cur = [E("switch.aquarea_defrost_routine", "aquarea", "entry-SET12"), E("switch.aquarea_main_power", "aquarea", "entry-SET1"),
       E("sensor.aquarea_3_way_valve", "aquarea", "entry-TOP20"),
       E("sensor.aquarea_electric_heater_operating_time_for_room", "aquarea", "entry-TOP90"),
       E("sensor.aquarea_defrost_temperature", "aquarea", "entry-TOP52")]
src, notes = D.discover(common + cur)
assert src["defrost"] == "switch.aquarea_defrost_routine", src.get("defrost")
assert src["three_way_valve"] == "sensor.aquarea_3_way_valve" and "force_defrost" not in src
assert src["heater_hours"] == "sensor.aquarea_electric_heater_operating_time_for_room"
print("current ids:", src["defrost"], "|", src["three_way_valve"], "|", src["heater_hours"])
# a dead leftover (an old HeishaMon device, unavailable) and a working entity for the same topic: the working one wins;
# an optional source disabled in HA is not used (only a note); with none working, the first as before (19 Dec 2026)
hp2 = [E("sensor.aquarea_heatpump_3_weg_klep", "aquarea", "old-TOP20", state="unavailable"),
       E("sensor.panasonic_heat_pump_main_threeway_valve_state", "aquarea", "new-TOP20", state="off"),
       E("binary_sensor.panasonic_heat_pump_main_dhw_installed", "aquarea", "new-TOP100", disabled=True),
       E("sensor.panasonic_heat_pump_main_main_outlet_temp", "aquarea", "new-TOP6", state="unavailable")]
src2, notes2 = D.discover(hp2)
assert src2.get("three_way_valve") == "sensor.panasonic_heat_pump_main_threeway_valve_state", src2
assert "dhw_installed" not in src2 and "disabled in HA" in notes2["dhw_installed"], notes2.get("dhw_installed")
assert src2.get("outlet") == "sensor.panasonic_heat_pump_main_main_outlet_temp", src2      # none working: still picked

# the bivalent operating mode and the heat pump's own capacity are other values, whatever their topic id (#103)
hp3 = [E("sensor.panasonic_heat_pump_main_bivalent_operating_mode", "aquarea", "e-TOP4"),
       E("sensor.panasonic_heat_pump_main_heat_pump_capacity", "aquarea", "e-TOP147")]
src3, _ = D.discover(hp3)
assert "operating_mode" not in src3 and "heater_capacity" not in src3, src3
src3, _ = D.discover(hp3 + [E("select.panasonic_heat_pump_main_operating_mode_state", "aquarea", "e-SET9"),
                            E("sensor.panasonic_heat_pump_main_internal_heater_capacity", "aquarea", "f-TOP147")])
assert src3["operating_mode"] == "select.panasonic_heat_pump_main_operating_mode_state", src3
assert src3["heater_capacity"] == "sensor.panasonic_heat_pump_main_internal_heater_capacity", src3

# the HeishaMon device's entries (#55): config_entry_id on HA 2026.12+, without touching the deprecated config_entries
class _NewDev:
    config_entry_id = "e1"
    @property
    def config_entries(self):
        raise AssertionError("deprecated DeviceEntry.config_entries read (#55)")
class _OldDev:
    config_entries = {"e1", "e2"}
for dev, want in ((_NewDev(), {"e1"}), (_OldDev(), {"e1", "e2"}), (None, set())):
    reg = types.SimpleNamespace(async_get=lambda _id, d=dev: d)
    dr = types.ModuleType("homeassistant.helpers.device_registry"); dr.async_get = lambda _hass, r=reg: r
    saved = {k: sys.modules.get(k) for k in ("homeassistant", "homeassistant.helpers", "homeassistant.helpers.device_registry")}
    ha = sys.modules.get("homeassistant") or types.ModuleType("homeassistant"); ha.__path__ = getattr(ha, "__path__", [])
    hh = sys.modules.get("homeassistant.helpers") or types.ModuleType("homeassistant.helpers"); hh.__path__ = getattr(hh, "__path__", [])
    hh.device_registry = dr
    sys.modules.update({"homeassistant": ha, "homeassistant.helpers": hh, "homeassistant.helpers.device_registry": dr})
    try:
        assert D.device_entries(object(), "dev1") == want, (dev, want)
    finally:
        for k, v in saved.items():
            if v is None: sys.modules.pop(k, None)
            else: sys.modules[k] = v
assert D.device_entries(object(), None) == set()

# a tank only when HeishaMon's DHW installed (TOP100) says Installed (owner, 21 Dec 2026, #39): otherwise the tank
# sources discovery found are dropped (not filled in again in the setup), the ones the user set stay
class _St:
    def __init__(self, s): self.state = s
class _Hass:
    def __init__(self, states): self.states = types.SimpleNamespace(get=lambda e: states.get(e))
found = {"dhw_installed": "sensor.hm_dhw_installed", "tank_temp": "sensor.hm_dhw_temp", "tank_run_mode": "sensor.hm_smart",
         "three_way_valve": "sensor.hm_valve", "operating_mode": "select.hm_mode"}
for state, tank in (("Installed", True), ("on", True), ("Not installed", False), ("off", False), ("unknown", False),
                    (None, False)):
    src, notes = dict(found), {}
    hass = _Hass({} if state is None else {"sensor.hm_dhw_installed": _St(state)})
    assert D.tank_check(hass, src, notes, set()) is tank, state
    assert ("tank_temp" in src) is tank and ("tank_run_mode" in src) is tank, (state, src)
    assert src["three_way_valve"] and src["operating_mode"], src            # hot-water runs stay visible to the fit
    if not tank:
        assert "enable that entity in Home Assistant" in notes["tank_temp"], notes
src, notes = {k: v for k, v in found.items() if k != "dhw_installed"}, {}                    # TOP100 disabled / missing
assert not D.tank_check(_Hass({}), src, notes, set()) and "not found or disabled" in notes["tank_run_mode"]
src, notes = dict(found), {}                                                                   # set by the user: kept
assert not D.tank_check(_Hass({}), src, notes, {"tank_temp"}) and src["tank_temp"] and "tank_temp" not in notes
assert D.installed(_St("Installed")) and not D.installed(_St("Not installed")) and not D.installed(None)
# no value of TOP100 (#120, a 9 kW K): a real tank temperature tells; not with the entity disabled in HA (#39)
T_ = "sensor.hm_dhw_temp"
gone = {k: v for k, v in found.items() if k != "dhw_installed"}
for src0, states, note, had, tank in (
        (gone, {T_: _St("46.0")}, "not found in HeishaMon", False, True),
        (found, {T_: _St("46.0"), "sensor.hm_dhw_installed": _St("unknown")}, "HeishaMon: x", False, True),
        (found, {T_: _St("46.0"), "sensor.hm_dhw_installed": _St("Not installed")}, "HeishaMon: x", True, False),
        (gone, {T_: _St("46.0")}, "HeishaMon: x is disabled in HA: enable it to use it", False, False),
        (gone, {T_: _St("-128")}, "not found in HeishaMon", False, False), (gone, {T_: _St("unknown")}, "", False, False),
        (gone, {T_: _St("unavailable")}, "not found in HeishaMon", True, True)):        # it was one: a dropped reading
    src, notes = dict(src0), {"dhw_installed": note}
    assert D.tank_check(_Hass(states), src, notes, set(), had) is tank and ("tank_temp" in src) is tank, (states, note, had)
    assert (D.TANK_BY_TEMP in notes) is tank, notes
print("discovery tests ok")
