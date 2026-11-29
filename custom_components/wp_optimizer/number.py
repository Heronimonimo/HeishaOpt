"""All numeric settings and model parameters, restored after a restart."""
from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory

from .const import NUMBERS, Num
from .entity import WpoEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities(WpoNumber(coord, n) for n in NUMBERS)


class WpoNumber(WpoEntity, RestoreNumber):
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, n: Num) -> None:
        super().__init__(coordinator, "number", n.key, n.name)
        self._n = n
        self._attr_native_min_value = n.min
        self._attr_native_max_value = n.max
        self._attr_native_step = n.step
        self._attr_native_unit_of_measurement = n.unit
        self._attr_icon = n.icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        v = last.native_value if last and last.native_value is not None else self._n.default
        v = min(self._n.max, max(self._n.min, float(v)))
        self.coordinator.set_setting(self.key, v, replan=False)
        self.coordinator.register_entity(self.key, self)

    @property
    def native_value(self) -> float:
        return self.coordinator.settings[self.key]

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.set_setting(self.key, float(value))
        self.async_write_ha_state()
