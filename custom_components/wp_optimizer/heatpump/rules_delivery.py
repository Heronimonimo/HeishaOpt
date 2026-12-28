"""HeishaOpt's rules on HeishaMon: delivery and a read-only conflict check (refactor step 8).

The rules text comes from heishamon_rules.generate (via the coordinator's guard_rules: the fallback, with the user's
pump duty; with the alternative-sensor boost also the defrost guard with this Model's deice values, the offset and
slope). This module never generates rules itself.

* Delivery: the panel's Settings → Advanced → *HeishaMon rules* shows them to copy and paste; the service
  ``wp_optimizer.heishamon_rules`` returns them; docs/heishamon-rules.md explains the blocks.
* Install on HeishaMon (opt-in, never automatic): ``GET /rules`` first. Empty or only HeishaOpt's own (older) rules:
  replaced after a confirmation. Other rules present: the user confirms *back up and overwrite*, or does nothing (no
  merging). A backup of what was there goes into the HA config directory with a timestamp. Then ``POST /saverules``
  (as HeishaMon's own editor: ``rules=<text>`` url-encoded), and a read-back of ``/rules`` (HeishaMon falls back to the
  old rules when the new ones do not parse) and its retained MQTT topic ``<base>/rules/state`` (1: rules running).
* Read-only check (after a start and daily): ``GET /rules``; a repair when HeishaOpt's rules are there but out of date
  (while the boost is on heatpump/defrost_guard.py raises its own issue), and one listing rule blocks of the user's own
  that write commands HeishaOpt steers (they would fight over the heat pump). With *Plan hot water* on (ADR-0012 stage
  4) the Tank target (SetDHWTemp) and Force DHW (SetForceDHW) count as steered too, and HeishaOpt's rules without the
  fallback's Normal tank target step raise their own issue. Out of date is also a fallback without HeishaOpt's heating
  curve (HR.curve_fallback), with the boost on too: the guard's check does not look at the fallback.
* No safety net (owner, 25 Dec 2026): steering is allowed without HeishaOpt's rules on HeishaMon, at the user's own
  risk, but the user must know. Mode on without them raises a repair issue the user confirms once (repairs.py; stored).
  Rules seen there clear it and the confirmation, so rules that are gone later warn again."""
from __future__ import annotations

from ..config import CFG

import asyncio
import logging
import time as _time

from . import heishamon_rules as HR
from ..ha.panaproxy import NO_RULES

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")

ISSUE_OUTDATED = "heishamon_rules_outdated"
ISSUE_CONFLICT = "heishamon_rules_conflict"
ISSUE_TANK = "heishamon_rules_tank"
ISSUE_MODE = "heishamon_rules_mode"
ISSUE_FROST = "heishamon_rules_frost"
ISSUE_FROST_PANA = "panaproxy_no_frost_guard"      # its text with a PanaProxy: no rules to install there
ISSUE_NO_NET = "no_safety_net"
START_DELAY_S = CFG["heishamon_web"]["rules_start_delay_s"]   # s: the first read-only check after a start
# s: after mode on, time to install the rules before the warning
NO_NET_DELAY_S = CFG["heishamon_web"]["no_net_delay_s"]
CHECK_HOUR, CHECK_MINUTE = CFG["heishamon_rules"]["check_hour"], CFG["heishamon_web"]["rules_check_minute"]
# s: HeishaMon parses saved rules on its next loop (timerqueue 0 s); then read back
APPLY_WAIT_S = CFG["heishamon_web"]["rules_apply_wait_s"]
STATE_WAIT_S = CFG["heishamon_web"]["rules_state_wait_s"]   # s: wait for the retained rules/state message

# HeishaMon commands HeishaOpt steers through the HeishaMon integration (or its own rules do): other rules writing
# them fight over the heat pump
STEERED = {"@setz1heatrequesttemperature": "water target", "@setheatpump": "heat pump on/off",
           "@setmaxpumpduty": "max pump duty", "@setaltexternalsensor": "alternative outdoor sensor",
           "@setroomheaterstate": "backup heater block", "@setheateronoutdoortemp": "heater on outdoor temperature",
           "@setforcedefrost": "forced defrost", "@setcurves": "heating curve"}
# ... and with Plan hot water on (ADR-0012 stage 4): rules of your own that set the tank fight its planned runs
STEERED_TANK = {"@setdhwtemp": "tank target", "@setforcedhw": "Force DHW"}
# ... and with DHW only between runs on (dhw_only.py)
STEERED_MODE = {"@setoperationmode": "operating mode"}
# ... and with the frost valve guard in the rules (#143)
STEERED_FROST = {"@setpump": "water pump"}


def own_names(want: HR.Rules) -> set[str]:
    """The block names HeishaOpt's rules use (System#Boot, calcReal, deice, timers 91-98, ...)."""
    blocks, _ = HR._blocks(HR.tokens(want.text))
    return {n for n, _b in blocks}


def _conflicts(blocks: list, own: set[str], tank: bool, mode: bool, frost: bool) -> list[dict]:
    """The blocks of the user's own (not in own) that write commands HeishaOpt steers: [{block, writes}]. tank: the
    tank's commands too (*Plan hot water* on); mode: the operating mode too; frost: the water pump too."""
    steered = {**STEERED, **(STEERED_TANK if tank else {}), **(STEERED_MODE if mode else {}),
               **(STEERED_FROST if frost else {})}
    out = []
    for n, body in blocks:
        cmds = sorted({steered[t] for t in body.split(" ") if t in steered})
        if cmds and n not in own and not HR.MARKER.match(n):
            out.append({"block": n, "writes": cmds})
    return out


def analyse(text: str | None, want: HR.Rules, tank: bool = False, mode: bool = False) -> dict:
    """What HeishaMon's rules hold: kind empty / own (only HeishaOpt's blocks, any version) / other (rules of the
    user's own too); the foreign blocks; the blocks of the user's own that write steered commands (tank: the tank's
    too, Plan hot water on); the guard check."""
    blocks, problem = HR._blocks(HR.tokens(text or ""))
    markers = [n for n, _b in blocks if HR.MARKER.match(n)]
    # without a version block nothing there is HeishaOpt's; rules from before may hold steps whose setting is off now
    own = own_names(want) | set(HR.OPTIONAL_BLOCKS) if markers else set()
    foreign = [n for n, _b in blocks if n not in own and not HR.MARKER.match(n)]
    conflicts = _conflicts(blocks, own, tank, mode, bool(want.values.get("frost")))
    if not (text or "").strip():
        kind = "empty"
    elif markers and not foreign and not problem:
        kind = "own"
    else:
        kind = "other"
    chk = HR.check(text, want)
    curve = HR.curve_fallback(text, want) if markers else None
    reasons = ([] if chk.ok and curve else [chk.text()]) + ([curve] if curve else [])
    return {"kind": kind, "foreign": foreign, "markers": markers, "conflicts": conflicts, "problem": problem,
            "status": "outdated" if curve else chk.status, "reason": "; ".join(reasons), "curve": curve,
            "current": bool(markers) and want.marker in markers and chk.ok and not curve}


def conflict_text(conflicts: list[dict]) -> str:
    return "\n".join(f"- `on {c['block']}`: writes {', '.join(c['writes'])}" for c in conflicts)


class RulesClient:
    """GET /rules, POST /saverules, GET /getsettings on one HeishaMon (heishamon_web.HmClient underneath)."""

    def __init__(self, hass, host: str) -> None:
        from .heishamon_web import HmClient
        self.http = HmClient(hass, host)

    async def read(self) -> str:
        return HR.extract_rules(await self.http.get_text("/rules"))

    async def save(self, text: str) -> None:
        await self.http.post_form("/saverules", [("rules", text)])

    async def topic_base(self) -> str | None:
        try:
            return (await self.http.get_json("/getsettings")).get("mqtt_topic_base") or None
        except Exception:  # noqa: BLE001 - optional
            return None


def _backup_path(hass, now: float | None = None) -> str:
    stamp = _time.strftime("%Y%m%d-%H%M%S", _time.localtime(now or _time.time()))
    return hass.config.path(f"heishamon_rules_backup_{stamp}.txt")


async def backup(hass, text: str) -> str:
    """Write HeishaMon's rules as they were into the HA config directory; the path."""
    path = _backup_path(hass)

    def _write() -> None:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    await hass.async_add_executor_job(_write)
    _LOGGER.warning("HeishaMon's rules backed up to %s before they were replaced", path)
    return path


async def _rules_state(hass, base: str | None) -> str | None:
    """HeishaMon's retained ``<base>/rules/state`` (1: rules running, 0: none), when HA has MQTT; None: not seen."""
    if not base:
        return None
    try:
        from homeassistant.components import mqtt
        got: asyncio.Future = asyncio.get_running_loop().create_future()

        def _msg(m) -> None:
            if not got.done():
                got.set_result(str(m.payload))
        unsub = await mqtt.async_subscribe(hass, f"{base}/rules/state", _msg)
        try:
            return await asyncio.wait_for(got, STATE_WAIT_S)
        finally:
            unsub()
    except Exception:  # noqa: BLE001 - no MQTT in HA, or nothing retained
        return None


async def install(hass, client, text: str, existing: str | None, want: HR.Rules, sleep=asyncio.sleep) -> dict:
    """Back up (when something was there), save, read back. {"ok", "backup", "readback", "rules_state", "why"}."""
    out = {"ok": False, "backup": None, "readback": None, "rules_state": None, "why": ""}
    if existing and existing.strip():
        out["backup"] = await backup(hass, existing)
    await client.save(text)
    await sleep(APPLY_WAIT_S)
    back = await client.read()
    same = HR.normalize(back) == HR.normalize(text)
    chk = HR.check(back, want)
    out["readback"] = "the same as sent" if same else "different from what was sent"
    out["rules_state"] = await _rules_state(hass, await client.topic_base()) if hasattr(client, "topic_base") else None
    if not same:
        out["why"] = ("HeishaMon kept other rules (it falls back to its old rules when new ones do not parse; see its "
                      "log)")
    elif not chk.ok:
        out["why"] = chk.text()
    elif out["rules_state"] == "0":
        out["why"] = "HeishaMon reports no rules running (rules/state 0)"
    else:
        out["ok"] = True
    _LOGGER.info("HeishaOpt's rules %s on HeishaMon (%s; rules/state %s)",
                 "installed" if out["ok"] else "NOT installed",
                 out["readback"], out["rules_state"] or "not seen")
    return out


def result_text(res: dict) -> str:
    lines = [f"- Read back: {res['readback']}",
             f"- Rules running (rules/state): "
             f"{'yes' if res['rules_state'] == '1' else 'no' if res['rules_state'] == '0' else 'not seen (no MQTT in '
                                                                                               'Home Assistant?)'}"]
    if res.get("backup"):
        lines.append(f"- The rules that were there: backed up to `{res['backup']}`")
    if res.get("why"):
        lines.append(f"- Problem: {res['why']}")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------- the read-only check
class RulesCheck:
    """The coordinator's part (coord.rules): HeishaMon's rules read (never written) after a start and daily: out of
    date, conflicts. guard_rules() → (the rules HeishaOpt wants or None, why none); heishamon_host() → (base, source);
    settings: the coordinator's settings (use_alt)."""

    def __init__(self, hass, settings: dict, guard_rules, heishamon_host, client_factory=None) -> None:
        self.hass, self.settings = hass, settings
        self._guard_rules, self._host = guard_rules, heishamon_host
        self._factory = client_factory or RulesClient
        self.state: dict = {}
        # why the mode step is not there; None: it is
        self.mode_why: str | None = "HeishaMon's rules are not checked yet"
        self.live = False               # HeishaOpt steers now (mode_tick)
        self.no_net_ack = False         # the user confirmed running without the fallback rules (stored)
        self._net_timer = None

    def mode_tick(self, live: bool) -> None:
        """Every control tick: steering started → a check after NO_NET_DELAY_S; stopped → the warning goes."""
        if live == self.live:
            return
        self.live = live
        self._net_cancel()
        if not live:
            from homeassistant.helpers import issue_registry as ir
            from ..const import DOMAIN
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_NO_NET)
            return
        from homeassistant.helpers.event import async_call_later

        async def _run(_now=None) -> None:
            self._net_timer = None
            await self._safe_check("mode on")
        self._net_timer = async_call_later(self.hass, NO_NET_DELAY_S, _run)

    def _net_cancel(self) -> None:
        if self._net_timer:
            self._net_timer()
        self._net_timer = None

    def _no_net_issue(self, there: bool) -> None:
        """The rules were read: HeishaOpt's are there (any version) or not."""
        from homeassistant.helpers import issue_registry as ir
        from ..const import DOMAIN
        if there:
            self.no_net_ack = False
        if there or not self.live or self.no_net_ack:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_NO_NET)
            return
        ir.async_create_issue(self.hass, DOMAIN, ISSUE_NO_NET, is_fixable=True, is_persistent=False,
                              severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_NO_NET)

    async def _safe_check(self, why: str) -> None:
        try:
            await self.check(why)
        except Exception as err:  # noqa: BLE001 - a check never breaks the integration
            _LOGGER.debug("HeishaMon rules check failed: %s", err)

    def client(self, host: str):
        return self._factory(self.hass, host)

    async def check(self, why: str) -> dict:
        from homeassistant.helpers import issue_registry as ir
        from ..const import DOMAIN
        st = {"checked_at": _time.time(), "why": why}
        want, no_rules = self._guard_rules()
        base, _src = self._host()
        if want is None and no_rules == NO_RULES:     # a PanaProxy: what needs rules says why it does not work
            st.update(status="unavailable", reason=no_rules)
            self.mode_why = no_rules
            if self.settings.get("frost_valve_guard"):
                ir.async_create_issue(self.hass, DOMAIN, ISSUE_FROST, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_FROST_PANA)
            else:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE_FROST)
        elif base is None:
            st.update(status="unknown", reason="HeishaMon's address is not known")
        else:
            try:
                text = await self.client(base).read()
            except Exception as err:  # noqa: BLE001 - unreachable: only recorded
                st.update(status="unreachable", reason=type(err).__name__)
                _LOGGER.debug("HeishaMon rules check: %s", err)
                self.state = st
                return st
            tank = bool(self.settings.get("plan_hot_water"))
            mode = bool(self.settings.get("control_dhw_only"))
            if want is None:                              # no guard for this Model: only the conflict check
                blocks, _p = HR._blocks(HR.tokens(text or ""))
                a = {"kind": "other" if blocks else "empty", "conflicts": _conflicts(blocks, set(), tank, mode, False),
                     "markers": [], "status": "unavailable", "reason": no_rules}
            else:
                a = analyse(text, want, tank, mode)
                self._no_net_issue(bool(a["markers"]))
            # DHW only between runs: only with the step that puts the operating mode back (kept while unreachable)
            self.mode_why = ((no_rules or "no rules for this heat pump") if want is None
                             else HR.mode_fallback(text, want) or ("rules of your own write the operating mode" if any(
                                 "operating mode" in c["writes"] for c in a["conflicts"]) else None)) if mode else None
            st["mode_fallback"] = (self.mode_why or "ok") if mode else None
            if mode and self.mode_why and want is not None:
                ir.async_create_issue(self.hass, DOMAIN, ISSUE_MODE, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_MODE,
                                      translation_placeholders={"reason": self.mode_why})
            else:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE_MODE)
            # Plan hot water on with HeishaOpt's rules there: their fallback sets the Normal tank target back
            tf = HR.tank_fallback(text, want) if (tank and want is not None and a["markers"]) else None
            st["tank_fallback"] = tf or ("ok" if tank and want is not None and a["markers"] else None)
            if tf:
                ir.async_create_issue(self.hass, DOMAIN, ISSUE_TANK, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_TANK,
                                      translation_placeholders={"reason": tf, "marker": want.marker})
            else:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE_TANK)
            # the frost valve guard on: it only works from HeishaMon's rules
            ff = HR.frost_guard(text, want) if want is not None else None
            st["frost_guard"] = ff or ("ok" if want is not None and want.values.get("frost") else None)
            if ff:
                ir.async_create_issue(self.hass, DOMAIN, ISSUE_FROST, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_FROST,
                                      translation_placeholders={"reason": ff})
            else:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE_FROST)
            st.update(status=a["status"], reason=a["reason"], kind=a["kind"], conflicts=a["conflicts"],
                      markers=a["markers"])
            if a["conflicts"]:
                ir.async_create_issue(self.hass, DOMAIN, ISSUE_CONFLICT, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_CONFLICT,
                                      translation_placeholders={"blocks": conflict_text(a["conflicts"])})
            else:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE_CONFLICT)
            # out of date: HeishaOpt's rules are there but not the current ones (with the boost on
            # heatpump/defrost_guard.py raises its own issue and switches the boost off; the fallback's curve is not its
            # business)
            if (a["markers"] and a["status"] != "ok" and want is not None
                    and (a.get("curve") or not self.settings.get("use_alt"))):
                ir.async_create_issue(self.hass, DOMAIN, ISSUE_OUTDATED, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_OUTDATED,
                                      translation_placeholders={"reason": a["reason"], "marker": want.marker})
            else:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE_OUTDATED)
        self.state = st
        return st

    def start(self, unsubs: list) -> None:
        """The check after a start (START_DELAY_S) and daily at CHECK_HOUR:CHECK_MINUTE."""
        from homeassistant.helpers.event import async_call_later, async_track_time_change

        async def _run(_now=None) -> None:
            await self._safe_check("start-up")

        async def _daily(_now=None) -> None:
            await self._safe_check("daily check")
        unsubs.append(self._net_cancel)
        unsubs.append(async_call_later(self.hass, START_DELAY_S, _run))
        unsubs.append(async_track_time_change(self.hass, _daily, hour=CHECK_HOUR, minute=CHECK_MINUTE, second=0))


# ------------------------------------------------------------------------------------------------------ the panel
MODE_ON = ("Install the rules only with HeishaOpt in mode on (the fallback in them steers the heat pump when no new "
           "water target comes).")
ROOM_THERMOSTAT = ("Zone 1 runs on a room thermostat: the fallback in the rules would write a water temperature as the "
                   "wanted room temperature. Set zone 1 to water temperature on the heat pump first.")


def what_text(a: dict, want: HR.Rules) -> str:
    """What installing does, for the confirmation."""
    if a["kind"] == "other":
        return ("HeishaMon's rules hold blocks that are not HeishaOpt's ("
                + (", ".join(f"on {n}" for n in a["foreign"]) or "-")
                + "). Installing backs them up into a file heishamon_rules_backup_YYYYMMDD-HHMMSS.txt in your Home "
                  "Assistant configuration folder and overwrites them; rules are not merged.")
    if a["kind"] == "empty":
        return f"HeishaMon has no rules yet; HeishaOpt sends its rules ({want.marker}) and reads them back."
    return (f"HeishaMon holds HeishaOpt's rules {', '.join(a['markers'])}; they are replaced by {want.marker} and read "
            "back.")


async def panel_rules(hass, coord, action: str, overwrite: bool = False, sleep=asyncio.sleep
                      ) -> tuple[dict | None, str | None]:
    """The panel's HeishaMon rules (Settings → Advanced). "view": the rules to copy and the last read-only check;
    "check": what is on HeishaMon and what installing would do (nothing written); "install": after the user confirmed
    what check showed (other rules only with overwrite: backed up first). (result, None) or (None, why not)."""
    if coord is None or not hasattr(coord.defrost_guard, "guard_rules"):
        return None, "HeishaOpt is not running; try again once it runs."
    want, no_rules = coord.defrost_guard.guard_rules()
    if want is None:
        return None, f"No rules for this heat pump: {no_rules}"
    if action == "view":
        st = getattr(getattr(coord, "rules", None), "state", None) or {}
        return {"marker": want.marker, "rules": want.text, "state": str(st.get("status") or "not checked yet"),
                "mode_on": bool(coord.frequency_report.steering_live())}, None
    if not coord.frequency_report.steering_live():
        return None, MODE_ON
    if getattr(getattr(coord, "live", None), "zone1", None) == "room":
        return None, ROOM_THERMOSTAT
    base, _src = coord.defrost_guard.heishamon_host()
    if base is None:
        return None, ("HeishaMon's address is not known; it is set during setup: Settings → Devices & services → "
                      "HeishaOpt → Reconfigure (More settings → HeishaMon address).")
    client = coord.rules.client(base)
    try:
        existing = await client.read()
    except Exception:  # noqa: BLE001 - unreachable
        return None, "HeishaMon did not answer."
    a = analyse(existing, want)
    if action == "check":
        return {"kind": a["kind"], "marker": want.marker, "foreign": list(a.get("foreign") or []),
                "what": what_text(a, want)}, None
    if a["kind"] == "other" and not overwrite:
        return None, "HeishaMon holds other rules: confirm backing them up and overwriting them."
    try:
        res = await install(hass, client, want.text, existing, want, sleep=sleep)
    except Exception as err:  # noqa: BLE001
        return None, f"The rules were not installed: {type(err).__name__}"
    if hasattr(coord, "rules"):
        hass.async_create_task(coord.rules.check("after the install"))
    return {"ok": bool(res["ok"]), "result": result_text(res)}, None
