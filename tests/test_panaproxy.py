"""A PanaProxy instead of HeishaMon (#95; ha/panaproxy.py): its ESPHome entities matched by their firmware names (both
unique id forms), whatever their entity ids; the entities with a value; hot water by its valve's "DHW Tank"; it steers
only after its risk is confirmed, and nothing that needs rules on HeishaMon. The states are an owner's list (#95, a K all-in-one), under other entity ids."""
import asyncio, os, sys, time, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.dirname(HERE)]
import importlib
import test_coordinator_smoke as T  # noqa: E402  (stand-in HA, the package as "wpo")
D = importlib.import_module("wpo.ha.discovery")
P = importlib.import_module("wpo.ha.panaproxy")

NAMES = """sensor|Pump Flow|30.2|L/min
sensor|Main Inlet Temperature|25.75|°C
sensor|Main Outlet Temperature|27.25|°C
sensor|Main Target Temperature|26.0|°C
sensor|Compressor Frequency|20.0|Hz
sensor|Outside Temperature|4.0|°C
sensor|Outside Pipe Temperature|1.0|°C
sensor|Heat Power Production|unknown|W
sensor|Heat Power Production Extra|3142.0|W
sensor|Heat Power Consumption|unknown|W
sensor|Heat Power Consumption Extra|439.0|W
sensor|DHW Power Production|unknown|W
sensor|DHW Power Production Extra|0.0|W
sensor|DHW Temperature|41.0|°C
sensor|High Pressure|17.65|bar
sensor|Internal Heater Capacity|9 kW|
sensor|Three-way Valve State|Room|
sensor|Heat Pump Model|unknown|
sensor|Heating Mode|Comp. Curve|
sensor|Sensor Settings Zone 1|Water Temperature|
sensor|DHW Capacity Mode|Standard|
sensor|Liquid Type|Water|
sensor|Error|OK|
binary_sensor|Defrosting|off|
binary_sensor|Internal Heater|off|
binary_sensor|DHW Installed|on|
select|Operation Mode|Heat|
select|Pump Flowrate Mode|DeltaT|
number|Heat Request Zone 1|0.0|°C
number|Heat Request Zone 2|0.0|°C
number|Heat Target High Zone 1|29.0|°C
number|Heat Target Low Zone 1|22.0|°C
number|Heat Outside High Zone 1|15.0|°C
number|Heat Outside Low Zone 1|-10.0|°C
number|DHW Target Temperature|45.0|°C
number|DHW Heat Delta|-2.0|°C
number|Floor Heat Delta|2.0|°C
number|Buffer Delta|8.0|°C
number|Max Pump Duty|150.0|
switch|Buffer Installed|off|
switch|State|on|
switch|Force DHW|off|
switch|Alt External Sensor|off|"""


def pana(form=3, entry="esp1"):
    out = []
    for i, line in enumerate(NAMES.splitlines()):
        dom, name, state, unit = line.split("|")
        typ = "text_sensor" if name in ("Three-way Valve State", "Error") else dom
        uid = f"aabbccddeeff/7/{typ}/{name}" if form == 3 else f"aabbccddeeff-{typ}-{name.lower().replace(' ', '_')}@7"
        out.append(D.Ent(f"{dom}.cellar_thing_{i}", "esphome", uid, attributes={"unit_of_measurement": unit} if unit else {},
                         config_entry=entry, device_id="dev_hp", state=state))
    return out


def eid(ents, name):
    return next(e.entity_id for e in ents if e.config_entry == "esp1" and P.name_of(e.unique_id) == name)


other = [D.Ent("sensor.garden_temperature", "esphome", "112233445566-sensor-temperature", config_entry="esp0", device_id="g", state="4"),
         D.Ent("switch.plug", "esphome", "112233445566/0/switch/State", config_entry="esp0", device_id="g", state="on")]
heisha = [D.Ent("sensor.panasonic_heat_pump_main_main_outlet_temp", "aquarea", "x-TOP6", config_entry="hm", device_id="dev_hm", state="30")]

for form in (1, 3):
    ents = other + pana(form)
    src, notes = D.discover(ents)
    want = {"outlet": "main_outlet_temperature", "inlet": "main_inlet_temperature", "outdoor_hp": "outside_temperature",
            "compressor_freq": "compressor_frequency", "three_way_valve": "three_way_valve_state", "defrost": "defrosting",
            "heat_power": "heat_power_production_extra", "elec_power": "heat_power_consumption_extra",   # the plain ones are unknown
            "water_target_set": "heat_request_zone_1", "tank_target": "dhw_target_temperature", "heatpump_switch": "state",
            "operating_mode": "operation_mode", "dhw_installed": "dhw_installed", "pump_duty_set": "max_pump_duty"}
    for key, name in want.items():
        assert src.get(key) == eid(ents, name), (form, key, src.get(key))
    assert notes["connection"] == P.LINK and notes["outlet"].startswith("PanaProxy: ")
    assert not {"high_pressure", "heater_capacity", "room_heater_set"} & set(src)      # other units or meanings
    x = P.extra(ents)
    assert x["heating_mode"] == eid(ents, "heating_mode") and x["buffer_tank_delta"] == eid(ents, "buffer_delta")
    assert x["z1_heat_curve_target_high_temp"] == eid(ents, "heat_target_high_zone_1")
    assert D.heat_pump_devices(ents) == ["dev_hp"]
# other ESPHome devices alone are no PanaProxy
src, notes = D.discover(other)
assert "outlet" not in src and "connection" not in notes and D.heat_pump_devices(other) == []
# HeishaMon next to it: HeishaMon, unless the PanaProxy is the device picked in the setup
both = other + pana() + heisha
src, notes = D.discover(both)
assert src["outlet"] == heisha[0].entity_id and "connection" not in notes and D.heat_pump_devices(both) == ["dev_hm"]
src, notes = D.discover(both, {"esp1"})
assert src["outlet"] == eid(both, "main_outlet_temperature") and notes["connection"] == P.LINK
assert D.discover(both, {"hm"})[0]["outlet"] == heisha[0].entity_id
assert P.device_ids(other + heisha) == [] and P.device_ids(both) == ["dev_hp"]      # the setup offers ESPHome devices only then
# a HeishaMon home: the same sources with and without the other ESPHome devices
assert D.discover(heisha + other)[0] == D.discover(heisha)[0]
# firmware with names of its own, the entities chosen by hand: known as a PanaProxy too; with HeishaMon not
own = [D.Ent("number.my_target", "esphome", "aabb/0/number/My Target", config_entry="e", device_id="d", state="30")]
hass0, _c = T.setup(T.fc)
keep = D.entities_from_hass
for more, link in (([], P.LINK), (heisha, "HeishaMon")):
    D.entities_from_hass = lambda h, more=more: own + more
    assert D.resolve(hass0, {"water_target_set": "number.my_target"})[1].get("connection") == link
D.entities_from_hass = keep
print("the PanaProxy's entities found by their names ok")


async def main():
    hass, c = T.setup(T.fc)
    ents = pana()
    fr = c.frequency_report
    fr._support_cache = None
    entry_for = importlib.import_module("wpo.models.catalogue").entry_for
    code = next(k for k in ("MDC05J3E5", "WDG07LE5") if (entry_for(k) or {}).get("state") == "steerable")
    c.local_fit.model_code, c.settings["hp_model"] = code, code
    c.settings["mode"] = "on"
    assert fr.steering_support()["state"] == "steerable" and fr.steering_live()          # HeishaMon: steers
    for e in ents:
        hass.states.set(e.entity_id, e.state, e.attributes)
    reg = {e.entity_id: e for e in ents}
    CO = importlib.import_module("wpo.coordinator")
    orig, D.entities_from_hass, CO.entities_from_hass = D.entities_from_hass, (lambda h: list(reg.values())), (lambda h: list(reg.values()))
    try:
        c.entry.options = {k: v for k, v in (c.entry.options or {}).items() if k in ("room", "price")}
        c.refresh_sources()
    finally:
        D.entities_from_hass = CO.entities_from_hass = orig
    assert c.panaproxy and c.sources["outlet"] == eid(ents, "main_outlet_temperature")
    st = fr.steering_support()
    assert st["state"] == "steerable" and st["link"] == "panaproxy", st
    ir = sys.modules["homeassistant.helpers.issue_registry"]
    issues, old_ir = {}, (ir.async_create_issue, ir.async_delete_issue)
    ir.async_create_issue = lambda h, d, i, **kw: issues.__setitem__(i, kw)
    ir.async_delete_issue = lambda h, d, i: issues.pop(i, None)
    # mode on chosen before: shadow until the risk is confirmed
    class Entity:
        _unrecorded_attributes = frozenset()
    for name, kw in (("helpers.device_registry", {"DeviceInfo": dict}), ("helpers.entity", {"Entity": Entity}),
                     ("helpers.restore_state", {"RestoreEntity": type("RestoreEntity", (), {})}),
                     ("components.select", {"SelectEntity": type("SelectEntity", (Entity,), {})}),
                     ("components.sensor", {"SensorEntity": type("SensorEntity", (Entity,), {}),
                                            "SensorStateClass": types.SimpleNamespace(MEASUREMENT="measurement")}),
                     ("const", {"EntityCategory": types.SimpleNamespace(DIAGNOSTIC="diagnostic", CONFIG="config")})):
        mod = sys.modules.setdefault("homeassistant." + name, types.ModuleType("homeassistant." + name))
        mod.__dict__.update(kw)
    SEL = importlib.import_module("wpo.select")
    SE = importlib.import_module("wpo.sensor")
    assert not fr.steering_live() and issues["panaproxy_no_safety_net"]["is_fixable"]
    assert SE._control_state(c) == "shadow (confirm the notice under Repairs)"
    sel = object.__new__(SEL.WpoSelect)
    sel.key, sel.coordinator, sel._attr_options = "mode", c, ["off", "shadow", "on"]
    assert sel.current_option == "shadow" and "on" in sel.options and fr.support_panel()["risk_open"]
    # the three reports name it
    DG, FR, MR = (importlib.import_module("wpo." + m) for m in ("diagnostics", "heatpump.frequency_report", "ha.model_report"))
    assert c.connection() == "PanaProxy" and DG.diagnostics(c, c.entry)["connection"] == "PanaProxy"
    assert '\nconnection: "PanaProxy"\n' in MR.model_report(c)["yaml"]
    fr._freq_report = {"hours": 100, "bins": []}
    fr._freq_report_at = 1e18
    assert '\nconnection: "PanaProxy"\n' in fr.support_panel()["text"]
    UR = importlib.import_module("tools.modelbuild.user_reports")                      # our tool that reads them
    got = UR.from_issue({"number": 1, "labels": [], "body": "```yaml\n" + MR.model_report(c)["yaml"] + "```"})
    assert got["connection"] == "PanaProxy", got
    # a Heat pump report: found beside the frequency limits, in either order; without the accuracy part: none
    m, f = "```yaml\n" + MR.model_report(c)["yaml"] + "```", fr.support_panel()["text"]
    for body in ("### Report\n\n" + m + "\n\n" + f, f + "\n\n" + m):
        assert UR.from_issue({"number": 1, "labels": [{"name": "accepted"}], "body": body}) == {**got, "accepted": True}, body
    assert UR.from_issue({"number": 1, "labels": [], "body": f}) is None
    # the lookups by HeishaMon's names
    assert c.heishamon.entity("heat_delta") == eid(ents, "floor_heat_delta")
    assert c.live._zone1_mode() == "curve" and c.heishamon.buffer_seen == "ok"
    # hot water by its valve's own word
    valve = c.sources["three_way_valve"]
    for state, tank in (("Room", False), ("DHW Tank", True)):
        hass.states.set(valve, state)
        c.live._measure()
        assert c.live.dhw_now is tank, state
    hass.states.set(valve, "Room")
    # what needs rules on HeishaMon is not there, and says why
    c.settings["frost_valve_guard"] = c.settings["control_dhw_only"] = True
    assert c.defrost_guard.guard_rules() == c.defrost_guard.guard_rules(guard=True) == (None, P.NO_RULES)
    assert (await c.rules.check("test"))["status"] == "unavailable" and c.rules.mode_why == P.NO_RULES
    assert issues["heishamon_rules_frost"]["translation_placeholders"]["reason"] == P.NO_RULES
    c.settings["frost_valve_guard"] = False
    await c.rules.check("test")
    assert "heishamon_rules_frost" not in issues and "no_safety_net" not in issues
    # the risk not confirmed: planned and shown, nothing sent
    hass.services.calls.clear()
    c.live.update_target()
    await c.planner.async_replan()
    c.live.update_target()
    await asyncio.sleep(0)
    writes = [x for x in hass.services.calls if x[2].get("entity_id") in reg]
    assert c.planner.plan and c.planner.plan.ok and writes == [], (c.plan_message, writes)
    print("PanaProxy: plans, nothing sent ok")

    # confirmed (repairs.py): stored, and it steers
    c.local_fit.model_code, fr._support_cache = code, None
    fr.acknowledge_risk()
    assert fr.steering_live(), (fr.risk_open(), fr.steering_support(), c.settings["mode"])
    assert "panaproxy_no_safety_net" not in issues, issues
    assert c._stored()["pana_ack"] is True
    assert not fr.support_panel()["risk_open"] and sel.current_option == "on"
    fr.acknowledge_untested(code)
    tgt, now = c.sources["water_target_set"], [time.time()]

    def writes_of():
        return [x for x in hass.services.calls if x[2].get("entity_id") == tgt]
    step = c.planner.current_step()

    async def tick():
        hass.services.calls.clear()
        c.live._control(now[0], step)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    c.steer.target_now, c._started = 33.0, now[0] - 1e5
    mode_id = c.heishamon.entity("heating_mode", "sensor")
    # its curve mode: no water target
    await tick()
    assert c.live.zone1 == "curve" and not writes_of() and "not_direct_mode" in issues
    # direct mode, but the number still has the curve shift's range: nothing Home Assistant would refuse
    hass.states.set(mode_id, "Direct")
    hass.states.set(tgt, "0.0", {"min": -5, "max": 5})
    await tick()
    assert c.live.zone1 == "range" and not writes_of() and "panaproxy_restart" in issues and "not_direct_mode" not in issues
    assert SE._control_state(c) == "waiting (restart the PanaProxy)"
    assert c.hot_water.park_unavailable(True)
    # restarted: the water target goes to its own number
    hass.states.set(tgt, "28.0", {"min": 20, "max": 65})
    await tick()
    assert [x[:2] + (x[2]["value"],) for x in writes_of()] == [("number", "set_value", 33.0)], hass.services.calls
    assert "panaproxy_restart" not in issues
    # the other controls, each to its own entity
    for item, val, name, want in (("hp", False, "state", ("switch", "turn_off")), ("force", True, "force_dhw", ("switch", "turn_on")),
                                  ("pump", 90, "max_pump_duty", ("number", "set_value")),
                                  ("tank", 48.0, "dhw_target_temperature", ("number", "set_value"))):
        call = c.heishamon.command(item, val)
        assert call[:2] == want and call[2]["entity_id"] == eid(ents, name), (item, call)
    # no fallback rules: no heartbeat, and the heat pump switched on by someone counts as theirs
    CT = importlib.import_module("wpo.heatpump.controller")
    for rules, beats in ((True, 1), (False, 0)):
        k, cs = CT.Controller(), CT.ControlSettings(rules=rules, items=("target",))
        k._target_seen, k.sent["target"], k._first_check = (33.0, 0.0), (0.0, 33.0), 0.0
        assert len(k.decide(1e5, CT.Want(target=33.0), CT.Now(target=33.0), cs, dry=False)) == beats, rules
        assert k._fallback_like(1e5, "hp", True, cs) is rules
    # HeishaMon instead: the confirmation does not matter there
    c.panaproxy, fr.pana_ack, fr._support_cache = None, False, None
    assert fr.steering_live() and not fr.risk_open()
    ir.async_create_issue, ir.async_delete_issue = old_ir
    print("PanaProxy: steers after the confirmation ok")


asyncio.run(main())
