"""Fixable repair issues: heishamon_installer_topics offers the HeishaMon setup (heishamon_web.py: turn on Installer
settings and Publish rule executions on HeishaMon, after a confirmation); untested_model_on is confirmed once per Model
(mode on for a Steerable Model not yet tried on a user's unit: heatpump/frequency_report.py), and the confirmation is
stored; no_safety_net too (mode on without the fallback rules on HeishaMon, at the user's own risk:
heatpump/rules_delivery.py); panaproxy_no_safety_net as well: HeishaOpt steers through a PanaProxy only after it
(heatpump/frequency_report.py); every other fixable issue just confirms."""
from __future__ import annotations

from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow

from .const import DOMAIN


class HeishaMonSetupRepair(RepairsFlow):
    """Confirm, then the same as the panel's Settings → Advanced → HeishaMon setup. A fixable issue has no description
    of its own (hassfest): the confirm step shows the problem."""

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
        return self.async_show_form(step_id="confirm",
                                    description_placeholders={"host": host, "problem": self._problem})


class UntestedModelAck(RepairsFlow):
    """"I understand": the warning for this Model is stored as read and not raised again (frequency_report.py)."""

    def __init__(self, model: str = "") -> None:
        self._model = model

    async def async_step_init(self, user_input=None):
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        if user_input is not None:
            entry = next(iter(self.hass.config_entries.async_entries(DOMAIN)), None)
            coord = getattr(entry, "runtime_data", None) if entry is not None else None
            if coord is not None:
                coord.frequency_report.acknowledge_untested(self._model)
            return self.async_create_entry(data={})
        return self.async_show_form(step_id="confirm", description_placeholders={"model": f"WH-{self._model}"})


class NoSafetyNetAck(RepairsFlow):
    """"I understand": running without the fallback rules is stored as read, until the rules have been there."""

    async def async_step_init(self, user_input=None):
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        if user_input is not None:
            entry = next(iter(self.hass.config_entries.async_entries(DOMAIN)), None)
            coord = getattr(entry, "runtime_data", None) if entry is not None else None
            if coord is not None:
                coord.rules.no_net_ack = True
                coord.save_soon()
            return self.async_create_entry(data={})
        return self.async_show_form(step_id="confirm")


class PanaProxyRiskAck(RepairsFlow):
    """"I understand": steering through a PanaProxy, without a fallback, starts only after this."""

    async def async_step_init(self, user_input=None):
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        if user_input is not None:
            entry = next(iter(self.hass.config_entries.async_entries(DOMAIN)), None)
            coord = getattr(entry, "runtime_data", None) if entry is not None else None
            if coord is not None:
                coord.frequency_report.acknowledge_risk()
            return self.async_create_entry(data={})
        return self.async_show_form(step_id="confirm")


async def async_create_fix_flow(hass, issue_id: str, data: dict | None) -> RepairsFlow:
    if issue_id == "heishamon_installer_topics":
        return HeishaMonSetupRepair(str((data or {}).get("problem") or ""))
    if issue_id == "untested_model_on":
        return UntestedModelAck(str((data or {}).get("model") or ""))
    if issue_id == "no_safety_net":
        return NoSafetyNetAck()
    if issue_id == "panaproxy_no_safety_net":
        return PanaProxyRiskAck()
    return ConfirmRepairFlow()
