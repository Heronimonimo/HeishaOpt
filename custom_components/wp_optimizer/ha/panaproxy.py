"""PanaProxy (IoTLabs; an ESPHome device on the heat pump's CN-CNT connector) as the way to the heat pump instead of
HeishaMon (#95). It reads and writes the same data, but comes into Home Assistant through the ESPHome integration, with
names of its own. Here those names are matched to HeishaOpt's sources; the few values that differ are understood where
they are read (heatpump/live.py: the three-way valve says "DHW Tank").

Steering (owner, 28 Dec 2026) goes through its own number, switch and select entities, the same calls as with HeishaMon
(heatpump/heishamon_link.py). PanaProxy has no rules engine, so no fallback: in direct mode the last water target stays
when Home Assistant stops. So HeishaOpt steers only after the user confirmed that risk once
(heatpump/frequency_report.steering_live), and what needs rules on HeishaMon is not available (NO_RULES).

An entity is known by its name in the firmware, taken from its unique id, never by its entity id (the user's, and
ESPHome gives some of them only the device's name). The unique id is, by Home Assistant's version:
`<mac>-<type>-<object id>[@<sub device>]` or `<mac>/<sub device>/<type>/<name>`."""
from __future__ import annotations

import re

PLATFORM = "esphome"
LINK = "PanaProxy (ESPHome)"           # source_notes["connection"]
NO_RULES = "a PanaProxy has no rules like HeishaMon's"      # why there are none (heatpump/defrost_guard.guard_rules)
_V1 = re.compile(r"^[^/]+?-(?:sensor|binary_sensor|text_sensor|number|select|switch)-(.+?)(?:@\d+)?$")
# an ESPHome device with at least this many of these entities is a PanaProxy (an adopted one may leave some out)
_KNOWN_BY = {"main_inlet_temperature", "main_outlet_temperature", "compressor_frequency", "three_way_valve_state",
             "operation_mode", "heat_request_zone_1", "outside_pipe_temperature"}
_KNOWN_MIN = 3

# source key: (Home Assistant domain, the entity's names, the first that has a value wins). The K and L Series report
# their powers only in the "extra" values (more precise; the plain ones are then unknown).
RULES: dict[str, tuple[str, tuple[str, ...]]] = {
    "outlet": ("sensor", ("main_outlet_temperature",)),
    "inlet": ("sensor", ("main_inlet_temperature",)),
    "pump_flow": ("sensor", ("pump_flow",)),
    "heat_power": ("sensor", ("heat_power_production", "heat_power_production_extra")),
    "elec_power": ("sensor", ("heat_power_consumption", "heat_power_consumption_extra")),
    "dhw_power": ("sensor", ("dhw_power_production", "dhw_power_production_extra")),
    "tank_elec": ("sensor", ("dhw_power_consumption", "dhw_power_consumption_extra")),
    "compressor_freq": ("sensor", ("compressor_frequency",)),
    "outdoor_hp": ("sensor", ("outside_temperature",)),
    "outdoor_pipe": ("sensor", ("outside_pipe_temperature",)),
    "pump_speed": ("sensor", ("pump_speed",)),
    "hex_outlet": ("sensor", ("main_heat_exchanger_outlet_temperature",)),
    "discharge_temp": ("sensor", ("discharge_temperature",)),
    "inside_pipe": ("sensor", ("inside_pipe_temperature",)),
    "eva_outlet": ("sensor", ("eva_outlet_temperature",)),
    "ipm_temp": ("sensor", ("ipm_temperature",)),
    "expansion_valve": ("sensor", ("expansion_valve",)),
    "fan_speed": ("sensor", ("fan1_motor_speed",)),
    "heater_hours": ("sensor", ("room_heater_operations_hours",)),
    "tank_temp": ("sensor", ("dhw_temperature",)),
    "model": ("sensor", ("heat_pump_model",)),
    "error": ("sensor", ("error",)),
    "liquid_type": ("sensor", ("liquid_type",)),
    "three_way_valve": ("sensor", ("three_way_valve_state",)),
    "tank_run_mode": ("sensor", ("dhw_capacity_mode",)),
    "defrost": ("binary_sensor", ("defrosting",)),
    "heater_on": ("binary_sensor", ("internal_heater",)),
    "ext_heater_on": ("binary_sensor", ("external_heater",)),
    "sterilization": ("binary_sensor", ("sterilization",)),
    "dhw_installed": ("binary_sensor", ("dhw_installed",)),
    "anti_freeze": ("binary_sensor", ("anti_freeze_mode",)),
    "quiet_mode": ("select", ("quiet_mode_level",)),
    "powerful_mode": ("select", ("powerful_mode_time",)),
    "pad_heater": ("select", ("external_pad_heater",)),
    "pump_mode": ("select", ("pump_flowrate_mode",)),
    "operating_mode": ("select", ("operation_mode",)),
    "water_target_set": ("number", ("heat_request_zone_1",)),
    "pump_duty_set": ("number", ("max_pump_duty",)),
    "tank_target": ("number", ("dhw_target_temperature",)),
    "tank_delta": ("number", ("dhw_heat_delta",)),
    "heater_outdoor_set": ("number", ("heater_on_outdoor_temp",)),
    "heatpump_switch": ("switch", ("state",)),
    "alt_sensor": ("switch", ("alt_external_sensor",)),
    "force_dhw": ("switch", ("force_dhw",)),
}
# not matched, their values mean something else than HeishaMon's: high_pressure (bar, not kPa), heater_capacity ("9 kW"
# as a text), room_heater_set (a switch, not blocked / free)

# the entities HeishaMonLink.entity() looks up next to the water target, by the end of their HeishaMon name
EXTRA: dict[str, tuple[str, str]] = {
    "heat_delta": ("number", "floor_heat_delta"),
    "heating_mode": ("sensor", "heating_mode"),
    "z1_sensor_settings": ("sensor", "sensor_settings_zone_1"),
    "buffer_installed": ("switch", "buffer_installed"),
    "buffer_tank_delta": ("number", "buffer_delta"),
    "z1_heat_curve_target_high_temp": ("number", "heat_target_high_zone_1"),
    "z1_heat_curve_target_low_temp": ("number", "heat_target_low_zone_1"),
    "z1_heat_curve_outside_high_temp": ("number", "heat_outside_high_zone_1"),
    "z1_heat_curve_outside_low_temp": ("number", "heat_outside_low_zone_1"),
}


def name_of(unique_id: str) -> str | None:
    """The entity's name in the firmware ("main_outlet_temperature") from its unique id; None: not ESPHome's form."""
    if unique_id.count("/") >= 3:
        name = unique_id.split("/", 3)[3]
    else:
        m = _V1.match(unique_id)
        if m is None:
            return None
        name = m.group(1)
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def entities(ents: list, entries: set[str] | None = None) -> dict[tuple[str, str], object]:
    """{(domain, name): entity} of the PanaProxy among the entities: the ESPHome entry in entries (the device picked in
    the setup), else the one with the most known entities; empty without one."""
    by_entry: dict[str, dict] = {}
    for e in ents:
        if e.platform != PLATFORM:
            continue
        name = name_of(e.unique_id)
        if name:
            by_entry.setdefault(e.config_entry, {})[(e.entity_id.split(".")[0], name)] = e
    score = {k: len(_KNOWN_BY & {n for _d, n in v}) for k, v in by_entry.items()}
    found = [k for k, n in score.items() if n >= _KNOWN_MIN]
    picked = [k for k in found if k in (entries or ())]
    best = max(picked or found, key=lambda k: score[k], default=None)
    return by_entry[best] if best is not None else {}


def picked(ents: list, entries: set[str] | None) -> bool:
    """The device picked in the setup is a PanaProxy."""
    mine = [e for e in ents if e.config_entry in (entries or ())]
    return bool(entities(mine, entries))


def _has_value(e) -> bool:
    return not e.disabled and e.state is not None and str(e.state).lower() not in ("unknown", "unavailable", "")


def find(ents: list, entries: set[str] | None = None) -> dict[str, tuple[str, bool]]:
    """{source key: (entity id, disabled)}, as discovery.find_heat_pump for HeishaMon."""
    have, out = entities(ents, entries), {}
    for key, (domain, names) in RULES.items():
        hits = [have[(domain, n)] for n in names if (domain, n) in have]
        if hits:
            e = next((h for h in hits if _has_value(h)), next((h for h in hits if not h.disabled), hits[0]))
            out[key] = (e.entity_id, e.disabled)
    return out


def extra(ents: list, entries: set[str] | None = None) -> dict[str, str]:
    """{the end of the HeishaMon name: entity id} for EXTRA."""
    have = entities(ents, entries)
    return {k: have[v].entity_id for k, v in EXTRA.items() if v in have and not have[v].disabled}


def device_ids(ents: list) -> list[str]:
    """The device ids of the PanaProxy, the one with the most entities first (its sub device "Heatpump")."""
    count: dict[str, int] = {}
    for e in entities(ents).values():
        if e.device_id:
            count[e.device_id] = count.get(e.device_id, 0) + 1
    return sorted(count, key=lambda d: -count[d])
