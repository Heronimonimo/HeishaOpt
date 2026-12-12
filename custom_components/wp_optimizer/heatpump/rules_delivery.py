"""HeishaOpt's rules on HeishaMon: delivery and a read-only conflict check (refactor step 8).

The rules text comes from heishamon_rules.generate (via the coordinator's guard_rules: this Model's deice values, the
user's alternative-sensor offset and slope and pump duty). This module never generates rules itself.

* Delivery: Configure → *HeishaMon rules* shows them to copy and paste; the service ``wp_optimizer.heishamon_rules``
  returns them; docs/heishamon-rules.md explains the blocks.
* Install on HeishaMon (opt-in, never automatic): ``GET /rules`` first. Empty or only HeishaOpt's own (older) rules:
  replaced after a confirmation. Other rules present: the user chooses *back up and overwrite* or *do nothing* (no
  merging). A backup of what was there goes into the HA config directory with a timestamp. Then ``POST /saverules``
  (as HeishaMon's own editor: ``rules=<text>`` url-encoded), and a read-back of ``/rules`` (HeishaMon falls back to the
  old rules when the new ones do not parse) and its retained MQTT topic ``<base>/rules/state`` (1: rules running).
* Read-only check (after a start and daily): ``GET /rules``; a repair when HeishaOpt's rules are there but out of date
  (while the boost is on heatpump/defrost_guard.py raises its own issue), and one listing rule blocks of the user's own that
  write commands HeishaOpt steers (they would fight over the heat pump)."""
from __future__ import annotations

from ..config import CFG

import asyncio
import logging
import time as _time

from . import heishamon_rules as HR

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")

ISSUE_OUTDATED = "heishamon_rules_outdated"
ISSUE_CONFLICT = "heishamon_rules_conflict"
START_DELAY_S = CFG["heishamon_web"]["rules_start_delay_s"]   # s: the first read-only check after a start
CHECK_HOUR, CHECK_MINUTE = 4, 23
APPLY_WAIT_S = CFG["heishamon_web"]["rules_apply_wait_s"]   # s: HeishaMon parses saved rules on its next loop (timerqueue 0 s); then read back
STATE_WAIT_S = CFG["heishamon_web"]["rules_state_wait_s"]   # s: wait for the retained rules/state message

# HeishaMon commands HeishaOpt steers through the HeishaMon integration (or its own rules do): other rules writing
# them fight over the heat pump
STEERED = {"@setz1heatrequesttemperature": "water target", "@setheatpump": "heat pump on/off",
           "@setmaxpumpduty": "max pump duty", "@setaltexternalsensor": "alternative outdoor sensor",
           "@setroomheaterstate": "backup heater block", "@setheateronoutdoortemp": "heater on outdoor temperature",
           "@setforcedefrost": "forced defrost", "@setcurves": "heating curve"}


def own_names(want: HR.Rules) -> set[str]:
    """The block names HeishaOpt's rules use (System#Boot, calcReal, deice, timers 91-95, ...)."""
    blocks, _ = HR._blocks(HR.tokens(want.text))
    return {n for n, _b in blocks}


def analyse(text: str | None, want: HR.Rules) -> dict:
    """What HeishaMon's rules hold: kind empty / own (only HeishaOpt's blocks, any version) / other (rules of the
    user's own too); the foreign blocks; the blocks of the user's own that write steered commands; the guard check."""
    blocks, problem = HR._blocks(HR.tokens(text or ""))
    markers = [n for n, _b in blocks if HR.MARKER.match(n)]
    own = own_names(want) if markers else set()        # without a version block nothing there is HeishaOpt's
    foreign = [n for n, _b in blocks if n not in own and not HR.MARKER.match(n)]
    conflicts = []
    for n, body in blocks:
        if n in own or HR.MARKER.match(n):
            continue
        cmds = sorted({STEERED[t] for t in body.split(" ") if t in STEERED})
        if cmds:
            conflicts.append({"block": n, "writes": cmds})
    if not (text or "").strip():
        kind = "empty"
    elif markers and not foreign and not problem:
        kind = "own"
    else:
        kind = "other"
    chk = HR.check(text, want)
    return {"kind": kind, "foreign": foreign, "markers": markers, "conflicts": conflicts, "problem": problem,
            "status": chk.status, "reason": chk.text(), "current": bool(markers) and want.marker in markers
            and chk.ok}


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
    _LOGGER.info("HeishaOpt's rules %s on HeishaMon (%s; rules/state %s)", "installed" if out["ok"] else "NOT installed",
                 out["readback"], out["rules_state"] or "not seen")
    return out


def result_text(res: dict) -> str:
    lines = [f"- Read back: {res['readback']}",
             f"- Rules running (rules/state): {'yes' if res['rules_state'] == '1' else 'no' if res['rules_state'] == '0' else 'not seen (no MQTT in Home Assistant?)'}"]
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

    def client(self, host: str):
        return self._factory(self.hass, host)

    async def check(self, why: str) -> dict:
        from homeassistant.helpers import issue_registry as ir
        from ..const import DOMAIN
        st = {"checked_at": _time.time(), "why": why}
        want, no_rules = self._guard_rules()
        base, _src = self._host()
        if base is None:
            st.update(status="unknown", reason="HeishaMon's address is not known")
        else:
            try:
                text = await self.client(base).read()
            except Exception as err:  # noqa: BLE001 - unreachable: only recorded
                st.update(status="unreachable", reason=type(err).__name__)
                _LOGGER.debug("HeishaMon rules check: %s", err)
                self.state = st
                return st
            if want is None:                              # no guard for this Model: only the conflict check
                blocks, _p = HR._blocks(HR.tokens(text or ""))
                a = {"kind": "other" if blocks else "empty", "conflicts": [
                    {"block": n, "writes": sorted({STEERED[t] for t in b.split(" ") if t in STEERED})}
                    for n, b in blocks if any(t in STEERED for t in b.split(" "))], "markers": [],
                    "status": "unavailable", "reason": no_rules}
            else:
                a = analyse(text, want)
            st.update(status=a["status"], reason=a["reason"], kind=a["kind"], conflicts=a["conflicts"],
                      markers=a["markers"])
            if a["conflicts"]:
                ir.async_create_issue(self.hass, DOMAIN, ISSUE_CONFLICT, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_CONFLICT,
                                      translation_placeholders={"blocks": conflict_text(a["conflicts"])})
            else:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE_CONFLICT)
            # out of date: HeishaOpt's rules are there but not the current ones (with the boost on heatpump/defrost_guard.py
            # raises its own issue and switches the boost off)
            if a["markers"] and a["status"] != "ok" and want is not None and not self.settings.get("use_alt"):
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

        async def _run(_now=None, why="start-up") -> None:
            try:
                await self.check(why)
            except Exception as err:  # noqa: BLE001 - a check never breaks the integration
                _LOGGER.debug("HeishaMon rules check failed: %s", err)

        async def _daily(_now=None) -> None:
            await _run(why="daily check")
        unsubs.append(async_call_later(self.hass, START_DELAY_S, _run))
        unsubs.append(async_track_time_change(self.hass, _daily, hour=CHECK_HOUR, minute=CHECK_MINUTE, second=0))


# ------------------------------------------------------------------------------------------------- the options flow
async def options_rules(flow, user_input):
    """Configure → HeishaMon rules: the rules to copy, and the opt-in install."""
    import voluptuous as vol
    from homeassistant.helpers import selector
    coord = flow._coord()
    if coord is None or not hasattr(coord.defrost_guard, "guard_rules"):
        return flow.async_abort(reason="not_running")
    want, no_rules = coord.defrost_guard.guard_rules()
    if want is None:
        return flow.async_abort(reason="rules_unavailable", description_placeholders={"reason": str(no_rules)})
    flow._rules_want = want
    errors = {}
    if user_input is not None:
        if not user_input.get("install"):
            return flow.async_create_entry(data=flow._entry_options())
        if not coord.frequency_report.steering_live():
            errors["base"] = "rules_mode_on"
        else:
            base, _src = coord.defrost_guard.heishamon_host()
            if base is None:
                errors["base"] = "no_host"
            else:
                flow._rules_client = coord.rules.client(base)
                try:
                    flow._rules_existing = await flow._rules_client.read()
                except Exception:  # noqa: BLE001
                    errors["base"] = "cannot_connect"
                else:
                    a = analyse(flow._rules_existing, want)
                    flow._rules_analysis = a
                    if a["kind"] == "other":
                        return flow.async_show_menu(
                            step_id="rules_other", menu_options=["rules_overwrite", "rules_keep"],
                            description_placeholders={"blocks": ", ".join(f"`on {n}`" for n in a["foreign"]) or "-"})
                    return await flow.async_step_rules_confirm()
    st = getattr(getattr(coord, "rules", None), "state", None) or {}
    return flow.async_show_form(
        step_id="rules", data_schema=vol.Schema({vol.Required("install", default=False): selector.BooleanSelector()}),
        errors=errors, description_placeholders={"marker": want.marker, "rules": want.text,
                                                 "state": str(st.get("status") or "not checked yet")})


async def options_rules_confirm(flow, user_input, overwrite: bool = False):
    """The confirmation before replacing (empty / HeishaOpt's own older rules) or overwriting (with a backup)."""
    import voluptuous as vol
    from homeassistant.helpers import selector
    a, want = flow._rules_analysis, flow._rules_want
    if user_input is not None:
        if not user_input.get("confirm"):
            return flow.async_abort(reason="rules_untouched")
        try:
            res = await install(flow.hass, flow._rules_client, want.text, flow._rules_existing, want,
                                sleep=getattr(flow, "_rules_sleep", asyncio.sleep))
        except Exception as err:  # noqa: BLE001
            return flow.async_abort(reason="rules_failed", description_placeholders={"result": type(err).__name__})
        coord = flow._coord()
        if coord is not None and hasattr(coord, "rules"):
            flow.hass.async_create_task(coord.rules.check("after the install"))
        return flow.async_abort(reason="rules_installed" if res["ok"] else "rules_failed",
                                description_placeholders={"result": result_text(res)})
    what = ("Other rules are there; they are backed up and replaced by HeishaOpt's rules." if overwrite else
            "HeishaMon has no rules yet." if a["kind"] == "empty" else
            f"HeishaMon holds HeishaOpt's rules {', '.join(a['markers'])}; they are replaced by {want.marker}.")
    return flow.async_show_form(step_id="rules_overwrite" if overwrite else "rules_confirm",
                                data_schema=vol.Schema({vol.Required("confirm", default=False):
                                                        selector.BooleanSelector()}),
                                description_placeholders={"what": what, "marker": want.marker})
