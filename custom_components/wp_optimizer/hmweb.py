"""HeishaMon's own web API, used only on the user's explicit request (step 8):

* the HeishaMon setup (Configure → HeishaMon setup, and the fix of the repair issue heishamon_installer_topics): turn on
  **Installer settings** (topic group `topics_installer`) and **Publish rule executions to MQTT**
  (`rules_mqtt_events`). GET /getsettings; then POST /savesettings with ALL current fields, as the HeishaMon settings
  page itself does: HeishaMon resets every checkbox that is not sent to disabled, so every enabled one is sent; a
  password that comes back masked (only '*') is sent as it is, which HeishaMon reads as unchanged. Only the two keys
  change; a read-back of /getsettings verifies it. Passwords are never logged.

HeishaOpt steers the heat pump only through the HeishaMon integration; this touches HeishaMon's configuration only, and
only after the user confirmed it (user decision 9 Dec 2026). The HTTP part is a small client class (HmClient) so the
tests use a fake HeishaMon."""
from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

_LOGGER = logging.getLogger(__name__)

SETUP_KEYS = ("topics_installer", "rules_mqtt_events")
SETUP_NAMES = {"topics_installer": "Installer settings", "rules_mqtt_events": "Publish rule executions to MQTT"}
PASSWORD_KEYS = ("wifi_password", "mqtt_password")
NOT_POSTED = ("mqtt_ca_cert", "ota_password")     # an info text / never returned; the update password is not touched
ON, OFF = "enabled", "disabled"
TIMEOUT_S = 10
# HeishaMon's web server answers HTTP/1.1 without "Connection: close" but drops the connection afterwards; the shared
# session would reuse it and the next request fails (ServerDisconnectedError on POST /savesettings, 11 Dec 2026)
NO_REUSE = {"Connection": "close"}


class HmError(Exception):
    """HeishaMon did not answer as expected (message without any setting value)."""


def is_masked(v) -> bool:
    return isinstance(v, str) and v != "" and set(v) == {"*"}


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
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        return async_get_clientsession(self.hass)

    async def get_json(self, path: str) -> dict:
        import aiohttp
        try:
            async with self._session().get(self.base + path, headers=NO_REUSE, timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as r:
                if r.status != 200:
                    raise HmError(f"GET {path}: HTTP {r.status}")
                return await r.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise HmError(f"GET {path}: {type(err).__name__}") from err

    async def get_text(self, path: str) -> str:
        import aiohttp
        try:
            async with self._session().get(self.base + path, headers=NO_REUSE, timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as r:
                if r.status != 200:
                    raise HmError(f"GET {path}: HTTP {r.status}")
                return await r.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HmError(f"GET {path}: {type(err).__name__}") from err

    async def post_form(self, path: str, fields: list[tuple[str, str]]) -> None:
        import aiohttp
        try:
            async with self._session().post(self.base + path, data=fields, headers=NO_REUSE, allow_redirects=False,
                                            timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as r:
                if r.status not in (200, 301, 302, 303):
                    raise HmError(f"POST {path}: HTTP {r.status}")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HmError(f"POST {path}: {type(err).__name__}") from err

    async def post_text(self, path: str, text: str) -> None:
        import aiohttp
        try:
            async with self._session().post(self.base + path, data=text.encode(), headers=NO_REUSE, allow_redirects=False,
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
    await client.post_form("/savesettings", savesettings_form(before, todo))
    after = await client.get_json("/getsettings")
    not_on, changed = compare(before, after, todo)
    out.update(enabled=[k for k in todo if k not in not_on], not_on=not_on, changed=changed)
    if not_on or changed:
        _LOGGER.warning("HeishaMon setup: read-back differs: not on %s, other settings changed: %s", not_on, changed)
    return out


def result_text(res: dict) -> str:
    parts = []
    if res.get("enabled"):
        parts.append("turned on: " + ", ".join(SETUP_NAMES.get(k, k) for k in res["enabled"]))
    if res.get("already"):
        parts.append("already on: " + ", ".join(SETUP_NAMES.get(k, k) for k in res["already"]))
    if res.get("unknown"):
        parts.append("not in this HeishaMon version (update HeishaMon): " + ", ".join(SETUP_NAMES.get(k, k) for k in res["unknown"]))
    if res.get("not_on"):
        parts.append("NOT on after saving (check HeishaMon's settings page): " + ", ".join(SETUP_NAMES.get(k, k) for k in res["not_on"]))
    if res.get("changed"):
        parts.append("other settings read back differently (check them on HeishaMon's settings page): " + ", ".join(res["changed"]))
    return "; ".join(parts) or "nothing to do"


def heishamon_host(hass, entry) -> str | None:
    """HeishaMon's address: the configuration URL the HeishaMon integration gives its device (from HeishaMon's ip
    topic), of the device picked in the setup, else of any HeishaMon device; or a host set under Configure."""
    from .const import OPT_DEVICE
    opts = dict(getattr(entry, "options", None) or {})
    if opts.get("heishamon_host"):
        return host_from_url(opts["heishamon_host"])
    try:
        from homeassistant.helpers import device_registry as dr
        from .discovery import entities_from_hass, heishamon_devices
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


async def options_step(flow, user_input: dict[str, Any] | None):
    """Configure → HeishaMon setup: show what is off, turn it on only after the user ticked the confirmation."""
    import voluptuous as vol
    from homeassistant.helpers import selector
    hass, entry = flow.hass, flow.config_entry
    host = getattr(flow, "_hm_host", None) or heishamon_host(hass, entry)
    if user_input is not None and user_input.get("host"):
        host = host_from_url(user_input["host"])
    flow._hm_host = host
    if not host:
        return flow.async_show_form(step_id="heishamon", errors={"base": "no_host"} if user_input else {},
                                    data_schema=vol.Schema({vol.Required("host"): selector.TextSelector()}),
                                    description_placeholders={"state": "HeishaMon's address is not known."})
    client = getattr(flow, "_hm_client_factory", HmClient)(hass, host)
    if user_input is not None and user_input.get("confirm"):
        try:
            res = await enable(client)
        except HmError as err:
            return flow.async_abort(reason="heishamon_failed", description_placeholders={"error": str(err)})
        if not res["not_on"] and not res["changed"]:
            from homeassistant.helpers import issue_registry as ir
            from .const import DOMAIN
            ir.async_delete_issue(hass, DOMAIN, "heishamon_installer_topics")
        return flow.async_abort(reason="heishamon_done", description_placeholders={"result": result_text(res)})
    try:
        cur = await client.get_json("/getsettings")
    except HmError as err:
        return flow.async_show_form(step_id="heishamon", errors={"base": "cannot_connect"},
                                    data_schema=vol.Schema({vol.Required("host", default=host): selector.TextSelector()}),
                                    description_placeholders={"state": str(err)})
    state = setup_state(cur)
    off = [k for k in SETUP_KEYS if k in state and not state[k]]
    lines = [f"- {SETUP_NAMES[k]}: {'on' if state[k] else 'off'}" if k in state else
             f"- {SETUP_NAMES[k]}: not in this HeishaMon version" for k in SETUP_KEYS]
    if not off:
        return flow.async_abort(reason="heishamon_done", description_placeholders={"result": "\n".join(lines)})
    return flow.async_show_form(step_id="heishamon", data_schema=vol.Schema(
        {vol.Required("confirm", default=False): selector.BooleanSelector()}),
        description_placeholders={"state": f"HeishaMon at {host}:\n" + "\n".join(lines)})
