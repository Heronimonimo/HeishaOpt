"""HeishaOpt (heat pump optimiser): fits house and heat pump models on recorder statistics and plans
the heating against prices and the weather forecast. In mode `on` it steers the heat pump through
HeishaMon (water target, alternative outdoor sensor, defrosts); in mode `shadow` it only shows what it would send."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN, REMOVED_ENTITIES
from .coordinator import WpoCoordinator

PLATFORMS = [Platform.NUMBER, Platform.SELECT, Platform.TIME, Platform.SWITCH, Platform.SENSOR, Platform.BUTTON]
_LOGGER = logging.getLogger(__name__)


def _pump_curve_schema():
    import voluptuous as vol
    from homeassistant.helpers import config_validation as cv
    point = vol.All(vol.Length(min=3, max=4), [vol.Any(None, vol.Coerce(float))])
    return vol.Schema({vol.Required("points"): vol.All(cv.ensure_list, [point])})


async def _set_pump_curve(hass: HomeAssistant, call) -> None:
    """wp_optimizer.set_pump_curve: the pump curve from points measured by hand (see docs/pump-duty.md)."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        coord = getattr(entry, "runtime_data", None)
        if coord is not None:
            _LOGGER.info("Pump curve: %s", coord.set_pump_curve(call.data["points"]))


def _remove_old_entities(hass: HomeAssistant, entry: ConfigEntry) -> list[str]:
    """Drop entities of this entry that the integration no longer provides (else they stay as
    'no longer provided' in the registry and on dashboards)."""
    from homeassistant.helpers import entity_registry as er
    reg, gone = er.async_get(hass), []
    for platform, key in REMOVED_ENTITIES:
        eid = reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}")
        if eid is not None:
            reg.async_remove(eid)
            gone.append(eid)
    return gone


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    _remove_old_entities(hass, entry)
    coord = WpoCoordinator(hass, entry)
    entry.runtime_data = coord
    await coord.async_load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coord.start()
    if not hass.services.has_service(DOMAIN, "set_pump_curve"):
        async def handler(call) -> None:
            await _set_pump_curve(hass, call)
        hass.services.async_register(DOMAIN, "set_pump_curve", handler, schema=_pump_curve_schema())
    entry.async_on_unload(coord.stop)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
