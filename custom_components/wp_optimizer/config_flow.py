"""Config and options flow. HeishaMon, KNMI and price entities are found automatically;
every field can be left empty (auto) or overridden. Only the room sensor normally needs a look.

The tariff (tariff.py) is asked on the first screen; a fixed or two-rate tariff then asks its prices and hours on a
second screen ("tariff") and needs no price sensor. Its values go into entry.options["settings"] (const.OPT_SETTINGS),
where step 8 keeps every setup setting."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from . import tariff
from .const import DOMAIN, NAME, NUM_BY_KEY, OPT_SETTINGS, OPTIONAL_SOURCES, REQUIRED_SOURCES, SRC_WEATHER, entry_setting_defaults
from .discovery import resolve
from .panel import OPT_HIDE_PANEL

ORDER = ["room", "price", "weather", "outdoor", "wind", "irradiance", "heat_power", "elec_power", "dhw_power",
         "outlet", "inlet", "pump_flow", "compressor_freq", "model", "defrost", "three_way_valve", "heater_hours",
         "outdoor_pipe", "outdoor_hp", "alt_sensor", "water_target_set", "pump_duty_set", "pump_speed",
         "heatpump_switch", "dhw_installed", "room_heater_set", "heater_on", "heater_capacity", "heater_outdoor_set", "high_pressure", "boiler_active",
         "hex_outlet", "discharge_temp", "inside_pipe", "eva_outlet", "ipm_temp", "fan_speed"]


def _schema(cur: dict[str, Any], found: dict[str, str], panel: bool = False, kind: str = tariff.DYNAMIC) -> vol.Schema:
    fields: dict = {vol.Required("tariff", default=kind): selector.SelectSelector(selector.SelectSelectorConfig(
        options=list(tariff.KINDS), mode=selector.SelectSelectorMode.LIST, translation_key="tariff"))}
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
    if panel:                                          # options only: the sidebar panel (panel.py)
        fields[vol.Optional(OPT_HIDE_PANEL, default=bool(cur.get(OPT_HIDE_PANEL)))] = bool
    return vol.Schema(fields)


def _summary(notes: dict[str, str]) -> str:
    lines = [f"- {k}: {notes[k]}" for k in ORDER if k in notes]
    if "s0_meters" in notes:
        lines.append(f"- {notes['s0_meters']}")
    return "\n".join(lines)


def _check(hass, user_input: dict) -> tuple[dict, dict, list[str]]:
    """(the sources entered, notes, required sources still missing: the price sensor only with a dynamic tariff)."""
    clean = {k: v for k, v in user_input.items() if v and k != "tariff"}
    merged, notes = resolve(hass, clean)
    missing = tariff.missing_sources(REQUIRED_SOURCES, merged, {"tariff": user_input.get("tariff")})
    return clean, notes, missing


def _tariff_values(options) -> dict:
    return tariff.entry_values(options, entry_setting_defaults())


def _tariff_schema(kind: str, cur: dict) -> vol.Schema:
    """The second screen of a fixed or two-rate tariff: its prices (on the basis of *Price already includes tax and
    VAT*), the off-peak hours, weekends and holidays."""
    fields: dict = {}
    keys = ("tariff_price",) if kind == "fixed" else tariff.KEYS[1:]
    for k in keys:
        if k in tariff.TIME_KEYS:
            sel = selector.TimeSelector()
        elif k in tariff.SWITCH_KEYS:
            sel = selector.BooleanSelector()
        else:
            n = NUM_BY_KEY[k]
            sel = selector.NumberSelector(selector.NumberSelectorConfig(min=n.min, max=n.max, step=n.step,
                                                                        unit_of_measurement=n.unit,
                                                                        mode=selector.NumberSelectorMode.BOX))
        fields[vol.Required(k, default=cur[k])] = sel
    return vol.Schema(fields)


def _with_tariff(options: dict, values: dict) -> dict:
    return tariff.with_values(options, values)


class WpoConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors, placeholders = {}, {}
        if user_input is not None:
            clean, notes, missing = _check(self.hass, user_input)
            kind = user_input.get("tariff") if user_input.get("tariff") in tariff.KINDS else tariff.DYNAMIC
            if not missing:
                self._opts = _with_tariff(clean, {"tariff": kind})
                if kind == tariff.DYNAMIC:
                    return self.async_create_entry(title=NAME, data={}, options=self._opts)
                return await self.async_step_tariff()
            errors["base"] = "missing"
            placeholders["missing"] = ", ".join(missing)
        found, notes = resolve(self.hass, {})
        placeholders["found"] = _summary(notes)
        placeholders.setdefault("missing", "")
        return self.async_show_form(step_id="user", data_schema=_schema(user_input or {}, found,
                                                                        kind=(user_input or {}).get("tariff", tariff.DYNAMIC)),
                                    errors=errors, description_placeholders=placeholders)

    async def async_step_tariff(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cur = _tariff_values(self._opts)
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={}, options=_with_tariff(self._opts, user_input))
        return self.async_show_form(step_id="tariff", data_schema=_tariff_schema(cur["tariff"], cur))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return WpoOptionsFlow()


class WpoOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors, placeholders = {}, {}
        old = dict(self.config_entry.options)
        if user_input is not None:
            clean, notes, missing = _check(self.hass, user_input)
            kind = user_input.get("tariff") if user_input.get("tariff") in tariff.KINDS else tariff.DYNAMIC
            if not missing:
                # the settings kept in the entry (the tariff) stay; the sources and the panel switch are as entered
                if OPT_SETTINGS in old:
                    clean[OPT_SETTINGS] = old[OPT_SETTINGS]
                self._opts = _with_tariff(clean, {"tariff": kind})
                if kind == tariff.DYNAMIC:
                    return self.async_create_entry(data=self._opts)
                return await self.async_step_tariff()
            errors["base"] = "missing"
            placeholders["missing"] = ", ".join(missing)
        found, notes = resolve(self.hass, {})
        placeholders["found"] = _summary(notes)
        placeholders.setdefault("missing", "")
        return self.async_show_form(step_id="init", data_schema=_schema(old, found, panel=True,
                                                                        kind=_tariff_values(old)["tariff"]),
                                    errors=errors, description_placeholders=placeholders)

    async def async_step_tariff(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cur = _tariff_values(self._opts)
        if user_input is not None:
            return self.async_create_entry(data=_with_tariff(self._opts, user_input))
        return self.async_show_form(step_id="tariff", data_schema=_tariff_schema(cur["tariff"], cur))
