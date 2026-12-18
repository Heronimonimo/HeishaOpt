"""Common base entity."""
from __future__ import annotations

import time as _time

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from ..config import CFG
from ..const import DOMAIN, NAME, is_expert
from ..coordinator import WpoCoordinator
from ..heatpump.unit_live import _integration_version

ATTR_WRITE_S = CFG["timing"]["attr_write_s"]   # unchanged state: new attributes at most this often


class WpoEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinator: WpoCoordinator, platform: str, key: str, name: str) -> None:
        self.coordinator = coordinator
        self.key = key
        self._attr_name = name
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        # stable entity ids so the supplied dashboard works: number.wpo_target_temp etc.
        self.entity_id = f"{platform}.wpo_{key}"
        if is_expert(key):
            self._attr_entity_registry_visible_default = False
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, coordinator.entry.entry_id)},
                                            name=NAME, manufacturer=NAME, model="planner",
                                            sw_version=_integration_version())   # the version on the device page


class WpoListeningEntity(WpoEntity):
    """Entity that refreshes when the coordinator has new results: at once when its state changes, otherwise
    (only attributes changed) at most every ATTR_WRITE_S. The coordinator notifies with every heat-pump reading
    (~5 s); writing each time filled the recorder and every open dashboard with diagnostics."""

    _last_state: object = None
    _last_write: float = 0.0

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.add_listener(self._refresh))

    @callback
    def _refresh(self) -> None:
        now = _time.monotonic()
        try:
            state = self.state
        except Exception:  # noqa: BLE001 - the write reports it
            state = None
        if state != self._last_state or now - self._last_write >= ATTR_WRITE_S:
            self._last_state, self._last_write = state, now
            self.async_write_ha_state()
