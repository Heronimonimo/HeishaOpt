"""Time settings: comfort period start times and the fit time."""
from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.restore_state import RestoreEntity

from .const import TIMES
from .entity import WpoEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities(WpoTime(coord, k, name, default) for k, (name, default) in TIMES.items())


class WpoTime(WpoEntity, TimeEntity, RestoreEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:clock-outline"

    def __init__(self, coordinator, key, name, default) -> None:
        super().__init__(coordinator, "time", key, name)
        self._default = time.fromisoformat(default)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        try:
            v = time.fromisoformat(last.state) if last else self._default
        except ValueError:
            v = self._default
        self.coordinator.set_setting(self.key, v, replan=False)
        self.coordinator.register_entity(self.key, self)

    @property
    def native_value(self) -> time:
        return self.coordinator.settings[self.key]

    async def async_set_value(self, value: time) -> None:
        self.coordinator.set_setting(self.key, value)
        self.async_write_ha_state()
