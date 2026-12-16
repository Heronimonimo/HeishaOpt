"""Fixable repair issues: heishamon_installer_topics offers the HeishaMon setup (heishamon_web.py: turn on Installer settings
and Publish rule executions on HeishaMon, after a confirmation); every other fixable issue just confirms."""
from __future__ import annotations

from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow

from .const import DOMAIN


class HeishaMonSetupRepair(RepairsFlow):
    """Confirm, then the same as the panel's Settings → Advanced → HeishaMon setup. A fixable issue has no description of its own (hassfest):
    the confirm step shows the problem."""

    def __init__(self, problem: str = "") -> None:
        self._problem = problem or "HeishaMon's Installer settings topics are missing"

    async def async_step_init(self, user_input=None):
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        from .heatpump import heishamon_web
        entry = next(iter(self.hass.config_entries.async_entries(DOMAIN)), None)
        host = heishamon_web.heishamon_host(self.hass, entry) if entry is not None else None
        if not host:
            return self.async_abort(reason="no_host")
        if user_input is not None:
            try:
                res = await heishamon_web.enable(heishamon_web.HmClient(self.hass, host))
            except heishamon_web.HmError as err:
                return self.async_abort(reason="heishamon_failed", description_placeholders={"error": str(err)})
            if res["not_on"] or res["unknown"]:
                return self.async_abort(reason="heishamon_partial",
                                        description_placeholders={"result": heishamon_web.result_text(res)})
            return self.async_create_entry(data={})
        return self.async_show_form(step_id="confirm", description_placeholders={"host": host, "problem": self._problem})


async def async_create_fix_flow(hass, issue_id: str, data: dict | None) -> RepairsFlow:
    if issue_id == "heishamon_installer_topics":
        return HeishaMonSetupRepair(str((data or {}).get("problem") or ""))
    return ConfirmRepairFlow()
