"""All numeric settings and model parameters, restored after a restart."""
from __future__ import annotations

import logging

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory

from .const import DOMAIN, NUMBERS, OLD_COMFORT, Num, comfort_from_old
from .entity import WpoEntity

_LOGGER = logging.getLogger(__name__)


def _old_comfort(hass, entry) -> dict:
    """The comfort settings of v0.23 and older (day/night minimum, maximum): their last values for a
    one-time conversion, and their entities removed."""
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers.restore_state import async_get as restore_data
    reg, old = er.async_get(hass), {}
    try:
        last = restore_data(hass).last_states
    except Exception:  # noqa: BLE001 - no restore data: nothing to convert
        last = {}
    for k in OLD_COMFORT:
        eid = reg.async_get_entity_id("number", DOMAIN, f"{entry.entry_id}_{k}")
        if eid is None:
            continue
        st = last.get(eid)
        try:
            old[k] = float(st.state.state)
        except (AttributeError, TypeError, ValueError):
            pass
        reg.async_remove(eid)
    new = comfort_from_old(old)
    if new:
        _LOGGER.info("Comfort settings converted from %s to %s", old, new)
    return new


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    converted = _old_comfort(hass, entry)
    async_add_entities(WpoNumber(coord, n, converted.get(n.key)) for n in NUMBERS)


class WpoNumber(WpoEntity, RestoreNumber):
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, n: Num, converted: float | None = None) -> None:
        super().__init__(coordinator, "number", n.key, n.name)
        self._n, self._converted = n, converted
        self._attr_native_min_value = n.min
        self._attr_native_max_value = n.max
        self._attr_native_step = n.step
        self._attr_native_unit_of_measurement = n.unit
        self._attr_icon = n.icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            v = last.native_value
        else:
            v = self._converted if self._converted is not None else self._n.default
        v = min(self._n.max, max(self._n.min, float(v)))
        self.coordinator.set_setting(self.key, v, replan=False)
        self.coordinator.register_entity(self.key, self)

    @property
    def native_value(self) -> float:
        return self.coordinator.settings[self.key]

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.set_setting(self.key, float(value))
        self.async_write_ha_state()
