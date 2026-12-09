"""Choice settings of daily use: the mode (the Model and the hybrid source moved into the setup in step 8)."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.restore_state import RestoreEntity

from .const import ENTITY_KEYS, SELECTS
from .entity import WpoEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities(WpoSelect(coord, k, *v) for k, v in SELECTS.items() if k in ENTITY_KEYS)


class WpoSelect(WpoEntity, SelectEntity, RestoreEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, key, name, options, default, icon) -> None:
        super().__init__(coordinator, "select", key, name)
        self._attr_options = list(options)
        self._default = default
        self._attr_icon = icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        v = last.state if last and last.state in self._attr_options else self._default
        self.coordinator.set_setting(self.key, v, replan=False)
        self.coordinator.register_entity(self.key, self)

    @property
    def current_option(self) -> str:
        return self.coordinator.settings[self.key]

    async def async_select_option(self, option: str) -> None:
        self.coordinator.set_setting(self.key, option)
        self.async_write_ha_state()
        if self.key == "mode" and option == "off":
            await self.coordinator.async_replan()      # updates the status to "mode is off"
