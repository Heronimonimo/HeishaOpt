"""Common base entity."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, NAME, is_expert
from .coordinator import WpoCoordinator


class WpoEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinator: WpoCoordinator, platform: str, key: str, name: str) -> None:
        self.coordinator = coordinator
        self.key = key
        self._attr_name = name
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        # stable entity ids so the supplied dashboard works: number.wpo_horizon_h etc.
        self.entity_id = f"{platform}.wpo_{key}"
        if is_expert(key):
            self._attr_entity_registry_visible_default = False
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, coordinator.entry.entry_id)},
                                            name=NAME, manufacturer="wp_optimizer", model="planner")


class WpoListeningEntity(WpoEntity):
    """Entity that refreshes when the coordinator has new results."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.add_listener(self.async_write_ha_state))
