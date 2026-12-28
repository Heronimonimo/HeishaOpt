"""Buttons: fit now, apply fit, replan now, calibrate the pump, the pump's max duty mode, share heat pump data, resume
steering."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .ha.entity import WpoEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities([
        WpoButton(c, "fit_now", "Fit now", "mdi:chart-line", _fit),
        WpoButton(c, "apply_fit", "Apply fitted parameters", "mdi:check-all", _apply),
        WpoButton(c, "replan_now", "Replan now", "mdi:refresh", _replan),
        WpoButton(c, "calibrate_pump", "Calibrate the pump (turns the compressor off for about 15 minutes; mode on)",
                  "mdi:pump", _calibrate),
        WpoButton(c, "pump_max_duty_mode", "Switch the pump to max duty mode (HeishaMon SET42)", "mdi:pump",
                  _pump_mode),
        WpoButton(c, "report_model_accuracy", "Share heat pump data", "mdi:clipboard-check-outline", _report),
        WpoButton(c, "resume_steering", "Resume steering", "mdi:play-circle-outline", _resume),
    ])


async def _resume(c) -> None:
    """End every pause after a change by someone else at once (#60): the steering sends the plan's values again."""
    import time
    if not c.live.controller.paused:
        raise HomeAssistantError("Steering is not paused")
    c.live.controller.resume(time.time())
    c.live.update_target()


# A second press while the first still runs is refused with a message the frontend shows (issue #6); the state
# change itself shows at once in sensor.wpo_activity.
async def _fit(c) -> None:
    if c.activity.running("fit"):
        raise HomeAssistantError(f"A fit is already running (since {c.activity.since('fit')}); see sensor.wpo_activity")
    await c.local_fit.async_fit(apply=None)


async def _replan(c) -> None:
    if c._lock.locked() and getattr(c.planner, "_replan_waiting", False):
        raise HomeAssistantError("A plan is being made and one more is already queued")
    await c.planner.async_replan()


async def _calibrate(c) -> None:
    if c.pump.pump_cal is not None:
        raise HomeAssistantError(f"The pump calibration is already running: {c.pump.pump_cal_msg}")
    if c.pump.pump_cal_asked:
        raise HomeAssistantError(f"The pump calibration is already requested: {c.pump.pump_cal_msg}")
    c.pump.request_pump_calibration()
    if not c.pump.pump_cal_asked:                           # refused (sources missing): say why
        raise HomeAssistantError(f"Pump calibration not started: {c.pump.pump_cal_msg}")


async def _pump_mode(c) -> None:
    """Switch HeishaMon's pump flow rate mode from ΔT to maximum duty (SET42), once, at the owner's press (#72)."""
    try:
        await c.pump.async_pump_max_duty_mode()
    except ValueError as err:
        raise HomeAssistantError(f"Pump mode not switched: {err}") from err


async def _report(c) -> None:
    """Share heat pump data (opt-in): a notification with the prefilled GitHub issue link and the text it holds
    (accuracy numbers, frequency limits, the Model and the version; no location, no raw data). The user reviews and
    submits it."""
    from homeassistant.components import persistent_notification
    from .ha.model_report import heat_pump_report
    r = heat_pump_report(c)
    if not r["url"]:
        raise HomeAssistantError("Nothing to share yet: HeishaOpt needs a day of heating to compare with the "
                                 "fitted model, or enough "
                                 "running hours in the history")
    persistent_notification.async_create(
        c.hass, "Thank you! [Open the prefilled Heat pump report on GitHub](" + r["url"]
                                         + ") , review it and submit it "
        "yourself (a GitHub account is needed). It holds only the numbers below, the Model and the HeishaOpt version "
        "(no location, no entity names, no raw data; https://heronimonimo.github.io/HeishaOpt/model-reports/):\n\n"
                                         + r["text"],
        title="HeishaOpt: share heat pump data", notification_id="wp_optimizer_model_report")


async def _apply(c) -> None:
    if c.local_fit.apply_fit():
        await c.planner.async_replan()


class WpoButton(WpoEntity, ButtonEntity):
    def __init__(self, coordinator, key, name, icon, action) -> None:
        super().__init__(coordinator, "button", key, name)
        self._attr_icon = icon
        self._action = action

    async def async_press(self) -> None:
        await self._action(self.coordinator)
