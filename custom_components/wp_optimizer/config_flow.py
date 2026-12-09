"""Config and options flow. HeishaMon, KNMI and price entities are found automatically;
every field can be left empty (auto) or overridden. Only the room sensor normally needs a look."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import DOMAIN, NAME, OPTIONAL_SOURCES, REQUIRED_SOURCES, SRC_WEATHER
from .discovery import resolve
from .panel import OPT_HIDE_PANEL
from .powersched import OPT_KEY as OPT_SCHEDULES, parse_links

ORDER = ["room", "price", "weather", "outdoor", "wind", "irradiance", "heat_power", "elec_power", "dhw_power",
         "outlet", "inlet", "pump_flow", "compressor_freq", "model", "defrost", "three_way_valve", "heater_hours",
         "outdoor_pipe", "outdoor_hp", "alt_sensor", "water_target_set", "pump_duty_set", "pump_speed",
         "heatpump_switch", "dhw_installed", "room_heater_set", "heater_on", "heater_capacity", "heater_outdoor_set", "high_pressure", "boiler_active",
         "hex_outlet", "discharge_temp", "inside_pipe", "eva_outlet", "ipm_temp", "fan_speed"]


def _schema(cur: dict[str, Any], found: dict[str, str], panel: bool = False) -> vol.Schema:
    fields: dict = {}
    keys = [k for k in ORDER if k in REQUIRED_SOURCES + OPTIONAL_SOURCES]
    for key in keys:
        if key == SRC_WEATHER:
            domain = "weather"
        elif key == "defrost":
            domain = ["switch", "sensor", "binary_sensor"]
        elif key == "heatpump_switch":
            domain = ["switch"]
        elif key in ("dhw_installed", "heater_on"):
            domain = ["binary_sensor", "sensor"]
        elif key == "room_heater_set":
            domain = ["select", "input_select"]
        elif key == "alt_sensor":
            domain = ["switch", "binary_sensor", "input_boolean"]
        elif key in ("water_target_set", "pump_duty_set", "heater_outdoor_set"):
            domain = ["number", "input_number"]
        else:
            domain = "sensor"
        sel = selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))
        value = cur.get(key) or found.get(key)
        opts = {"description": {"suggested_value": value}} if value else {}
        fields[vol.Optional(key, **opts)] = sel
    if panel:                                          # options only: linked lists and the sidebar panel (panel.py)
        fields[vol.Optional(OPT_SCHEDULES, default=list(cur.get(OPT_SCHEDULES) or []))] = _schedule_selector()
        fields[vol.Optional(OPT_HIDE_PANEL, default=bool(cur.get(OPT_HIDE_PANEL)))] = bool
    return vol.Schema(fields)


def _schedule_selector():
    """*Power limit schedules*: a list of {schedule helper, kW} (an object selector with fields, HA 2025.6+)."""
    return selector.ObjectSelector(selector.ObjectSelectorConfig(
        multiple=True, label_field="entity_id",
        fields={"entity_id": {"label": "Schedule helper", "required": True,
                              "selector": {"entity": {"domain": "schedule"}}},
                "kw": {"label": "Power limit while it is on (kW)", "required": True,
                       "selector": {"number": {"min": 0.1, "max": 20, "step": 0.1, "unit_of_measurement": "kW",
                                               "mode": "box"}}}}))


def _summary(notes: dict[str, str]) -> str:
    lines = [f"- {k}: {notes[k]}" for k in ORDER if k in notes]
    if "s0_meters" in notes:
        lines.append(f"- {notes['s0_meters']}")
    return "\n".join(lines)


def _check(hass, user_input: dict) -> tuple[dict, dict, list[str]]:
    clean = {k: v for k, v in user_input.items() if v}
    if OPT_SCHEDULES in clean:                         # normalised: schedule helpers with a limit > 0
        clean[OPT_SCHEDULES] = parse_links(clean[OPT_SCHEDULES])
    merged, notes = resolve(hass, clean)
    missing = [k for k in REQUIRED_SOURCES if not merged.get(k)]
    return clean, notes, missing


class WpoConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors, placeholders = {}, {}
        if user_input is not None:
            clean, notes, missing = _check(self.hass, user_input)
            if not missing:
                return self.async_create_entry(title=NAME, data={}, options=clean)
            errors["base"] = "missing"
            placeholders["missing"] = ", ".join(missing)
        found, notes = resolve(self.hass, {})
        placeholders["found"] = _summary(notes)
        placeholders.setdefault("missing", "")
        return self.async_show_form(step_id="user", data_schema=_schema(user_input or {}, found),
                                    errors=errors, description_placeholders=placeholders)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return WpoOptionsFlow()


class WpoOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors, placeholders = {}, {}
        if user_input is not None:
            clean, notes, missing = _check(self.hass, user_input)
            if not missing:
                return self.async_create_entry(data=clean)
            errors["base"] = "missing"
            placeholders["missing"] = ", ".join(missing)
        found, notes = resolve(self.hass, {})
        placeholders["found"] = _summary(notes)
        placeholders.setdefault("missing", "")
        return self.async_show_form(step_id="init", data_schema=_schema(dict(self.config_entry.options), found, panel=True),
                                    errors=errors, description_placeholders=placeholders)
