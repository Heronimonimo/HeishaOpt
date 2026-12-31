"""Constants and the single list of all settings (one entity each)."""
from __future__ import annotations

from dataclasses import dataclass

from .config import CFG
from .models.catalogue import codes as _model_codes
from .models.house_model import Params
from .models.rounding import rnd

DOMAIN = "wp_optimizer"
NAME = "HeishaOpt"

# config/options flow: source entities
SRC_ROOM = "room"
# internal, not a choice: the outdoor temperature history under Open-Meteo's (history/weather_history.py), always the
# heat pump's own outdoor sensor (SRC_OUT_HP; ha/discovery.resolve sets it). Since 2026.12 the inputs are only the
# price, HeishaMon, Open-Meteo and the room sensor: the weather entity, a separate outdoor sensor (KNMI) and the wind,
# irradiance and humidity sensors are gone (REMOVED_SOURCES; the entry migration drops them).
SRC_OUTDOOR = "outdoor"
SRC_PRICE = "price"
SRC_HEAT = "heat_power"
SRC_ELEC = "elec_power"
SRC_DHW = "dhw_power"
SRC_OUTLET = "outlet"
SRC_MODEL = "model"
SRC_FREQ = "compressor_freq"
SRC_DEFROST = "defrost"
SRC_INLET = "inlet"
SRC_PUMP = "pump_flow"
SRC_VALVE = "three_way_valve"
SRC_HEATER_H = "heater_hours"
SRC_PIPE = "outdoor_pipe"
SRC_OUT_HP = "outdoor_hp"
SRC_ALT = "alt_sensor"
SRC_TARGET_SET = "water_target_set"
SRC_PUMP_DUTY = "pump_duty_set"
SRC_PUMP_SPEED = "pump_speed"
SRC_HP_SWITCH = "heatpump_switch"
SRC_DHW_INSTALLED = "dhw_installed"
SRC_BOILER_HEAT = "boiler_heat"     # internal: the integration's own planned boiler heat (hybrid), for the fit
SRC_BOILER_ACTIVE = "boiler_active"  # optional: the boiler's real activity (flame, modulation, power; > 0: active)
SRC_HEATER_SET = "room_heater_set"  # optional: HeishaMon SetRoomHeaterState (SET45, a select blocked / free)
SRC_HEATER_ON = "heater_on"         # optional: the backup heater really on (Internal heater state, TOP60)
# optional: a meter on the backup heater alone (e.g. HeishaMon's second S0): W/kW or kWh
SRC_HEATER_POWER = "heater_power"
SRC_HEATER_CAP = "heater_capacity"  # optional: the heater capacity set in the installer menu (TOP147, kW; -1 unknown)
SRC_HP_PRESSURE = "high_pressure"   # optional: the refrigerant high pressure (HeishaMon TOP64, kPa): the power limit
SRC_HEATER_OUTDOOR = "heater_outdoor_set"  # optional: Heater on outdoor temp (SET46, number -15..20 °C)
# optional: the refrigerant cycle's own sensors (HeishaMon TOP49-62): diagnostics; TOP49 also the water-temperature
# check
SRC_HEX_OUT = "hex_outlet"          # Main_Hex_Outlet_Temp (TOP49): the WATER after the plate exchanger
SRC_DISCHARGE = "discharge_temp"    # Discharge_Temp (TOP50)
SRC_INSIDE_PIPE = "inside_pipe"     # Inside_Pipe_Temp (TOP51): the refrigerant liquid line
SRC_EVA_OUT = "eva_outlet"          # Eva_Outlet_Temp (TOP53): the outdoor coil's outlet
SRC_EXP_VALVE = "expansion_valve"   # Expansion_Valve (TOP142): the electronic expansion valve's position (steps)
SRC_IPM = "ipm_temp"                # IPM_Temp (TOP55): the inverter's heat sink
SRC_FAN = "fan_speed"               # Fan1_Motor_Speed (TOP62)
# optional: HeishaMon TOP109 Anti_Freeze_Mode (the expansion vessel heater; ADR-0010)
SRC_ANTI_FREEZE = "anti_freeze"
SRC_PAD_HEATER = "pad_heater"       # optional: HeishaMon TOP114 External_Pad_Heater (base-pan heater type A / B)
# optional: the heat pump's last error (HeishaMon TOP44 main/Error; heatpump/errors.py)
SRC_ERROR = "error"
# optional: External_Heater_State (TOP61): the external backup / tank booster heater on (diagram only)
SRC_EXT_HEATER = "ext_heater_on"
SRC_STERILIZE = "sterilization"   # optional: Sterilization_State (TOP69): the tank's sterilisation run (diagram only)
SRC_QUIET = "quiet_mode"          # optional: Quiet_Mode_Level (TOP18, 0 off .. 3; diagram only)
SRC_POWERFUL = "powerful_mode"    # optional: Powerful_Mode_Time (TOP17, 0 off, 1-3 × 30 min; diagram only)
# optional: Pump_Flowrate_Mode (TOP106; SET42 the select): DeltaT or Maximum flow (J)
SRC_PUMP_MODE = "pump_mode"
# optional: Liquid_Type (TOP107): Water or Glycol in the heating loop (models/physics.cw)
SRC_LIQUID = "liquid_type"
# optional: the hot-water tank (ADR-0012; models/tank_model.py): its temperature, the target the heat pump heats it to
# (the writable SetDHWTemp, SET11, whose state is TOP9) and the reheat delta (a run starts that far below the target)
SRC_TANK_TEMP = "tank_temp"         # DHW_Temp (TOP10)
SRC_TANK_TARGET = "tank_target"     # DHW_Target_Temp (TOP9; the number SET11 SetDHWTemp)
SRC_TANK_DELTA = "tank_delta"       # DHW_Heat_Delta (TOP22)
SRC_TANK_ELEC = "tank_elec"         # DHW_Power_Consumption (TOP41): a Tank run's electricity, measured
SRC_TANK_RUN_MODE = "tank_run_mode"  # the run mode, read only: DHW_Capacity_Mode (TOP145, J) or Smart_DHW (TOP140, K/L)
SRC_FORCE_DHW = "force_dhw"         # SetForceDHW (SET10): starts a planned run (*Plan hot water*, ADR-0012 stage 4)
# Operating_Mode_State (TOP4; the select SetOperationMode, SET9): *Plan hot water* only when it includes hot water;
# written only by *Stop the water pump between runs* (dhw_only.py)
SRC_OPERATING_MODE = "operating_mode"
TANK_SOURCES = [SRC_TANK_TEMP, SRC_TANK_TARGET, SRC_TANK_DELTA, SRC_TANK_ELEC, SRC_TANK_RUN_MODE, SRC_FORCE_DHW,
                SRC_OPERATING_MODE]
REFRIGERANT_SOURCES = [SRC_HEX_OUT, SRC_DISCHARGE, SRC_INSIDE_PIPE, SRC_EVA_OUT, SRC_EXP_VALVE, SRC_IPM, SRC_FAN]
REQUIRED_SOURCES = [SRC_ROOM, SRC_PRICE, SRC_HEAT, SRC_ELEC, SRC_OUTLET, SRC_OUT_HP]
# options keys dropped by the migration (v2)
REMOVED_SOURCES = ("weather", "outdoor", "wind", "irradiance", "humidity")
ENTRY_VERSION = 2                   # the config entry's version (config_flow.VERSION; __init__.async_migrate_entry)


def migrate_options(options: dict, version: int) -> dict:
    """A config entry's options brought to ENTRY_VERSION. v1 → v2 (2026.12): the weather entity and the user-chosen
    weather sensors (outdoor, wind, irradiance, humidity) are dropped; Open-Meteo and HeishaMon take their place."""
    out = dict(options or {})
    if version < 2:
        for k in REMOVED_SOURCES:
            out.pop(k, None)
    return out
ALT_ASKED = "alt_offset_checked"    # entry.options: forget_alt_default has run


def forget_alt_default(options: dict) -> dict | None:
    """Once: the alternative sensor's old default offset (-6 K, slope -0.16), stored with every setting, back to 0 when
    the boost is off: it said nothing about the user's sensor, and it would make a normal one a boost (#118).
    None: nothing to do any more."""
    opts = dict(options or {})
    if opts.get(ALT_ASKED):
        return None
    st = dict(opts.get("settings") or {})
    if not st.get("use_alt") and (st.get("alt_offset_k"), st.get("alt_slope")) == (-6.0, -0.16):
        opts["settings"] = {**st, "alt_offset_k": 0.0, "alt_slope": 0.0}
    opts[ALT_ASKED] = True
    return opts


OPTIONAL_SOURCES = [SRC_DHW, SRC_MODEL, SRC_FREQ, SRC_DEFROST, SRC_INLET, SRC_PUMP,
                    SRC_VALVE, SRC_HEATER_H, SRC_PIPE, SRC_ALT, SRC_TARGET_SET,
                    SRC_PUMP_DUTY, SRC_PUMP_SPEED, SRC_PUMP_MODE, SRC_HP_SWITCH, SRC_DHW_INSTALLED, SRC_BOILER_ACTIVE,
                    SRC_HEATER_SET, SRC_HEATER_ON, SRC_HEATER_POWER, SRC_HEATER_CAP, SRC_HEATER_OUTDOOR,
                    SRC_HP_PRESSURE,
                    *REFRIGERANT_SOURCES, SRC_ANTI_FREEZE, SRC_PAD_HEATER, SRC_ERROR, SRC_LIQUID, SRC_EXT_HEATER,
                    SRC_STERILIZE, SRC_QUIET,
                    SRC_POWERFUL, *TANK_SOURCES]


@dataclass(frozen=True)
class Num:
    key: str
    name: str
    min: float
    max: float
    step: float
    unit: str | None
    default: float
    icon: str = "mdi:tune"


# The settings are defined in settings.yaml (settings_numbers / _selects / _switches / _times): name,
# range, step, unit, default, icon, and whether they are expert settings or need no new plan.
_p = Params()
NUMBERS: list[Num] = [
    Num(k, e["name"], e["min"], e["max"], e["step"], e["unit"],
        e["default"] if "default" in e else getattr(_p, k.removeprefix("p_")), e["icon"])
    for k, e in CFG["settings_numbers"].items()
]
NUM_BY_KEY = {n.key: n for n in NUMBERS}
# Expert settings: hidden by default (Settings → Entities shows them; they still work and are restored).
# Learned model parameters (p_*) are hidden too: the fit sets them.
_ALL = {**CFG["settings_numbers"], **CFG["settings_selects"], **CFG["settings_switches"], **CFG["settings_times"]}
NO_REPLAN = {k for k, e in _ALL.items() if e.get("no_replan")}   # changing these does not need a new plan
EXPERT = {k for k, e in _ALL.items() if e.get("expert")}


def is_expert(key: str) -> bool:
    return key in EXPERT or key.startswith("p_")


# Where each setting lives since step 8 (settings.yaml `place`, docs/settings-placement.md): "setup" (the setup
# questions, also Reconfigure; read-only in the panel), "options" (advanced: the panel's Settings tab), "learned" (the
# p_* model values: a manual override on the panel's Settings tab) or "entity" (daily use and automations: only these
# are entities).
PLACE = {k: ("learned" if k.startswith("p_") else e.get("place", "entity")) for k, e in _ALL.items()}
ENTITY_KEYS = frozenset(k for k, v in PLACE.items() if v == "entity")
SETUP_KEYS = tuple(k for k, v in PLACE.items() if v == "setup")
OPTION_KEYS = tuple(k for k, v in PLACE.items() if v == "options")
LEARNED_KEYS = tuple(k for k, v in PLACE.items() if v == "learned")
OPT_SETTINGS = "settings"          # entry.options[OPT_SETTINGS]: {key: value} of the setup and options settings
OPT_DEVICE = "heishamon_device"    # entry.options: the HeishaMon device (device registry id) picked in the setup


def platform_of(key: str) -> str:
    """The entity platform a setting has (or had before step 8)."""
    for platform, sec in (("number", "settings_numbers"), ("select", "settings_selects"),
                          ("switch", "settings_switches"), ("time", "settings_times")):
        if key in CFG[sec]:
            return platform
    raise KeyError(key)
# the settings kept in the config entry (setup and Configure; the entity platforms skip them)
ENTRY_SETTING_KEYS = frozenset((*SETUP_KEYS, *OPTION_KEYS))
# settings that were never entities (added after step 8 started): not in REMOVED_ENTITIES
NEVER_ENTITIES = frozenset(("room_below", "comfort_range", "comfort_from", "comfort_until",
                            "price_source", "price_hourly",
                            "price_zone", "tariff", "tariff_price", "tariff_offpeak_price", "tariff_offpeak_start",
                            "tariff_offpeak_end",
                            "tariff_offpeak2_start", "tariff_offpeak2_end", "tariff_offpeak_weekend",
                            "tariff_offpeak_holidays", "dhw_from", "dhw_until",
                            "control_dhw_only", "frost_valve_guard"))


def entry_setting_defaults() -> dict:
    """{key: default} of the settings kept in the config entry (times as "HH:MM")."""
    return {k: e["default"] for k, e in _ALL.items() if k in ENTRY_SETTING_KEYS}


FITTED_KEYS = ["heat_loss", "heat_loss_wind", "thermal_mass", "mass_coupling", "sun_heat_gain", "internal_heat_gain",
               "air_offset", "air_sun", "air_wind",
               "off_drop", "water_mass", "water_resistance", "internal_heat_gain_c1", "internal_heat_gain_s1",
               "emitter_u"]
FIT_UNITS = {k: NUM_BY_KEY[f"p_{k}"].unit for k in FITTED_KEYS}

# settings replaced in v0.24.0 (comfort band): their last values convert once into the new ones entities a later version
# no longer provides: removed from the entity registry at start-up (platform, key); the old comfort numbers are
# converted first (number.py) and removed there step 7 settings cleanup: fixed (internal_settings) or removed settings,
# and the test mode's four (the test_run service)
STEP7_SETTINGS = (("select", "forecast_source"), ("switch", "series_shadow"), ("select", "step_min"),
                  ("switch", "lowload"), ("select", "heat_source"), ("select", "emitter_type"),
                  *(("number", k) for k in ("horizon_h", "replan_min", "plan_stale_min", "room_filter",
                                            "below_min_penalty", "terminal_below", "start_ramp_min", "start_boost",
                                            "soft_below", "step_down", "soft_freq", "minload_margin", "bias_gain",
                                            "bias_max", "bias_window_min", "fit_max_rmse")),
                  ("switch", "test_mode"), ("number", "test_target"), ("number", "test_max_min"),
                  ("number", "test_freq"))
# step 8: the setup, options and learned settings are no entities any more (their values move into the config entry's
# options and the integration's store once, at the first start: ha/settings_migrate.py)
# 30 Dec 2026: the free band, the hard limits and the night became the target with a comfort style
OLD_BANDS = (("number", "soft_band"), ("number", "hard_band"), ("number", "night_reduction"),
             ("number", "night_transition_min"), ("time", "night_start"), ("time", "day_start"))
STEP8_MOVED = tuple((platform_of(k), k) for k in (*SETUP_KEYS, *OPTION_KEYS, *LEARNED_KEYS)
                    if k not in NEVER_ENTITIES)
REMOVED_ENTITIES = (*STEP7_SETTINGS, *STEP8_MOVED, *OLD_BANDS, ("number", "p_cop_k"), ("number", "p_cop_defrost"),
                    ("number", "p_cop_m"), ("number", "p_cop_part"),
                    ("number", "p_hz_kw0"), ("number", "p_hz_kw1"), ("number", "p_hz_c"), ("number", "p_qmin"),
                    ("number", "p_qmin_out"), ("number", "p_qmax0"), ("number", "p_qmax1"),
                    ("number", "p_alt_offset"), ("number", "p_alt_sun"), ("number", "p_alt_wind"),
                    ("sensor", "defrost_advice"), ("switch", "control_defrost"), ("number", "alt_above_kw"),
                    ("sensor", "next_defrost"), ("sensor", "defrost_model"), ("sensor", "defrost_rate"),
                    ("number", "frost_cop_loss"), ("number", "start_penalty"),
                    ("number", "levels"), ("number", "flow_min"), ("number", "target_low"),
                    # 26 Dec 2026: settings review
                    ("number", "pump_dt_k"), ("number", "heater_kw"), ("select", "heating_liquid"),
                    ("number", "p_internal_heat_gain_c2"), ("number", "p_internal_heat_gain_s2"),
                    ("number", "p_sun_heat_gain_slow"), ("sensor", "fit_sun_heat_gain_slow"),
                    ("select", "cop_source"), ("select", "control_by"), ("button", "export_hardware_data"),
                    ("sensor", "refrigerant_model"), ("switch", "refrigerant_shadow"),
                    # no unit level factors (ADR-0009)
                    ("sensor", "unit_heat_factor"), ("sensor", "unit_defrost_factor"),
                    ("sensor", "unit_outdoor_offset"))   # display only; the own 5-minute history it came from is gone
# removed entities with a successor: a repair issue points to it (key → the successors' entity ids)
REPLACED_ENTITIES = {"refrigerant_model": "sensor.wpo_unit_map (Fitted model: power now)",
                     **{k: "the service wp_optimizer.test_run (target, hz, minutes)"
                        for k in ("test_mode", "test_target", "test_max_min", "test_freq")},
                     **{k: "Settings → Devices & services → HeishaOpt → Reconfigure (the value is kept)"
                        for k in SETUP_KEYS
                        if k not in NEVER_ENTITIES},
                     **{k: "the HeishaOpt panel → Settings (the value is kept)" for k in OPTION_KEYS},
                     **{k: "the HeishaOpt panel → Settings → Learned values, a manual override (the value is kept)"
                        for k in LEARNED_KEYS}}
# Entities renamed to the glossary's terms (0.28): (platform, old key, new key). The unique id and, when it was the
# default, the entity id move to the new key at setup (history and statistics stay); a repair issue lists them.
# net_heat_power (into the house only) moves to house_heat_power, its meaning; heat_power is all heat incl. the tank
# 12 Dec 2026 (glossary): fitted_model → unit_map, reference_table → model, boiler* → second_heat_source*; the
# older keys go straight to the newest
RENAMED_ENTITIES = (("sensor", "series_model", "unit_map"), ("sensor", "capacity_table", "model"),
                    ("sensor", "net_heat_power", "house_heat_power"),
                    ("sensor", "hydraulic_model", "water_loop_model"),
                    ("sensor", "fitted_model", "unit_map"), ("sensor", "reference_table", "model"),
                    ("sensor", "boiler", "second_heat_source"),
                    ("sensor", "boiler_water_temperature", "second_heat_source_water_temperature"),
                    ("sensor", "boiler_heat", "second_heat_source_heat"))
OPT_FIRST = "first_comfort"        # entry.options: the target and comfort style asked at the first setup (or taken over
                                   # from the old bands), for the entities until they have a state of their own


def style_from_band(soft_band: float) -> str:
    """The comfort style nearest to the old free band around the target (±, K)."""
    return "comfort" if soft_band < 0.25 else "balanced" if soft_band < 0.45 else "flexible"


OLD_COMFORT = ("day_min", "night_min", "max_temp", "comfort_cost", "margin")


def comfort_from_old(old: dict) -> dict:
    """The comfort target from the day minimum and the maximum of v0.23 and older: their middle."""
    day, top = old.get("day_min"), old.get("max_temp")
    return {} if day is None or top is None or top <= day else {"target_temp": rnd((day + top) / 2, "temperature")}
# former settings, fixed since step 7 (no entity): in coordinator.settings like the others, so the code reads them alike
INTERNAL_SETTINGS = dict(CFG["internal_settings"])
TIMES = {k: (e["name"], e["default"]) for k, e in CFG["settings_times"].items()}   # key: (name, default "HH:MM")
SELECTS = {  # key: (name, options, default, icon); append_models: the supported Models after the options
    k: (e["name"], [*e["options"], *(_model_codes() if e.get("append_models") else [])], e["default"], e["icon"])
    for k, e in CFG["settings_selects"].items()
}
# key: (name, default, icon)
SWITCHES = {k: (e["name"], e["default"], e["icon"]) for k, e in CFG["settings_switches"].items()}


# the sources in the setup's order (config flow, the panel's Settings tab) and the entity domains each takes
ORDER = ["room", "price", "heat_power", "elec_power", "heater_power", "dhw_power",
         "outlet", "inlet", "pump_flow", "compressor_freq", "model", "defrost", "three_way_valve", "heater_hours",
         "outdoor_pipe", "outdoor_hp", "alt_sensor", "water_target_set", "pump_duty_set", "pump_speed", "pump_mode",
         "heatpump_switch", "dhw_installed", "liquid_type", "ext_heater_on", "sterilization", "quiet_mode",
         "powerful_mode", "tank_temp", "tank_target", "tank_delta", "tank_elec",
         "tank_run_mode", "force_dhw", "operating_mode", "room_heater_set", "heater_on", "heater_capacity",
         "heater_outdoor_set",
         "high_pressure", "boiler_active", "hex_outlet", "discharge_temp", "inside_pipe", "eva_outlet",
         "expansion_valve", "ipm_temp",
         "fan_speed", "anti_freeze", "pad_heater", "error"]
SOURCE_KEYS = [k for k in ORDER if k in REQUIRED_SOURCES + OPTIONAL_SOURCES]


def source_domain(key: str):
    return {"defrost": ["switch", "sensor", "binary_sensor"], "heatpump_switch": ["switch"],
            "dhw_installed": ["binary_sensor", "sensor"], "liquid_type": ["sensor", "select"],
            "ext_heater_on": ["binary_sensor", "sensor"], "sterilization": ["binary_sensor", "sensor", "switch"],
            "quiet_mode": ["select", "sensor"], "powerful_mode": ["select", "sensor"],
            "heater_on": ["binary_sensor", "sensor"],
            "anti_freeze": ["binary_sensor", "sensor", "switch", "select"], "pad_heater": ["sensor", "select"],
            "room_heater_set": ["select", "input_select"], "alt_sensor": ["switch", "binary_sensor", "input_boolean"],
            "water_target_set": ["number", "input_number"], "pump_duty_set": ["number", "input_number"],
            "pump_mode": ["select", "sensor"],
            "heater_outdoor_set": ["number", "input_number"], "tank_target": ["number", "sensor", "input_number"],
            "tank_delta": ["sensor", "number"], "tank_run_mode": ["sensor", "select", "binary_sensor", "switch"],
            "force_dhw": ["switch", "select", "input_boolean"],
            "operating_mode": ["select", "sensor", "input_select"]}.get(key, "sensor")
