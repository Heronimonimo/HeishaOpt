"""The numeric settings of daily use (const.ENTITY_KEYS), restored after a restart. The setup and expert settings
live in the config entry since step 8, the learned model values in the store (ha/settings_migrate.py)."""
from __future__ import annotations

import logging
from decimal import Decimal

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory

from .const import DOMAIN, ENTITY_KEYS, NUMBERS, OLD_COMFORT, OPT_FIRST, Num, comfort_from_old
from .ha.entity import WpoEntity
from .ha.states import from_before, stored_state
from .ha import currency as CUR

_LOGGER = logging.getLogger(__name__)


def _old_comfort(hass, entry) -> dict:
    """The comfort settings of v0.23 and older (day/night minimum, maximum): their last values for a
    one-time conversion, and their entities removed."""
    from homeassistant.helpers import entity_registry as er
    reg, old = er.async_get(hass), {}
    for k in OLD_COMFORT:
        eid = reg.async_get_entity_id("number", DOMAIN, f"{entry.entry_id}_{k}")
        if eid is None:
            continue
        st = stored_state(hass, eid)
        try:
            old[k] = float(st.state)
        except (AttributeError, TypeError, ValueError):
            pass
        reg.async_remove(eid)
    new = comfort_from_old(old)
    if new:
        _LOGGER.info("Comfort settings converted from %s to %s", old, new)
    return new


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    converted = {**((entry.options or {}).get(OPT_FIRST) or {}), **_old_comfort(hass, entry)}
    async_add_entities(WpoNumber(coord, n, converted.get(n.key)) for n in NUMBERS if n.key in ENTITY_KEYS)


class WpoNumber(WpoEntity, RestoreNumber):
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, n: Num, converted: float | None = None) -> None:
        super().__init__(coordinator, "number", n.key, n.name)
        self._n, self._converted = n, converted
        self._attr_native_min_value = n.min
        self._attr_native_max_value = n.max
        self._attr_native_step = n.step
        # € → the user's currency
        self._attr_native_unit_of_measurement = CUR.unit(n.unit, getattr(coordinator, "hass", None))
        self._attr_icon = n.icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if self._converted is not None and from_before(await self.async_get_last_state(), self.coordinator.entry):
            last = None                            # HeishaOpt was removed and set up again: the setup's answer counts
        if last and last.native_value is not None:
            v = last.native_value
        else:
            v = self._converted if self._converted is not None else self._n.default
        v = self._snap(v)   # also a value stored with a finer step before (the comfort target had 0.01 up to b16)
        self.coordinator.set_setting(self.key, v, replan=False)
        self.coordinator.register_entity(self.key, self)

    @property
    def native_value(self) -> float:
        return self.coordinator.settings[self.key]

    def _snap(self, v) -> float:
        """Within min..max and on the step (as shown: 21.2, not 21.19 or 21.200000000000003)."""
        v = min(self._n.max, max(self._n.min, float(v)))
        st = self._n.step
        if st and st > 0:
            nd = max(0, -Decimal(str(st)).normalize().as_tuple().exponent)
            v = round(round(v / st) * st, nd)
        return v

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.set_setting(self.key, self._snap(value))
        self.async_write_ha_state()
