"""Buttons: fit now, apply fit, replan now, calibrate the pump, export hardware data."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .entity import WpoEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities([
        WpoButton(c, "fit_now", "Fit now", "mdi:chart-line", _fit),
        WpoButton(c, "apply_fit", "Apply fitted parameters", "mdi:check-all", _apply),
        WpoButton(c, "replan_now", "Replan now", "mdi:refresh", _replan),
        WpoButton(c, "calibrate_pump", "Calibrate the pump (at the next off block, mode on)", "mdi:pump", _calibrate),
        WpoButton(c, "export_hardware_data", "Export hardware data", "mdi:export", _export),
    ])


# A second press while the first still runs is refused with a message the frontend shows (issue #6); the state
# change itself shows at once in sensor.wpo_activity.
async def _fit(c) -> None:
    if c.activity.running("fit"):
        raise HomeAssistantError(f"A fit is already running (since {c.activity.since('fit')}); see sensor.wpo_activity")
    await c.async_fit(apply=None)


async def _replan(c) -> None:
    if c._lock.locked() and getattr(c, "_replan_waiting", False):
        raise HomeAssistantError("A plan is being made and one more is already queued")
    await c.async_replan()


async def _calibrate(c) -> None:
    if c.pump_cal is not None:
        raise HomeAssistantError(f"The pump calibration is already running: {c.pump_cal_msg}")
    if c.pump_cal_asked:
        raise HomeAssistantError(f"The pump calibration is already requested: {c.pump_cal_msg}")
    c.request_pump_calibration()
    if not c.pump_cal_asked:                           # refused (sources missing): say why
        raise HomeAssistantError(f"Pump calibration not started: {c.pump_cal_msg}")


async def _export(c) -> None:
    """The hardware-data export (issue #9) as a persistent notification: review it, then paste it into the
    'Hardware data' issue form. Aggregated values only."""
    from homeassistant.components import persistent_notification
    text = await c.async_hardware_export()
    persistent_notification.async_create(
        c.hass, "Review this draft, then paste it into the 'Hardware data' issue form on "
        "github.com/Heronimonimo/HeishaOpt (it holds aggregated values per outdoor point only):\n\n```yaml\n"
        f"{text}```", title="HeishaOpt hardware-data export", notification_id="wp_optimizer_hardware_export")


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
