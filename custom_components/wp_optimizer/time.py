"""Time settings: comfort period start times and the fit time."""
from __future__ import annotations

from datetime import time
import logging

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN, ENTRY_SETTING_KEYS, PERIODS, TIMES
from .ha.entity import WpoEntity
from .plan.inputs import convert_centred
from .ha.states import stored_state

_LOGGER = logging.getLogger(__name__)


TRANSITION_MARK = "warm by the day start, cooling from the night start"   # the meaning since 0.28 (attribute)


def _converted(hass, entry) -> dict:
    """Until 0.28 the day/night transition was centred on the start times; since then it ends at the day start and
    begins at the night start. Stored times without the attribute `transition` (saved before) are moved once by half
    the transition, so the ramps stay where they were: {key: time} for the entities to start from."""
    from homeassistant.helpers import entity_registry as er
    reg = er.async_get(hass)

    def stored(platform: str, key: str):
        return stored_state(hass, reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}"))

    olds = {k: stored("time", f"{k}_start") for k in PERIODS}
    if any(st is None for st in olds.values()) or any(st.attributes.get("transition") for st in olds.values()):
        return {}
    try:
        times = {k: time.fromisoformat(st.state) for k, st in olds.items()}
        trans = float(stored("number", "night_transition_min").state)
        red = float(stored("number", "night_reduction").state)
    except (AttributeError, TypeError, ValueError):
        return {}
    new = {f"{k}_start": v for k, v in convert_centred(times, trans, red).items()}
    if new:
        _LOGGER.warning("Day/night start times moved once for the new transition (warm by the day start, cooling from "
                        "the "
                     "night start; it was centred on them), so the ramps stay where they were: %s → %s",
                     {k: f"{t:%H:%M}" for k, t in times.items()}, {k: f"{t:%H:%M}" for k, t in new.items()})
    return new


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    conv = _converted(hass, entry)
    async_add_entities(WpoTime(coord, k, name, default, conv.get(k)) for k, (name, default) in TIMES.items()
                       if k not in ENTRY_SETTING_KEYS)


class WpoTime(WpoEntity, TimeEntity, RestoreEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:clock-outline"

    _attr_extra_state_attributes = {"transition": TRANSITION_MARK}

    def __init__(self, coordinator, key, name, default, converted: time | None = None) -> None:
        super().__init__(coordinator, "time", key, name)
        self._default = time.fromisoformat(default)
        self._converted = converted

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        try:
            v = time.fromisoformat(last.state) if last else self._default
        except ValueError:
            v = self._default
        if self._converted is not None:
            v = self._converted
        self.coordinator.set_setting(self.key, v, replan=False)
        self.coordinator.register_entity(self.key, self)

    @property
    def native_value(self) -> time:
        return self.coordinator.settings[self.key]

    async def async_set_value(self, value: time) -> None:
        self.coordinator.set_setting(self.key, value)
        self.async_write_ha_state()
