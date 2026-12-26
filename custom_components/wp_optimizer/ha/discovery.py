"""Find the source entities automatically.

Heat pump: the HeishaMon integration (kamaradclimber/heishamon-homeassistant, platform
`aquarea`). Its unique ids end in the HeishaMon topic id (`<entry>-TOP6`); entity ids are either the new
`sensor.panasonic_heat_pump_main_main_outlet_temp` style or the older name-based `sensor.aquarea_outlet_temperature`
style, so both are matched. Without it: a PanaProxy (ha/panaproxy.py). Weather: none; Open-Meteo is the only weather
source (plan/forecast.py). The outdoor temperature history under it is the heat pump's own outdoor sensor (the internal
source `outdoor` = `outdoor_hp`). Price: a sensor with a price list in its attributes (Nord Pool, ENTSO-e, GE-Spot, EPEX
Spot, Energi Data Service, Zonneplan, or `today`), or Octopus Energy's current rate (UK; its rates are on its event
entities). Room: an existing average indoor temperature if there is an obvious one.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from ..config import CFG
from ..const import OPTIONAL_SOURCES, REQUIRED_SOURCES, SRC_OUT_HP, SRC_OUTDOOR
from ..history import heat_meter
from . import panaproxy

HEISHAMON_PLATFORMS = ("aquarea", "heishamon")

# source key: (HeishaMon topic ids, entity-id patterns). Patterns are matched against the
# object id (part after the dot), anchored at the end, so "_total" energy sensors and
# "target" / "pipe" variants do not match.
HP_RULES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "outlet": (("TOP6",), (r"main_outlet_temp", r"outlet_temperature", r"outlet_temp")),
    "inlet": (("TOP5",), (r"main_inlet_temp", r"inlet_temperature", r"inlet_temp")),
    "pump_flow": (("TOP1",), (r"pump_flow",)),
    "heat_power": (("TOP15",), (r"heat_power_production", r"heat_power_produced")),
    "elec_power": (("TOP16",), (r"heat_power_consumption", r"heat_power_consumed")),
    "dhw_power": (("TOP40",), (r"dhw_power_production", r"dhw_power_produced")),
    "compressor_freq": (("TOP8",), (r"compressor_freq", r"compressor_frequency")),
    "outdoor_hp": (("TOP14",), (r"outside_temp", r"outdoor_ambient", r"outdoor_ambient_temperature")),
    "alt_sensor": (("SET25",), ()),
    "water_target_set": (("SET5",), ()),
    "pump_duty_set": (("SET15",), (r"max_pump_duty",)),
    "pump_speed": (("TOP65",), (r"pump_speed",)),
    "heatpump_switch": (("SET1",), (r"heatpump_state",)),
    "room_heater_set": (("SET45",), ()),
    "heater_on": (("TOP60",), (r"internal_heater_state",)),
    "heater_capacity": (("TOP147",), (r"internal_heater_capacity",)),
    "heater_outdoor_set": (("SET46",), ()),
    "high_pressure": (("TOP64",), (r"high_pressure",)),
    "hex_outlet": (("TOP49",), (r"main_hex_outlet_temp",)),
    "discharge_temp": (("TOP50",), (r"discharge_temp",)),
    "inside_pipe": (("TOP51",), (r"inside_pipe_temp",)),
    "eva_outlet": (("TOP53",), (r"eva_outlet_temp",)),
    "expansion_valve": (("TOP142",), (r"expansion_valve",)),
    "ipm_temp": (("TOP55",), (r"ipm_temp",)),
    "fan_speed": (("TOP62",), (r"fan1_motor_speed",)),
    "dhw_installed": (("TOP100",), (r"dhw_installed",)),
    "liquid_type": (("TOP107",), (r"liquid_type",)),
    # the pump flow rate mode: the select SET42 (writable: the owner's switch to max duty) before the sensor TOP106
    "pump_mode": (("SET42", "TOP106"), (r"pump_flowrate_mode",)),
    # shown in the panel's Energy flows only: the external heater, the tank's sterilisation, quiet and powerful mode
    "ext_heater_on": (("TOP61",), (r"external_heater_state",)),
    "sterilization": (("TOP69",), (r"sterilization_state", r"sterilisation_state")),
    "quiet_mode": (("TOP18",), (r"quiet_mode_level", r"quiet_mode")),
    "powerful_mode": (("TOP17",), (r"powerful_mode_time", r"powerful_mode")),
    "anti_freeze": (("TOP109",), (r"anti_freeze_mode", r"anti_freeze")),
    "pad_heater": (("TOP114",), (r"external_pad_heater", r"pad_heater")),
    "outdoor_pipe": (("TOP21",), (r"outside_pipe_temp", r"outdoor_pipe_temperature")),
    "model": (("TOP92",), (r"heat_pump_model",)),
    "error": (("TOP44",), (r"error",)),
    # the hot-water tank (ADR-0012): its temperature, its target (the number SetDHWTemp, SET11, whose state is TOP9;
    # older versions a TOP9 sensor) and the reheat delta
    "tank_temp": (("TOP10",), (r"dhw_temp", r"dhw_temperature")),
    "tank_target": (("SET11", "TOP9"), (r"dhw_target_temp", r"dhw_target_temperature")),
    "tank_delta": (("TOP22",), (r"dhw_heat_delta",)),
    "tank_elec": (("TOP41",), (r"dhw_power_consumption", r"dhw_power_consumed")),
    # read only: what a run is (J: DHW capacity mode, K/L: Smart DHW; ADR-0012 decision 10)
    "tank_run_mode": (("TOP145", "TOP140"), (r"dhw_capacity_mode", r"dhw_capacity", r"smart_dhw")),
    "force_dhw": (("SET10",), (r"force_dhw",)),
    # read only (ADR-0012 stage 4: Plan hot water only when the operating mode includes hot water; never written)
    "operating_mode": (("TOP4", "SET9"), (r"operating_mode_state", r"operating_mode")),
    # "Aquarea Defrost routine" is a switch whose state IS main/Defrosting_State (TOP26) and whose
    # command is SetForceDefrost; older versions exposed the state as a sensor.
    "defrost": (("TOP26", "SET12"), (r"defrosting_state", r"defrost_state", r"defrost_routine")),
    "three_way_valve": (("TOP20",), (r"threeway_valve_state", r"three_way_valve", r"3_way_valve")),
    "heater_hours": (("TOP90",), (r"room_heater_operations_hours", r"electric_heater_operating_time_for_room")),
}
EXCLUDE = re.compile(r"(target|pipe|_total|request|setpoint|_max|_min)")
# entities that a rule must not take although the topic id or the name fits (#103)
HP_NOT = {"operating_mode": re.compile(r"bivalent"), "heater_capacity": re.compile(r"heat_?pump_capacity$")}
# the entity domains each source takes (default: sensor), in the order they are preferred
HP_DOMAINS = {"defrost": ("switch", "sensor", "binary_sensor"), "alt_sensor": ("switch",),
              "water_target_set": ("number",), "pump_duty_set": ("number",),
              "heatpump_switch": ("switch",), "dhw_installed": ("binary_sensor", "sensor"),
              "liquid_type": ("sensor", "select"),
              "ext_heater_on": ("binary_sensor", "sensor"), "sterilization": ("binary_sensor", "sensor", "switch"),
              "quiet_mode": ("select", "sensor"), "powerful_mode": ("select", "sensor"),
              "room_heater_set": ("select",), "heater_on": ("binary_sensor",),
              "heater_outdoor_set": ("number",), "anti_freeze": ("binary_sensor", "sensor", "switch", "select"),
              "pad_heater": ("sensor", "select"), "tank_target": ("number", "sensor"),
              "tank_delta": ("sensor", "number"),
              "tank_run_mode": ("sensor", "select", "binary_sensor", "switch"), "force_dhw": ("switch", "select"),
              "operating_mode": ("select", "sensor"), "pump_mode": ("select", "sensor")}
DOMAIN_FIRST = {"tank_target", "pump_mode"}   # the writable number before a read-only sensor of the same value


@dataclass
class Ent:
    entity_id: str
    platform: str
    unique_id: str
    disabled: bool = False
    attributes: dict | None = None      # current state attributes (for price detection)
    device_class: str | None = None
    config_entry: str = ""              # the integration entry it belongs to (one per HeishaMon)
    device_id: str = ""
    state: str | None = None            # its state now (None: none, e.g. a leftover of a removed device)


def heat_pump_devices(ents: list[Ent]) -> list[str]:
    """The devices the setup can suggest: HeishaMon's, else a PanaProxy's."""
    return heishamon_devices(ents) or panaproxy.device_ids(ents)


def _object_id(eid: str) -> str:
    return eid.split(".", 1)[1] if "." in eid else eid


def heishamon_devices(ents: list[Ent]) -> list[str]:
    """The device ids of HeishaMon entities, the one with the most entities first (the main device)."""
    count: dict[str, int] = {}
    for e in ents:
        if e.platform in HEISHAMON_PLATFORMS and e.device_id:
            count[e.device_id] = count.get(e.device_id, 0) + 1
    return sorted(count, key=lambda d: -count[d])


def _live(e: Ent) -> bool:
    """It has a state now (a leftover of a removed device, or an integration not loaded yet, has none or
    unavailable)."""
    return e.state is not None and e.state != "unavailable"


def find_heat_pump(ents: list[Ent], entries: set[str] | None = None) -> dict[str, tuple[str, bool]]:
    """{source key: (entity_id, disabled)} for every HeishaMon source found. entries: only the HeishaMon integration
    entries given (the HeishaMon device picked in the setup; one entry per HeishaMon), when any entity is in them."""
    hp = [e for e in ents if e.platform in HEISHAMON_PLATFORMS]
    if entries:
        hp = [e for e in hp if e.config_entry in entries] or hp
    out: dict[str, tuple[str, bool]] = {}
    for key, (tops, pats) in HP_RULES.items():
        domain = HP_DOMAINS.get(key, ("sensor",))
        cands = [e for e in hp if e.entity_id.split(".")[0] in domain]
        if key in HP_NOT:
            cands = [e for e in cands if not HP_NOT[key].search(_object_id(e.entity_id))]
        if key in DOMAIN_FIRST:
            cands.sort(key=lambda e: domain.index(e.entity_id.split(".")[0]))
        # every match, in order (its topic id first, then the name patterns); of those, the first that is enabled and
        # has a state wins over a disabled one or a dead leftover (an old HeishaMon device's entities, unavailable
        # since: 19 Dec 2026, an empty Reconfigure field kept picking them). None of them working: the first, as before.
        hits = [e for e in cands for t in tops if e.unique_id.endswith(f"-{t}")]
        for pat in pats:
            rx = re.compile(rf"(^|_){pat}$")
            hits += [e for e in cands if rx.search(_object_id(e.entity_id))
                     and not EXCLUDE.search(_object_id(e.entity_id).replace(pat, ""))]
        hit = min(enumerate(hits), key=lambda ie: (ie[1].disabled, not _live(ie[1]), ie[0]))[1] if hits else None
        if hit:
            out[key] = (hit.entity_id, hit.disabled)
    return out


def find_price(ents: list[Ent]) -> str | None:
    def has_list(e: Ent) -> bool:
        a = e.attributes or {}
        return any(isinstance(a.get(k), list) and a.get(k)
                   for k in ("raw_today", "today", "prices", "forecast", "prices_today",
                                                                      "today_interval_prices", "data"))
    cands = [e for e in ents if e.entity_id.startswith("sensor.") and not e.disabled and has_list(e)]
    pref = [e for e in cands if e.platform in ("nordpool", "entsoe", "ge_spot", "epex_spot", "energidataservice",
                                               "tibber",
                                               "frank_energie", "zonneplan_one")]
    # Octopus Energy (UK): the import meter's current rate; its rates come from its event entities (ha/price_source.py)
    octo = [e for e in ents if not e.disabled
            and re.match(r"^sensor\.octopus_energy_electricity_.+_current_rate$", e.entity_id)
            and "export" not in e.entity_id and not (e.attributes or {}).get("is_export")]
    pick = (pref or octo or cands)
    return pick[0].entity_id if pick else None


def find_room(ents: list[Ent]) -> str | None:
    for pat in (r"average_indoor_temperature$", r"indoor_temperature$", r"(living|woonkamer|zitkamer).*temp"):
        rx = re.compile(pat)
        for e in ents:
            if e.entity_id.startswith("sensor.") and not e.disabled and rx.search(_object_id(e.entity_id)):
                return e.entity_id
    return None


def entities_from_hass(hass) -> list[Ent]:
    """Entity registry entries plus states without a registry entry (e.g. YAML templates)."""
    from homeassistant.helpers import entity_registry as er

    reg = er.async_get(hass)
    out, seen = [], set()
    for e in reg.entities.values():
        st = hass.states.get(e.entity_id)
        out.append(Ent(e.entity_id, e.platform or "", str(e.unique_id or ""), e.disabled_by is not None,
                       dict(st.attributes) if st else None, e.device_class or e.original_device_class,
                       str(getattr(e, "config_entry_id", "") or ""), str(getattr(e, "device_id", "") or ""),
                       str(st.state) if st else None))
        seen.add(e.entity_id)
    for st in hass.states.async_all(["sensor", "weather"]):
        if st.entity_id not in seen:
            out.append(Ent(st.entity_id, "", "", False, dict(st.attributes), st.attributes.get("device_class")))
    return out


def device_entries(hass, device_id: str | None) -> set[str]:
    """The integration entries of a device (the HeishaMon picked in the setup); empty when unknown."""
    if not device_id:
        return set()
    try:
        from homeassistant.helpers import device_registry as dr
        dev = dr.async_get(hass).async_get(device_id)
    except Exception:  # noqa: BLE001 - no device registry (tests)
        return set()
    if not dev:
        return set()
    # HA 2026.12+: a device belongs to one entry; reading config_entries
    one = getattr(dev, "config_entry_id", None)
    if one:                                          # is deprecated there and stops working in 2027.10 (#55)
        return {one}
    return set(getattr(dev, "config_entries", None) or ())   # older HA


TANK_SOURCES = ("tank_temp", "tank_target", "tank_delta", "tank_elec", "tank_run_mode", "force_dhw")
NO_TANK = ("not used: no hot-water tank. HeishaOpt sees a tank only when HeishaMon's DHW installed (TOP100) says "
           "Installed{why}; with a tank on the heat pump, enable that entity in Home Assistant")


TANK_BY_TEMP = "tank"         # the note with a tank known by its temperature only (tank_by_temp)


def installed(state) -> bool:
    """HeishaMon's DHW installed (TOP100) says Installed: the rule for a hot-water tank on the heat pump (owner,
    21 Dec 2026, #39); without a value of it the tank temperature tells (tank_by_temp, owner, 24 Dec 2026)."""
    return state is not None and str(getattr(state, "state",
                                             state)).strip().lower() in ("on", "true", "1", "yes", "installed")


# °C: a tank temperature that can be one (HeishaMon gives -128 for a field the heat pump lacks)
TANK_TEMP_C = tuple(CFG["tank"]["temp_range_c"])


def says(state) -> bool:
    """DHW installed (TOP100) has a value, whatever it is."""
    return state is not None and str(getattr(state, "state",
                                             state)).strip().lower() not in ("", "none", "unknown", "unavailable")


def tank_by_temp(hass, src: dict, notes: dict, st) -> bool:
    """A tank although HeishaMon gives no DHW installed (TOP100; a 9 kW K, #120): the tank temperature is a real one.
    Not when that entity is disabled in Home Assistant: enabling it tells (#39: a tank drawn in a house without one)."""
    if hass is None or says(st) or "is disabled in HA" in notes.get("dhw_installed", ""):
        return False
    t = hass.states.get(src.get("tank_temp") or "")
    try:
        return TANK_TEMP_C[0] <= float(t.state) <= TANK_TEMP_C[1]
    except (AttributeError, TypeError, ValueError):
        return False


def tank_check(hass, src: dict, notes: dict, chosen: set, had: bool = False) -> bool:
    """Whether there is a tank (installed, else tank_by_temp; had: it was one by its temperature before, kept while
    TOP100 says nothing, so a dropped reading does not take the tank away); without one the tank sources discovery found
    are dropped, so they are not filled in again in the setup (#39); the ones the user set stay (and stay unused)."""
    eid = src.get("dhw_installed")
    st = hass.states.get(eid) if eid and hass is not None else None
    if installed(st):
        return True
    if tank_by_temp(hass, src, notes, st) or (had and src.get("tank_temp") and not says(st)):
        notes[TANK_BY_TEMP] = ("HeishaMon gives no DHW installed (TOP100); the tank temperature is a real one, so "
                               "there is a tank")
        return True
    why = (": it says " + str(st.state) if st is not None and str(st.state).lower() not in ("unknown", "unavailable")
           else ": it is not available yet" if eid else ": it is not found or disabled in HA")
    for k in TANK_SOURCES:
        if k in src and k not in chosen:
            del src[k]
        if k not in chosen:
            notes[k] = NO_TANK.format(why=why)
    return False


def resolve(hass, options: dict, had_tank: bool = False) -> tuple[dict[str, str], dict[str, str]]:
    """Configured sources win; empty ones are filled by discovery (HeishaMon's from the device picked in the setup,
    options["heishamon_device"]). Returns (sources, notes)."""
    ents = entities_from_hass(hass)
    found, notes = discover(ents, device_entries(hass, (options or {}).get("heishamon_device")))
    merged = dict(found)
    known = set(REQUIRED_SOURCES + OPTIONAL_SOURCES)
    if heat_meter.active(options):                   # the heat meter's sources only with its box ticked
        known |= set(heat_meter.METER_SOURCES)
    for k, v in (options or {}).items():
        if v and k in known:                         # a source removed in a later version is ignored
            merged[k] = v
            notes[k] = f"set by you: {v}"
    if "connection" not in notes and not any(e.platform in HEISHAMON_PLATFORMS for e in ents) \
            and any(e.entity_id == merged.get("water_target_set") and e.platform == panaproxy.PLATFORM for e in ents):
        # its entities chosen by hand (firmware with other names): shadow too
        notes["connection"] = panaproxy.LINK
    if "connection" not in notes and merged.get("outlet"):      # for the reports: where the readings come from
        plat = next((e.platform for e in ents if e.entity_id == merged["outlet"]), "")
        notes["connection"] = "HeishaMon" if plat in HEISHAMON_PLATFORMS else "other entities, chosen by hand"
    # internal: the outdoor history is always the heat pump's own sensor
    if merged.get(SRC_OUT_HP):
        merged[SRC_OUTDOOR] = merged[SRC_OUT_HP]
    tank_check(hass, merged, notes, {k for k, v in (options or {}).items() if v and k in known}, had_tank)
    return merged, notes


def automatic(hass, options: dict) -> dict[str, str]:
    """What discovery finds on the HeishaMon device picked in the setup, whatever sources were chosen: a source left at
    this value is not stored, so it follows an entity that is renamed or replaced later (#148)."""
    return discover(entities_from_hass(hass), device_entries(hass, (options or {}).get("heishamon_device")))[0]


def discover(ents: list[Ent], entries: set[str] | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """(sources, notes). sources maps config keys to entity ids; notes explain per key. entries: the HeishaMon
    integration entries to take the heat pump's entities from (empty: any)."""
    src: dict[str, str] = {}
    notes: dict[str, str] = {}
    pana = panaproxy.picked(ents, entries) or not any(e.platform in HEISHAMON_PLATFORMS for e in ents)
    hp = panaproxy.find(ents, entries) if pana else find_heat_pump(ents, entries)
    pana = pana and bool(hp)
    link = "PanaProxy" if pana else "HeishaMon"
    if pana:
        notes["connection"] = panaproxy.LINK
    for key in ("outlet", "inlet", "pump_flow", "heat_power", "elec_power", "dhw_power", "compressor_freq",
                "model", "defrost", "three_way_valve", "heater_hours", "outdoor_pipe", "outdoor_hp", "alt_sensor",
                "water_target_set",
                "pump_duty_set", "pump_speed", "pump_mode", "heatpump_switch", "dhw_installed", "liquid_type",
                "ext_heater_on", "sterilization", "quiet_mode", "powerful_mode", "room_heater_set", "heater_on",
                "heater_capacity", "heater_outdoor_set", "high_pressure", "hex_outlet", "discharge_temp", "inside_pipe",
                "eva_outlet", "expansion_valve", "ipm_temp", "fan_speed", "anti_freeze", "pad_heater", "error",
                "tank_temp", "tank_target", "tank_delta", "tank_elec", "tank_run_mode", "force_dhw",
                "operating_mode"):
        if key in hp:
            eid, disabled = hp[key]
            if disabled and key not in REQUIRED_SOURCES:   # an optional source disabled in HA: not used (it would only
                notes[key] = f"{link}: {eid} is disabled in HA: enable it to use it"   # show as unavailable)
                continue
            src[key] = eid
            notes[key] = f"{link}: {eid}" + (" (disabled: enable it in HA)" if disabled else "")
        else:
            notes[key] = f"not found in {link}"
    if "outdoor_hp" in hp:                          # internal: the outdoor history under Open-Meteo's
        src["outdoor"] = hp["outdoor_hp"][0]
    s0 = [e.entity_id for e in ents if e.platform in HEISHAMON_PLATFORMS
          and re.search(r"(^|_)s0(_|$)", _object_id(e.entity_id))
          and not e.disabled]
    if s0:
        notes["s0_meters"] = ("S0 electricity meters found (only for power consumption; set the one that "
                              "measures the heat pump): " + ", ".join(sorted(s0)))
    p = find_price(ents)
    if p:
        src["price"], notes["price"] = p, f"price list found in {p}"
    r = find_room(ents)
    if r:
        src["room"], notes["room"] = r, f"suggested: {r}"
    return src, notes
