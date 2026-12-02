"""Constants and the single list of all settings (one entity each)."""
from __future__ import annotations

from dataclasses import dataclass

from .hp_tables_data import TABLES
from .model import Params

DOMAIN = "wp_optimizer"
NAME = "Heat pump optimiser"

# config/options flow: source entities
SRC_ROOM = "room"
SRC_OUTDOOR = "outdoor"
SRC_WIND = "wind"
SRC_IRR = "irradiance"
SRC_WEATHER = "weather"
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
SRC_HUMIDITY = "humidity"
REQUIRED_SOURCES = [SRC_ROOM, SRC_OUTDOOR, SRC_WEATHER, SRC_PRICE, SRC_HEAT, SRC_ELEC, SRC_OUTLET]
OPTIONAL_SOURCES = [SRC_WIND, SRC_IRR, SRC_DHW, SRC_MODEL, SRC_FREQ, SRC_DEFROST, SRC_INLET, SRC_PUMP,
                    SRC_VALVE, SRC_HEATER_H, SRC_PIPE, SRC_OUT_HP, SRC_ALT, SRC_TARGET_SET, SRC_HUMIDITY]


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


_p = Params()
NUMBERS: list[Num] = [
    # general
    Num("horizon_h", "Max planning horizon (the plan also ends at the forecast)", 6, 48, 1, "h", 24, "mdi:timeline-clock"),
    Num("replan_min", "Replan interval", 5, 60, 5, "min", 15, "mdi:refresh"),
    Num("plan_stale_min", "Plan counts as stale after", 30, 360, 15, "min", 60, "mdi:clock-alert-outline"),
    # comfort: a target with a free band (± soft_band) and hard limits (± hard_band) around it; at night
    # the lower side drops by night_reduction (the free band widens downwards). Between the soft and the
    # hard edge the penalty grows smoothly (quadratic) to its full slope at the hard edge.
    Num("target_temp", "Comfort target", 15, 26, 0.01, "°C", 21.5, "mdi:thermometer"),
    Num("night_reduction", "Night reduction (lower side)", 0, 5, 0.1, "K", 0.5, "mdi:weather-night"),
    Num("soft_band", "Free band around the target (±)", 0, 3, 0.01, "K", 0.3, "mdi:arrow-expand-horizontal"),
    Num("hard_band", "Hard limits around the target (±)", 0.1, 5, 0.01, "K", 0.5, "mdi:arrow-collapse-horizontal"),
    Num("below_min_penalty", "Penalty slope at and beyond the hard limits", 0.5, 50, 0.5, "€/K·h", 5, "mdi:alert-octagon"),
    Num("room_filter", "Room temperature filter (share of the reading per 15 min; 1 = raw)", 0.05, 1, 0.05, None, 0.25,
        "mdi:filter-variant"),
    Num("terminal_below", "End of horizon allowed below target", 0, 2, 0.1, "K", 0.0, "mdi:flag-checkered"),
    # heat pump limits
    Num("flow_min", "Min flow temperature", 15, 40, 0.5, "°C", 22, "mdi:thermometer-water"),
    Num("flow_max", "Max flow temperature", 25, 60, 0.5, "°C", 40, "mdi:thermometer-water"),
    Num("alt_above_kw", "Alternative outdoor sensor on above", 0, 15, 0.1, "kW", 4.0, "mdi:thermometer-chevron-down"),
    Num("fallback_target", "Fallback water target (mode on, no valid plan)", 20, 55, 1, "°C", 35, "mdi:thermometer-alert"),
    Num("min_on", "Min on time", 0, 120, 5, "min", 30, "mdi:timer-play"),
    Num("min_off", "Min off time", 0, 120, 5, "min", 15, "mdi:timer-stop"),
    Num("start_penalty", "Cost per compressor start", 0, 1, 0.01, "€", 0.05, "mdi:counter"),
    Num("levels", "Heat output levels", 2, 16, 1, None, 8, "mdi:stairs"),
    Num("start_ramp_min", "Start-up ramp (linear profile)", 0, 60, 5, "min", 10, "mdi:chart-line-variant"),
    # water target output (direct mode) with soft start
    Num("start_boost", "Start: target above outlet", 0, 10, 0.5, "K", 5, "mdi:arrow-up-bold"),
    Num("test_target", "Test mode: water target to send", 20, 55, 1, "°C", 30, "mdi:test-tube"),
    Num("test_max_min", "Test mode: switch off after", 5, 240, 5, "min", 60, "mdi:timer-off-outline"),
    Num("test_freq", "Test mode: frequency to steer to (0: send the test water target)", 0, 70, 0.5, "Hz", 0,
        "mdi:sine-wave"),
    Num("soft_below", "Hold: target below outlet", 0.5, 1.9, 0.1, "K", 1.5, "mdi:arrow-down-bold"),
    Num("step_down", "Step down: max below the outlet (above the minimum frequency)", 1, 8, 0.5, "K", 3.0, "mdi:arrow-down-bold-box"),
    Num("soft_freq", "Soft start ends at frequency (0 = learned minimum)", 0, 60, 1, "Hz", 0, "mdi:sine-wave"),
    Num("minload_margin", "Minimum-load margin", 0, 1, 0.05, "kW", 0.2, "mdi:fire"),
    Num("target_low", "Lowest water target", 20, 30, 1, "°C", 20, "mdi:thermometer-low"),
    Num("p_qmax0", "Max heat output at 0 °C", 1, 30, 0.1, "kW", _p.qmax0, "mdi:fire"),
    Num("p_qmax1", "Max heat output change per K outdoor", -1, 1, 0.01, "kW/K", _p.qmax1, "mdi:fire"),
    # price
    Num("markup", "Supplier markup", 0, 0.5, 0.001, "€/kWh", 0.02, "mdi:cash-plus"),
    Num("energy_tax", "Energy tax", 0, 0.5, 0.0001, "€/kWh", 0.1016, "mdi:bank"),
    Num("vat", "VAT", 0, 30, 1, "%", 21, "mdi:percent"),
    # online model-bias correction
    Num("bias_gain", "Bias correction gain (0 = off)", 0, 1, 0.01, None, 0.05, "mdi:tune-variant"),
    Num("bias_max", "Bias correction limit", 0, 3, 0.1, "kW", 1.0, "mdi:arrow-expand-vertical"),
    Num("bias_window_min", "Bias correction window", 30, 240, 15, "min", 120, "mdi:timer-outline"),
    # fit
    Num("fit_days", "Fit window: the last ... heating days (house and heat pump)", 14, 365, 1, "d", 60, "mdi:calendar-range"),
    Num("fit_max_rmse", "Max fit error (24 h simulation)", 0.05, 2, 0.05, "K", 0.4, "mdi:check-decagram"),
    # model parameters (written by "Apply fit", editable by hand)
    Num("p_heat_loss", "Model heat loss", 0.01, 1, 0.001, "kW/K", _p.heat_loss, "mdi:home-thermometer"),
    Num("p_heat_loss_wind", "Model extra heat loss per km/h wind", 0, 0.05, 0.0001, "kW/K/(km/h)", _p.heat_loss_wind, "mdi:weather-windy"),
    Num("p_thermal_mass", "Model thermal mass", 0.5, 100, 0.1, "kWh/K", _p.thermal_mass, "mdi:weight"),
    Num("p_sun_gain", "Model sun gain", 0, 0.2, 0.0001, "kW/(W/m²)", _p.sun_gain, "mdi:white-balance-sunny"),
    Num("p_sun_gain_slow", "Model delayed sun gain (3 h smoothed)", -0.2, 0.2, 0.0001, "kW/(W/m²)", _p.sun_gain_slow,
        "mdi:weather-sunset-down"),
    Num("p_internal_gain", "Model internal gain", -2, 2, 0.01, "kW", _p.internal_gain, "mdi:account-group"),
    Num("p_cop_k", "Model COP Carnot fraction", 0.05, 1, 0.001, None, _p.cop_k, "mdi:heat-pump"),
    Num("p_cop_defrost", "Model COP change below +1 °C (frost zone)", -3, 1, 0.01, None, _p.cop_defrost, "mdi:snowflake-melt"),
    Num("p_cop_m", "Model COP offset", -5, 8, 0.01, None, _p.cop_m, "mdi:heat-pump"),
    Num("p_cop_part", "Table COP bonus at low compressor speed", 0, 0.5, 0.001, None, _p.cop_part, "mdi:leaf"),
    Num("p_hz_kw0", "Heat per Hz at 0 °C (compressor speed estimate)", 0.03, 0.5, 0.0001, "kW/Hz", _p.hz_kw0, "mdi:sine-wave"),
    Num("p_hz_kw1", "Heat per Hz change per K outdoor", -0.05, 0.05, 0.0001, "kW/Hz/K", _p.hz_kw1, "mdi:sine-wave"),
    Num("p_hz_c", "Heat offset of the heat-per-Hz line", -1, 2, 0.001, "kW", _p.hz_c, "mdi:sine-wave"),
    Num("p_emitter_u", "Model emitter coefficient", 0.01, 5, 0.001, "kW/K^n", _p.emitter_u, "mdi:radiator"),
    Num("p_emitter_n", "Model emitter exponent (set, not fitted)", 0.9, 1.6, 0.01, None, _p.emitter_n, "mdi:radiator"),
    Num("p_qmin", "Model min heat output (0 °C outdoor)", 0.2, 10, 0.01, "kW", _p.qmin, "mdi:fire"),
    Num("p_qmin_out", "Model min heat output change per K outdoor", -0.5, 0.5, 0.001, "kW/K", _p.qmin_out, "mdi:fire"),
]
NUM_BY_KEY = {n.key: n for n in NUMBERS}
# Expert settings: hidden by default (Settings → Entities shows them; they still work and are restored).
# Learned model parameters (p_*) are hidden too: the fit sets them.
NO_REPLAN = {"test_mode", "test_target", "test_max_min", "test_freq"}   # changing these does not need a new plan
EXPERT = {"test_target", "test_max_min", "test_freq", "test_mode", "room_filter", "horizon_h", "replan_min", "plan_stale_min", "below_min_penalty", "terminal_below", "flow_min",
          "min_on", "min_off", "start_penalty", "levels", "start_ramp_min", "start_boost", "soft_below", "step_down",
          "soft_freq", "minload_margin", "target_low", "bias_gain", "bias_max", "bias_window_min", "fit_days",
          "fit_max_rmse", "step_min", "hp_model", "cop_source", "heat_source", "lowload"}


def is_expert(key: str) -> bool:
    return key in EXPERT or key.startswith("p_")


FITTED_KEYS = ["heat_loss", "heat_loss_wind", "thermal_mass", "sun_gain", "sun_gain_slow", "internal_gain",
               "cop_k", "cop_defrost", "cop_m", "cop_part", "hz_kw0", "hz_kw1", "hz_c", "emitter_u", "qmin", "qmin_out"]
FIT_UNITS = {k: NUM_BY_KEY[f"p_{k}"].unit for k in FITTED_KEYS}

PERIODS = ["night", "day"]
# settings replaced in v0.24.0 (comfort band): their last values convert once into the new ones
# entities a later version no longer provides: removed from the entity registry at start-up
# (platform, key); the old comfort numbers are converted first (number.py) and removed there
REMOVED_ENTITIES = (("sensor", "next_defrost"), ("sensor", "defrost_model"), ("sensor", "defrost_rate"),
                    ("number", "frost_cop_loss"))
OLD_COMFORT = ("day_min", "night_min", "max_temp", "comfort_cost", "margin")


def comfort_from_old(old: dict) -> dict:
    """New comfort settings from the old day/night minimum and maximum: the old band becomes the
    hard limits, with the free band 0.2 K inside them (21.0-22.0 → target 21.5, ±0.3 free, ±0.5 hard)."""
    day, night, top = old.get("day_min"), old.get("night_min"), old.get("max_temp")
    if day is None or top is None or top <= day:
        return {}
    hard = (top - day) / 2
    out = {"target_temp": round(day + hard, 2), "hard_band": round(hard, 2), "soft_band": round(max(0.05, hard - 0.2), 2)}
    if night is not None:
        out["night_reduction"] = round(max(0.0, day - night), 2)
    return out
TIMES = {  # key: (name, default "HH:MM")
    "night_start": ("Night start", "22:00"),
    "day_start": ("Day start", "06:00"),
}
SELECTS = {  # key: (name, options, default, icon)
    "mode": ("Mode (shadow: advice and what it would send; on: steers the heat pump)", ["off", "shadow", "on"], "shadow", "mdi:state-machine"),
    "step_min": ("Step size", ["15", "30", "60"], "15", "mdi:timer-outline"),
    "hp_model": ("Heat pump model (capacity table)", ["auto", "none", *sorted(TABLES)], "auto", "mdi:heat-pump"),
    "cop_source": ("COP source (table: service manual × learned low-load factor)", ["model", "table"], "model", "mdi:chart-scatter-plot"),
    "heat_source": ("Heat measurement for the fit", ["auto", "heishamon", "net"], "auto", "mdi:water-thermometer"),
    "control_by": ("Control by (frequency: steers the compressor to the planned frequency)", ["water_temperature", "frequency"], "water_temperature", "mdi:tune-vertical"),
    "forecast_source": ("Forecast source (open_meteo: fetched for your home location)", ["weather", "open_meteo"], "weather", "mdi:weather-partly-cloudy"),
}
SWITCHES = {  # key: (name, default, icon)
    "price_incl": ("Price already includes tax and VAT", False, "mdi:cash-check"),
    "price_forecast": ("Plan past the last known price with a price forecast (stroomvoorspeller.nl, NL)", False, "mdi:crystal-ball"),
    "fit_auto_apply": ("Apply fit automatically", False, "mdi:auto-fix"),
    "lowload": ("Low-load mode (minimum frequency, soft-start target)", True, "mdi:leaf"),
    "control_target": ("Steer the water target (mode on)", True, "mdi:thermometer-water"),
    "use_alt": ("Use the alternative outdoor sensor (wired to the heat pump, see README)", False, "mdi:thermometer-chevron-down"),
    "control_alt": ("Steer the alternative outdoor sensor (mode on)", True, "mdi:thermometer-chevron-down"),
    "control_defrost": ("Steer defrosts: the manual's deice rule at the real outdoor temperature (mode on)", True, "mdi:snowflake-melt"),
    "test_mode": ("Test mode: ignore the plan, send the test water target (mode on)", False, "mdi:test-tube"),
}
