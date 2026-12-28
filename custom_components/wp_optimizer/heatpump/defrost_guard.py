"""The alternative-sensor boost's gate: it may only be on while HeishaMon runs HeishaOpt's defrost guard for this Model
and the current alternative-sensor offset and slope (heatpump/heishamon_rules.py). A part of WpoCoordinator (part.py).

* Switching *Use the alternative outdoor sensor* (the panel's Settings → Advanced; before step 8 switch.wpo_use_alt) on
  reads HeishaMon's rules first (read-only
  ``GET http://<HeishaMon>/rules``; HeishaMon's address from the option *HeishaMon address*, else the HeishaMon device's
  configuration URL in the device registry). Guard missing or outdated, HeishaMon unreachable or its address unknown,
  or a Model without a known deice line: the switch stays off, the frontend shows why (HomeAssistantError) and the
  repair issue ``alt_sensor_no_defrost_guard`` gives the reason and the rules to paste.
* While the boost is on: checked after a start, daily and after a change of the offset or slope. The guard gone or
  outdated (or the Model without a deice line): the boost is switched off at once (the setting off, and HeishaMon's
  alternative sensor back to normal through the HeishaMon integration's switch), logged, and the repair issue raised.
  HeishaMon unreachable: a warning (the repair issue) and a retry after an hour; after FAIL_LIMIT failed checks in a
  row the boost is switched off.
* All of this only for a sensor that reads with an offset (live.alt_boost: measured, or filled in). Until one is seen
  the sensor counts as a normal outdoor sensor: no guard asked, nothing switched. Seen while on: checked at once.
* HeishaOpt never writes to HeishaMon's rules here, and never steers defrosts."""
from __future__ import annotations

import asyncio
import logging
import time as _time

from homeassistant.core import callback

from . import heishamon_rules as HR
from ..models import catalogue as CAT
from ..config import CFG
from ..const import DOMAIN, SRC_ALT, SRC_MODEL, SRC_TANK_TARGET, SRC_TARGET_SET
from ..ha.panaproxy import NO_RULES
from ..part import Part

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
_R = CFG["heishamon_rules"]
HTTP_TIMEOUT_S = float(CFG["heishamon_web"]["timeout_s"])   # s: GET /rules on HeishaMon
START_DELAY_S = float(_R["start_delay_s"])     # s: the first check after a start (boost on)
CHECK_HOUR, CHECK_MINUTE = int(_R["check_hour"]), int(_R["check_minute"])   # the daily check (local time)
RETRY_S = float(_R["retry_s"])                 # s: unreachable while on: next try
FAIL_LIMIT = int(_R["fail_limit"])             # failed checks in a row → the boost off
SETTINGS_DELAY_S = float(_R["settings_delay_s"])
ISSUE = "alt_sensor_no_defrost_guard"
OPT_HOST = HR.OPT_HOST
# what the user does, per status
ACTION = {
    "missing": "Paste HeishaOpt's rules with the defrost guard (in this repair issue, and in the HeishaOpt panel → "
               "Settings → Advanced) into "
               "HeishaMon (its web page → Rules), press Save Rules (or let HeishaOpt install them: the same place, "
               "Install on HeishaMon), then switch "
               "*Use the alternative outdoor sensor* on again. Other rules of your own can stay; HeishaOpt's use "
               "timers 91-95.",
    "outdated": "Replace HeishaOpt's part of HeishaMon's rules (from the block `on heishaopt_r…` to the block "
                "`on curveTarget`) with HeishaOpt's rules with the defrost guard (in this repair issue, and in the "
                "HeishaOpt panel → "
                "Settings → advanced; HeishaMon's web page → Rules, Save Rules), then switch *Use "
                "the alternative outdoor sensor* on again.",
    "unreachable": "Check that HeishaMon answers at {url} (its web page → Rules), or set its address under Settings → "
                   "Devices & services → HeishaOpt → Reconfigure → More settings → HeishaMon address; then switch the "
                   "boost on again.",
    "unknown": "Set HeishaMon's address (e.g. 192.168.1.50) under Settings → Devices & services → HeishaOpt → "
               "Reconfigure → More settings → HeishaMon address, then switch *Use the alternative outdoor sensor* on "
               "again.",
    "unavailable": "The boost cannot be used with this heat pump until its defrost condition is known (a hardware "
                   "file contribution, see the README).",
}



class DefrostGuard(Part):
    """WpoCoordinator's defrost-guard check and the alternative-sensor boost's gate."""

    def __init__(self, coord) -> None:
        super().__init__(coord)
        self.guard: dict = {"status": "unknown", "reason": "not checked yet", "checked_at": None, "fails": 0,
                            "host": None, "host_from": None, "marker": None, "marker_found": None, "refused": None,
                            "boost_off": None}
        self._guard_rules: HR.Rules | None = None
        self._boost_asked = False       # the boost was refused for its guard: the rules to install hold it from then on
        self._guard_lock = asyncio.Lock()
        self._guard_retry = None
        self._guard_soon = None
        # tests: async (url) -> page text; else the shared HeishaMon client (_rules_http_get)
        self._rules_get = None

    # ------------------------------------------------------------------------------------------- inputs of the check
    def guard_rules(self, guard: bool | None = None) -> tuple[HR.Rules | None, str | None]:
        """The rules HeishaOpt wants on HeishaMon now, or why there are none. guard: with the defrost guard (this
        Model's deice values, the current offset and slope); None: only when the alternative-sensor boost is on, or was
        just refused because its guard is not there (owner, 25 Dec 2026). Without it: the fallback alone, for every
        Model."""
        if getattr(self.coord, "panaproxy", None) is not None:
            return None, NO_RULES
        if guard is None:
            guard = (bool(self.settings.get("use_alt")) or self._boost_asked) and self.coord.live.alt_boost()
        try:
            self.coord.local_fit.resolve_model()
        except Exception:  # noqa: BLE001 - the stored table key is used then
            pass
        code = getattr(self.coord.local_fit, "model_code", None)
        cond = (CAT.entry_for(code) or {}).get("deice")      # the catalogue: the service manual's defrost condition
        # learned, else the settings (a learned change: rules outdated)
        a, b, _src = self.coord.live.alt_params()
        v, why = HR.guard_values(code, cond, a, b) if guard else HR.fallback_values(code, a, b)
        if v is None:
            return None, why
        duty = getattr(self.coord.pump, "pump_base", None)
        # with a tank and its Tank target source the fallback sets the Normal tank target back (Plan hot water,
        # ADR-0012)
        tank = (self.settings.get("tank_target_normal") if (self.coord.sources or {}).get(SRC_TANK_TARGET)
                and self.coord.local_fit.tank_present() else None)
        curve, known = self.coord.heat_curve.rules_curve()         # the fallback follows this curve, from the rules
        rules = HR.generate(v, int(duty) if isinstance(duty, (int, float)) and duty > 0 else None,
                            None if tank is None else float(tank), curve,
                            float(self.settings["flow_max"]) - self.coord.heishamon.buffer_offset(), known,
                            self.coord.hot_water.park.normal if self.settings.get("control_dhw_only")
                            and self.coord.local_fit.tank_present() else None, guard=guard,
                            alt_back=self.coord.live.alt_boost(),
                            frost=bool(self.settings.get("frost_valve_guard")))
        if guard:
            self._guard_rules = rules
        return rules, None

    def _heishamon_config_urls(self) -> list[str]:
        """The configuration URLs of the HeishaMon devices behind the heat-pump sources (device registry)."""
        out: list[str] = []
        try:
            from homeassistant.helpers import device_registry as dr, entity_registry as er
            ereg, dreg = er.async_get(self.hass), dr.async_get(self.hass)
            raw = getattr(self.coord, "_sources", None) or {}
            entries = set()
            for key in (SRC_ALT, SRC_TARGET_SET, SRC_MODEL):
                e = ereg.async_get(raw.get(key) or "") if raw.get(key) else None
                if e is None:
                    continue
                if e.device_id:
                    d = dreg.async_get(e.device_id)
                    if d is not None and d.configuration_url:
                        out.append(str(d.configuration_url))
                if e.config_entry_id:
                    entries.add(e.config_entry_id)
            for ce in entries:
                for d in dr.async_entries_for_config_entry(dreg, ce):
                    if d.configuration_url:
                        out.append(str(d.configuration_url))
        except Exception as err:  # noqa: BLE001 - then only the option
            _LOGGER.debug("HeishaMon configuration URL not found: %s", err)
        return out

    def heishamon_host(self) -> tuple[str | None, str]:
        return HR.pick_host((self.entry.options or {}).get(OPT_HOST), self._heishamon_config_urls())

    async def _rules_http_get(self, url: str) -> str:
        """The /rules page through the shared HeishaMon client (heishamon_web.HmClient: the same GET /rules and
        POST /saverules as HeishaMon's own editor and the rules install)."""
        from .heishamon_web import HmClient, HmError
        base = HR.base_url(url)
        try:
            return await HmClient(self.hass, base).get_text("/rules")
        except HmError as err:
            raise HR.RulesFetchError(str(err)) from err

    # -------------------------------------------------------------------------------------------------- the check
    async def async_guard_check(self, why: str) -> dict:
        """Check HeishaMon's rules now; the result in self.guard (status ok / outdated / missing / unreachable /
        unknown / unavailable)."""
        async with self._guard_lock:
            want, no_rules = self.guard_rules(guard=True)
            g = self.guard
            g.update(checked_at=_time.time(), check_why=why, marker=want.marker if want else None, marker_found=None)
            if want is None:
                g.update(status="unavailable", reason=no_rules, host=None, host_from=None)
                return g
            base, src = self.heishamon_host()
            g.update(host=HR.redact(base), host_from=src)
            if base is None:
                g.update(status="unknown", reason="HeishaMon's address is not known (no option *HeishaMon address* and "
                                                  "no configuration URL on the HeishaMon device)")
                return g
            url = HR.rules_url(base)
            try:
                page = await asyncio.wait_for((self._rules_get or self._rules_http_get)(url), HTTP_TIMEOUT_S + 2)
                text = HR.extract_rules(page)
            except Exception as err:  # noqa: BLE001 - any failure to read is 'unreachable'
                msg = (str(err) or type(err).__name__).replace(url, HR.redact(url) or "")
                g.update(status="unreachable", reason=f"HeishaMon's rules could not be read at {HR.redact(url)}: {msg}")
                return g
            res = HR.check(text, want)
            g.update(status=res.status, reason=res.text(), marker_found=res.marker_found)
            return g

    def _guard_not_needed(self) -> bool:
        """The sensor has no offset: a normal outdoor sensor, so no guard (and no repair issue about one)."""
        if self.coord.live.alt_boost():
            return False
        self.guard.update(status="normal", reason="no offset seen: the alternative sensor counts as a normal outdoor "
                          "sensor", fails=0, refused=None, marker=None, marker_found=None)
        self._guard_clear()
        return True

    def _guard_message(self) -> str:
        g = self.guard
        return (f"{g.get('reason')}. " + ACTION.get(g.get("status"), "").format(url=g.get("host") or "?")).strip()

    def _guard_issue(self, severity: str = "error") -> None:
        from homeassistant.helpers import issue_registry as ir
        g, r = self.guard, self._guard_rules
        rules = ("HeishaOpt's rules for HeishaMon (" + (r.marker if r else "") + "):\n\n```\n" + r.text + "```"
                 if r is not None and g.get("status") != "unavailable" else "")
        ir.async_create_issue(self.hass, DOMAIN, ISSUE, is_fixable=False, is_persistent=False,
                              severity=ir.IssueSeverity.ERROR if severity == "error" else ir.IssueSeverity.WARNING,
                              translation_key=ISSUE,
                              translation_placeholders={"status": str(g.get("status")), "reason": str(g.get("reason")),
                                                        "action": ACTION.get(g.get("status"), "").format(
                                                            url=g.get("host") or "?"),
                                                        "rules": rules})

    def _guard_clear(self) -> None:
        from homeassistant.helpers import issue_registry as ir
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE)

    async def async_use_alt_gate(self) -> str | None:
        """Before switching the boost on: None when allowed, else the message why not (the repair issue is raised)."""
        if self._guard_not_needed():
            self.coord._notify()
            return None
        await self.async_guard_check("switching the boost on")
        self._boost_asked = self.guard["status"] not in ("ok", "unavailable")
        if self.guard["status"] == "ok":
            self.guard.update(fails=0, refused=None)
            self._guard_clear()
            self.coord._notify()
            return None
        msg = "The alternative-sensor boost stays off: " + self._guard_message()
        self.guard["refused"] = msg
        _LOGGER.warning("%s", msg)
        self._guard_issue("error")
        self.coord._notify()
        return msg

    async def async_boost_off(self, why: str) -> None:
        """Switch the boost off: the setting off and HeishaMon's alternative sensor back to normal (when on)."""
        if self.settings.get("use_alt"):
            self.coord.set_setting("use_alt", False)
            persist = getattr(self.coord, "persist_option_setting", None)
            if persist is not None:                   # a Configure setting since step 8: off in the entry too
                persist("use_alt", False)
            ent = getattr(self.coord, "_entities", {}).get("use_alt")
            if ent is not None:
                try:
                    ent.async_write_ha_state()
                except Exception:  # noqa: BLE001 - the entity may not be added yet
                    pass
        self.guard["boost_off"] = {"at": _time.time(), "why": why}
        eid = (getattr(self.coord, "_sources", None) or {}).get(SRC_ALT)
        st = self.hass.states.get(eid) if eid else None
        dom = eid.split(".", 1)[0] if eid else ""
        _LOGGER.warning("Alternative-sensor boost switched off: %s", why)
        if st is not None and str(st.state) == "on" and dom in ("switch", "input_boolean"):
            self.coord.alt_on_by_us = False
            self.coord.heishamon.writes.add(_time.time(), "alt")
            self.coord.save_soon()
            _LOGGER.warning("Alternative outdoor sensor switched back to normal (%s)", eid)
            await self.hass.services.async_call(dom, "turn_off", {"entity_id": eid}, blocking=True)
        self.coord._notify()

    async def async_guard_periodic(self, why: str) -> None:
        """A check while the boost is on (start-up, daily, retry, offset/slope changed)."""
        if self._guard_retry and why != "retry":
            self._guard_retry()                    # this check replaces the pending retry
        self._guard_retry = None
        if not self.settings.get("use_alt") or self._guard_not_needed():
            return
        g = await self.async_guard_check(why)
        st = g["status"]
        if st == "ok":
            if g.get("fails"):
                _LOGGER.info("HeishaMon's defrost guard confirmed again (%s)", why)
            g.update(fails=0, refused=None)
            self._guard_clear()
        elif st == "unreachable":
            g["fails"] = int(g.get("fails") or 0) + 1
            if g["fails"] >= FAIL_LIMIT:
                g["reason"] += f" ({g['fails']} checks in a row)"
                self._guard_issue("error")
                await self.async_boost_off(f"the defrost guard on HeishaMon could not be checked {g['fails']} times in "
                                           f"a row: {g['reason']}")
            else:
                g["reason"] += f" (check {g['fails']} of {FAIL_LIMIT}: the boost stays on, next try in " \
                               f"{RETRY_S / 60:.0f} min)"
                _LOGGER.warning("Defrost guard check (%s): %s", why, g["reason"])
                self._guard_issue("warning")
                self._schedule_retry()
        else:                                     # missing, outdated, unknown address, no deice line: off at once
            self._guard_issue("error")
            self._boost_asked = st != "unavailable"    # the rules to install hold the guard
            await self.async_boost_off(f"{why}: {g['reason']}")
        self.coord._notify()

    # ----------------------------------------------------------------------------------------------------- timers
    def _schedule_retry(self) -> None:
        from homeassistant.helpers.event import async_call_later
        if self._guard_retry:
            self._guard_retry()
        self._guard_retry = async_call_later(self.hass, RETRY_S, self._guard_timer("retry"))

    def _guard_timer(self, why: str):
        async def _run(_now=None) -> None:
            await self.async_guard_periodic(why)
        return _run

    def guard_start(self) -> None:
        """At start-up (the boost restored on: checked after START_DELAY_S) and daily."""
        from homeassistant.helpers.event import async_call_later, async_track_time_change
        self.coord._unsubs.append(async_call_later(self.hass, START_DELAY_S, self._guard_timer("start-up")))
        self.coord._unsubs.append(async_track_time_change(self.hass, self._guard_timer("daily check"), hour=CHECK_HOUR,
                                                    minute=CHECK_MINUTE, second=0))

        def _cancel() -> None:
            for t in (self._guard_retry, self._guard_soon):
                if t:
                    t()
            self._guard_retry = self._guard_soon = None
        self.coord._unsubs.append(_cancel)

    @callback
    def guard_settings_changed(self) -> None:
        """The alternative sensor's offset or slope changed: with the boost on, check again shortly (the rules carry
        them; both are usually changed together)."""
        if not self.settings.get("use_alt"):
            return
        from homeassistant.helpers.event import async_call_later
        if self._guard_soon:
            self._guard_soon()
        self._guard_soon = async_call_later(self.hass, SETTINGS_DELAY_S, self._guard_timer("offset or slope changed"))

    # -------------------------------------------------------------------------------------------------- reporting
    def guard_info(self) -> dict:
        """For sensor.wpo_alt_sensor (defrost_guard) and the panel: small, no rules text."""
        from homeassistant.util import dt as dt_util
        g = self.guard
        at = g.get("checked_at")
        off = g.get("boost_off")
        return {"status": g.get("status"), "reason": g.get("reason"),
                "checked_at": dt_util.utc_from_timestamp(at).isoformat() if at else None,
                "failed_checks": g.get("fails", 0), "heishamon": g.get("host"), "heishamon_from": g.get("host_from"),
                "rules_version": g.get("marker"), "rules_found": g.get("marker_found"), "refused": g.get("refused"),
                "boost_switched_off": {"at": dt_util.utc_from_timestamp(off["at"]).isoformat(), "why": off["why"]}
                if off else None}

    def guard_panel(self) -> dict:
        """guard_info plus the rules to paste (the panel's copy box)."""
        try:
            r, _ = self.guard_rules()
        except Exception:  # noqa: BLE001 - the panel shows the status only
            r = None
        return {**self.guard_info(), "rules": r.text if r else None, "marker": r.marker if r else None}
