"""Heat pump optimiser: fits house and heat pump models on recorder statistics and plans
the heating against prices and the weather forecast. Shadow mode only: it controls nothing."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import WpoCoordinator

PLATFORMS = [Platform.NUMBER, Platform.SELECT, Platform.TIME, Platform.SWITCH, Platform.SENSOR, Platform.BUTTON]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coord = WpoCoordinator(hass, entry)
    entry.runtime_data = coord
    await coord.async_load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coord.start()
    entry.async_on_unload(coord.stop)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
