"""Buttons: fit now, apply fit, replan now, calibrate the pump."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity

from .entity import WpoEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities([
        WpoButton(c, "fit_now", "Fit now", "mdi:chart-line", lambda c: c.async_fit(apply=None)),
        WpoButton(c, "apply_fit", "Apply fitted parameters", "mdi:check-all", _apply),
        WpoButton(c, "replan_now", "Replan now", "mdi:refresh", lambda c: c.async_replan()),
        WpoButton(c, "calibrate_pump", "Calibrate the pump (at the next off block, mode on)", "mdi:pump", _calibrate),
    ])


async def _calibrate(c) -> None:
    c.request_pump_calibration()


async def _apply(c) -> None:
    if c.apply_fit():
        await c.async_replan()


class WpoButton(WpoEntity, ButtonEntity):
    def __init__(self, coordinator, key, name, icon, action) -> None:
        super().__init__(coordinator, "button", key, name)
        self._attr_icon = icon
        self._action = action

    async def async_press(self) -> None:
        await self._action(self.coordinator)
