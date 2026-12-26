"""HeishaMon's own web API, used only on the user's explicit request (step 8):

* the HeishaMon setup (the panel's Settings → Advanced → HeishaMon setup, and the fix of the repair issue
  heishamon_installer_topics): turn on **Installer settings** (topic group `topics_installer`) and **Publish rule
  executions to MQTT** (`rules_mqtt_events`). GET /getsettings; then POST /savesettings with ALL current fields, as the
  HeishaMon settings page itself does: HeishaMon resets every checkbox that is not sent to disabled, so every enabled
  one is sent; a password that comes back masked (only '*') is sent as it is, which HeishaMon reads as unchanged. Only
  the two keys change; a read-back of /getsettings verifies it. Passwords are never logged.
* a POST that fails (HeishaMon drops the connection: ServerDisconnectedError, 18 Dec 2026; its reply to a save is also
  malformed, the 301 sent twice without a length) is not the verdict: after SAVE_RETRY_WAIT_S the read-back decides,
  and while a key is still off the form is posted once more (from a fresh read).

HeishaOpt steers the heat pump only through the HeishaMon integration; this touches HeishaMon's configuration only, and
only after the user confirmed it (user decision 9 Dec 2026). The HTTP part is a small client class (HmClient) so the
tests use a fake HeishaMon."""
from __future__ import annotations

from ..config import CFG

import logging
from urllib.parse import urlparse

_LOGGER = logging.getLogger(__name__)

SETUP_KEYS = ("topics_installer", "rules_mqtt_events")
SETUP_NAMES = {"topics_installer": "Installer settings", "rules_mqtt_events": "Publish rule executions to MQTT"}
NOT_POSTED = ("mqtt_ca_cert", "ota_password")     # an info text / never returned; the update password is not touched
ON, OFF = "enabled", "disabled"
TIMEOUT_S = CFG["heishamon_web"]["timeout_s"]
SAVE_RETRY_WAIT_S = CFG["heishamon_web"]["save_retry_wait_s"]
# HeishaMon's web server answers HTTP/1.1 with "Keep-Alive: timeout=15" but closes the connection after every reply.
# aiohttp (3.14.5, HA 2026.12) keeps such a connection in its pool even when the request said "Connection: close", and
# a request sent right after (GET /getsettings → POST /savesettings, GET /rules → POST /saverules) went into the
# closed socket: ServerDisconnectedError at once (11 and 18 Dec 2026; 0.2 s apart it worked). So every request gets
# its own connection: a short-lived session on a force_close connector, never the shared one.
NO_REUSE = {"Connection": "close"}


class HmError(Exception):
    """HeishaMon did not answer as expected (message without any setting value)."""


def savesettings_form(current: dict, enable: tuple[str, ...] | list[str]) -> list[tuple[str, str]]:
    """The fields to POST to /savesettings: every current field (a checkbox only when enabled, as a browser sends it),
    the keys in `enable` turned on."""
    form = []
    for k, v in current.items():
        if k in NOT_POSTED or v is None or isinstance(v, (dict, list)):
            continue
        if k in enable:
            continue
        if v in (ON, OFF):
            if v == ON:
                form.append((k, ON))
            continue
        if isinstance(v, bool):
            v = int(v)
        form.append((k, str(v)))
    form.extend((k, ON) for k in enable)
    return form


def compare(before: dict, after: dict, enable) -> tuple[list[str], list[str]]:
    """(keys of `enable` not on after saving, other keys that changed). Masked passwords compare by their mask."""
    not_on = [k for k in enable if after.get(k) != ON]
    changed = [k for k in sorted(before)            # (a key HeishaMon adds on saving is no change of the user's)
               if k not in enable and k not in NOT_POSTED and str(before.get(k)) != str(after.get(k))]
    return not_on, changed


def host_from_url(url: str | None) -> str | None:
    if not url:
        return None
    p = urlparse(url if "://" in url else f"http://{url}")
    return p.netloc or None


class HmClient:
    """HTTP to one HeishaMon (base like http://192.0.2.10)."""

    def __init__(self, hass, host: str) -> None:
        self.hass, self.base = hass, f"http://{host_from_url(host) or host}"

    def _session(self):
        """A session for one request on a connection of its own (see NO_REUSE above)."""
        import aiohttp
        return aiohttp.ClientSession(connector=aiohttp.TCPConnector(force_close=True))

    async def get_json(self, path: str) -> dict:
        import aiohttp
        try:
            async with self._session() as s, s.get(self.base + path, headers=NO_REUSE,
                                                   timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as r:
                if r.status != 200:
                    raise HmError(f"GET {path}: HTTP {r.status}")
                return await r.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise HmError(f"GET {path}: {type(err).__name__}") from err

    async def get_text(self, path: str) -> str:
        import aiohttp
        try:
            async with self._session() as s, s.get(self.base + path, headers=NO_REUSE,
                                                   timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as r:
                if r.status != 200:
                    raise HmError(f"GET {path}: HTTP {r.status}")
                return await r.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HmError(f"GET {path}: {type(err).__name__}") from err

    async def post_form(self, path: str, fields: list[tuple[str, str]]) -> None:
        import aiohttp
        try:
            async with self._session() as s, s.post(self.base + path, data=fields, headers=NO_REUSE,
                                                    allow_redirects=False,
                                            timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as r:
                if r.status not in (200, 301, 302, 303):
                    raise HmError(f"POST {path}: HTTP {r.status}")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HmError(f"POST {path}: {type(err).__name__}") from err


def setup_state(settings: dict) -> dict[str, bool]:
    """{key: on} of the two settings HeishaOpt asks for (a key HeishaMon does not know: missing)."""
    return {k: settings.get(k) == ON for k in SETUP_KEYS if k in settings}


async def enable(client: HmClient, keys: tuple[str, ...] | list[str] | None = None) -> dict:
    """Turn the setup keys on (only those still off), verify by read-back. {"enabled": [...], "already": [...],
    "unknown": [...], "not_on": [...], "changed": [...]} ; raises HmError when HeishaMon cannot be reached."""
    keys = tuple(keys or SETUP_KEYS)
    before = await client.get_json("/getsettings")
    if not isinstance(before, dict) or not before:
        raise HmError("GET /getsettings: no settings")
    unknown = [k for k in keys if k not in before]
    todo = [k for k in keys if k in before and before[k] != ON]
    out = {"enabled": [], "already": [k for k in keys if before.get(k) == ON], "unknown": unknown, "not_on": [],
           "changed": []}
    if not todo:
        return out
    _LOGGER.warning("HeishaMon setup (asked by the user): turning on %s; posting all %d current settings fields "
                    "(passwords unchanged)", ", ".join(todo), len(before))
    after = await _save(client, before, todo)
    not_on, changed = compare(before, after, todo)
    out.update(enabled=[k for k in todo if k not in not_on], not_on=not_on, changed=changed)
    if not_on or changed:
        _LOGGER.warning("HeishaMon setup: read-back differs: not on %s, other settings changed: %s", not_on, changed)
    return out


async def _save(client: HmClient, before: dict, todo: list[str], sleep=None) -> dict:
    """POST the form and read back. A failed POST is not the verdict (HeishaMon may have saved, or dropped the
    request): wait, read back, and post once more from the fresh read while a key is still off; a second POST that
    fails is not the verdict either. Returns the last read-back (the caller reports the keys still off). Raises
    HmError only when HeishaMon cannot be read back."""
    import asyncio
    sleep = sleep or asyncio.sleep
    try:
        await client.post_form("/savesettings", savesettings_form(before, todo))
        return await client.get_json("/getsettings")
    except HmError as err:
        _LOGGER.warning("HeishaMon setup: %s; reading the settings back in %s s", err, SAVE_RETRY_WAIT_S)
    await sleep(SAVE_RETRY_WAIT_S)
    after = await client.get_json("/getsettings")
    still = [k for k in todo if after.get(k) != ON]
    if not still:
        return after                                  # saved after all (the reply was lost)
    _LOGGER.warning("HeishaMon setup: %s still off; posting once more", ", ".join(still))
    try:
        await client.post_form("/savesettings", savesettings_form(after, still))
    except HmError as err:
        _LOGGER.warning("HeishaMon setup: %s; reading the settings back in %s s", err, SAVE_RETRY_WAIT_S)
    await sleep(SAVE_RETRY_WAIT_S)
    return await client.get_json("/getsettings")


def result_text(res: dict) -> str:
    parts = []
    if res.get("enabled"):
        parts.append("turned on: " + ", ".join(SETUP_NAMES.get(k, k) for k in res["enabled"]))
    if res.get("already"):
        parts.append("already on: " + ", ".join(SETUP_NAMES.get(k, k) for k in res["already"]))
    if res.get("unknown"):
        parts.append("not in this HeishaMon version (update HeishaMon): "
                     + ", ".join(SETUP_NAMES.get(k, k) for k in res["unknown"]))
    if res.get("not_on"):
        parts.append("NOT on after saving (check HeishaMon's settings page): "
                     + ", ".join(SETUP_NAMES.get(k, k) for k in res["not_on"]))
    if res.get("changed"):
        parts.append("other settings read back differently (check them on HeishaMon's settings page): "
                     + ", ".join(res["changed"]))
    return "; ".join(parts) or "nothing to do"


def heishamon_host(hass, entry) -> str | None:
    """HeishaMon's address: the configuration URL the HeishaMon integration gives its device (from HeishaMon's ip
    topic), of the device picked in the setup, else of any HeishaMon device; or the host set in the setup."""
    from ..const import OPT_DEVICE
    opts = dict(getattr(entry, "options", None) or {})
    if opts.get("heishamon_host"):
        return host_from_url(opts["heishamon_host"])
    try:
        from homeassistant.helpers import device_registry as dr
        from ..ha.discovery import entities_from_hass, heishamon_devices
        reg = dr.async_get(hass)
        ids = [opts.get(OPT_DEVICE)] if opts.get(OPT_DEVICE) else []
        ids += heishamon_devices(entities_from_hass(hass))
        for d in ids:
            dev = reg.async_get(d) if d else None
            host = host_from_url(getattr(dev, "configuration_url", None)) if dev else None
            if host:
                return host
    except Exception:  # noqa: BLE001 - no registry: ask for the host
        return None
    return None


async def panel_setup(hass, entry, turn_on: bool = False, client_factory=None) -> tuple[dict | None, str | None]:
    """The panel's HeishaMon setup (Settings → Advanced): what is on and off; with turn_on (after the user confirmed in
    the panel), turn the ones that are off on. (result, None) or (None, why not)."""
    host = heishamon_host(hass, entry)
    if not host:
        return None, ("HeishaMon's address is not known; it is set during setup: Settings → Devices & services → "
                      "HeishaOpt → Reconfigure (More settings → HeishaMon address)")
    client = (client_factory or HmClient)(hass, host)
    if turn_on:
        try:
            res = await enable(client)
        except HmError as err:
            return None, f"HeishaMon at {host} could not be reached or did not answer as expected: {err}"
        if not res["not_on"] and not res["changed"]:
            from homeassistant.helpers import issue_registry as ir
            from ..const import DOMAIN
            ir.async_delete_issue(hass, DOMAIN, "heishamon_installer_topics")
        return {"host": host, "done": True, "ok": not res["not_on"], "result": result_text(res)}, None
    try:
        cur = await client.get_json("/getsettings")
    except HmError as err:
        return None, f"HeishaMon at {host} did not answer: {err}"
    state = setup_state(cur)
    off = [k for k in SETUP_KEYS if k in state and not state[k]]
    lines = [f"{SETUP_NAMES[k]}: {'on' if state[k] else 'off'}" if k in state else
             f"{SETUP_NAMES[k]}: not in this HeishaMon version" for k in SETUP_KEYS]
    return {"host": host, "lines": lines, "off": [SETUP_NAMES[k] for k in off]}, None
