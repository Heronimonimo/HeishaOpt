"""The room stays too cold while the heat pump does not heat the house (coord.cold_room; a part of WpoCoordinator,
part.py): a repair issue and a line in the sensor health, in mode on only (owner, 29 Dec 2026; #170: the heating was
off for a day and HeishaOpt said "ok"). After cold_room.after_s below the hard minimum without heating; a short dip, or
a cold day on which the heat pump does heat, gives none. Both go away once it heats the house or the room is warm
enough."""
from __future__ import annotations

import logging
from datetime import datetime

from homeassistant.core import callback

from ..config import CFG
from ..const import DOMAIN, PERIODS, SRC_HP_SWITCH, SRC_OPERATING_MODE, SRC_ROOM
from ..ha.states import _float
from ..part import Part
from ..plan.inputs import band_at
from .dhw_only import DHW_ONLY, mode_number

_LOGGER = logging.getLogger(__name__)
AFTER_S = float(CFG["cold_room"]["after_s"])
ISSUE = "cold_room"
HEATS = (0, 2, 4, 6)                           # TOP4: the operating modes that can heat the house


class ColdRoom(Part):
    def __init__(self, coord) -> None:
        super().__init__(coord)
        self.since: float | None = None        # below the hard minimum without heating since
        self.reason: str | None = None         # the alert is on, and why the house is not heated

    @callback
    def update(self, now: float, running: bool) -> None:
        room = _float(self.hass, self.coord.sources.get(SRC_ROOM))
        if room is None and self.since is not None:
            return                             # the room not known for a moment: nothing changes
        hard = band_at(datetime.fromtimestamp(now).astimezone(), self.settings, PERIODS)[3]
        second = self.coord.planner.boiler_now()
        heated = (running and not self.coord.live.dhw_now) or bool(second and second["on"])
        if room is None or room >= hard or heated or not self.coord.frequency_report.steering_live():
            self.since = None
            self._show(None)
            return
        self.since = now if self.since is None else self.since
        if now - self.since >= AFTER_S:
            self._show(self._why(now), room, hard)

    def _why(self, now: float) -> str:
        """Why the heat pump does not heat the house, as far as HeishaOpt can tell."""
        states, src = self.hass.states, self.coord.sources
        switch = states.get(src.get(SRC_HP_SWITCH) or "")
        mode = states.get(src.get(SRC_OPERATING_MODE) or "")
        n = mode_number(None if mode is None else mode.state)
        paused = self.coord.live.controller.is_paused
        guard = (self.coord.planner.current_step() or {}).get("guard") or ""
        if (error := self.coord.errors.state(now)) != "ok":
            return f"the heat pump reports error {error}"
        if switch is not None and str(switch.state).lower() == "off":
            return "the heat pump is switched off"
        if n == DHW_ONLY:
            return "the heat pump is on DHW only"
        if n is not None and n not in HEATS:
            return "the heat pump is set to cooling"
        if self.settings.get("test_mode"):
            return "the test mode is on"
        if paused(now, "target") or paused(now, "hp"):
            return "steering is paused after a change by someone else"
        if self.coord.live.dhw_now:
            return "the heat pump is heating the tank for hot water"
        if self.coord.planner.plan_stale():
            return "there is no valid plan"
        if guard.startswith("power limit"):
            return "the power limit leaves too little for the heat pump"
        return "not known, the heat pump does not start"

    def note(self) -> str | None:
        """The line for the sensor health."""
        return self.reason and f"room too cold and the house is not heated: {self.reason}"

    def _show(self, reason: str | None, room: float = 0.0, hard: float = 0.0) -> None:
        if reason == self.reason:
            return
        self.reason = reason
        if reason:
            _LOGGER.warning("Room %.1f °C, below the hard minimum of %.1f °C, and the house is not heated: %s",
                            room, hard, reason)
        try:
            from homeassistant.helpers import issue_registry as ir
            if reason is None:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE)
                return
            ir.async_create_issue(self.hass, DOMAIN, ISSUE, is_fixable=False, is_persistent=False,
                                  severity=ir.IssueSeverity.ERROR, translation_key=ISSUE,
                                  translation_placeholders={"room": f"{room:.1f}", "minimum": f"{hard:.1f}",
                                                            "reason": reason})
        except Exception as err:  # noqa: BLE001 - a notice only: never break the control tick
            _LOGGER.debug("cold room issue: %s", err)
