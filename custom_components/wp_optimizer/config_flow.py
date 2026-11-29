"""Config and options flow: only the source entities. All tuning is done with entities."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (DOMAIN, NAME, OPTIONAL_SOURCES, REQUIRED_SOURCES, SRC_WEATHER)

SUGGESTED = {
    "room": "sensor.average_indoor_temperature",
    "weather": "weather.knmi_home",
    "price": "sensor.electricity_price_b5",
    "outlet": "sensor.aquarea_outlet_temperature",
}


def _schema(cur: dict[str, Any]) -> vol.Schema:
    fields: dict = {}
    for key in REQUIRED_SOURCES + OPTIONAL_SOURCES:
        domain = "weather" if key == SRC_WEATHER else (["sensor", "binary_sensor"] if key == "defrost" else "sensor")
        sel = selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))
        value = cur.get(key) or SUGGESTED.get(key)
        opts = {"description": {"suggested_value": value}} if value else {}
        marker = vol.Required if key in REQUIRED_SOURCES else vol.Optional
        fields[marker(key, **opts)] = sel
    return vol.Schema(fields)


class WpoConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={}, options=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return WpoOptionsFlow()


class WpoOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(step_id="init", data_schema=_schema(dict(self.config_entry.options)))
