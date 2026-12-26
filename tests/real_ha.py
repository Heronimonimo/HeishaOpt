"""HeishaOpt in a real Home Assistant (GitHub only, .github/workflows/tests.yml: the oldest supported version and the
newest): starts `hass` with a made-up HeishaMon, a room sensor and a price sensor, goes through the setup as a user
does (Home Assistant's own web API), waits for the first plan, calls the actions, downloads the diagnostics, reloads
and removes HeishaOpt. In shadow mode nothing may be sent to the heat pump, and Home Assistant's log may hold no error
or deprecation warning about HeishaOpt.

Usage: python tests/real_ha.py CONFIG_DIR (an empty folder; Home Assistant installed in this Python)."""
import asyncio
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time

import aiohttp

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DOMAIN = "wp_optimizer"
URL = "http://127.0.0.1:8123"
ROOM = "sensor.living_room_temperature"
PRICE = "sensor.day_ahead_price"
START_S, PLAN_S = 420, 420                       # the first start installs Home Assistant's own packages
SENT = "SENT TO THE HEAT PUMP"

CONFIGURATION = """
homeassistant:
  name: Test
  latitude: 52.1
  longitude: 5.2
  elevation: 5
  unit_system: metric
  time_zone: Europe/Amsterdam
  country: NL
  currency: EUR
http:
  server_host: 127.0.0.1
api:
config:
frontend:
recorder:
diagnostics:
logger:
  default: warning
  logs:
    custom_components.wp_optimizer: info
sensor:
  - platform: heishamon
binary_sensor:
  - platform: heishamon
number:
  - platform: heishamon
switch:
  - platform: heishamon
"""

# the made-up HeishaMon: per platform (name, topic id, state, unit)
FAKE = {
    "sensor": [("outlet_temperature", "TOP6", 30.0, "°C"), ("inlet_temperature", "TOP5", 26.0, "°C"),
               ("pump_flow", "TOP1", 14.0, "L/min"), ("heat_power_produced", "TOP15", 3900, "W"),
               ("heat_power_consumed", "TOP16", 900, "W"), ("compressor_frequency", "TOP8", 26, "Hz"),
               ("outdoor_ambient_temperature", "TOP14", 4.0, "°C"), ("3_way_valve", "TOP20", "Room", None),
               ("heat_pump_model", "TOP92", "WH-MDC05J3E5 5 1ph HP", None), ("liquid_type", "TOP107", "Water", None),
               ("dhw_temperature", "TOP10", 48.0, "°C"), ("dhw_heat_delta", "TOP22", -8, "°C"),
               ("operating_mode_state", "TOP4", "Heat+DHW", None)],
    "binary_sensor": [("dhw_installed", "TOP100", True, None)],
    "number": [("z1_heat_request_temperature", "SET5", 30.0, "°C"), ("max_pump_duty", "SET15", 96, None),
               ("dhw_target_temperature", "SET11", 50.0, "°C")],
    "switch": [("heatpump_state", "SET1", True, None), ("defrost_routine", "SET12", False, None),
               ("alternative_sensor", "SET25", False, None), ("force_dhw", "SET10", False, None)]}

FAKE_PLATFORM = '''
import logging
from datetime import timedelta
from homeassistant.components.{platform} import {base}
from homeassistant.util import dt as dt_util

ROWS = {rows}
_LOGGER = logging.getLogger(__name__)


class Fake({base}):
    _attr_should_poll = False

    def __init__(self, name, topic, state, unit):
        self._attr_name = "Panasonic heat pump " + name.replace("_", " ")
        self._attr_unique_id = "panasonic_heat_pump-main-" + topic
        if "{platform}" in ("switch", "binary_sensor"):
            self._attr_is_on = state
        else:
            self._attr_native_value, self._attr_native_unit_of_measurement = state, unit
        if "{platform}" == "number":
            self._attr_native_min_value, self._attr_native_max_value = 0, 254

    async def async_set_native_value(self, value):
        _LOGGER.error("{sent}: %s %s", self.entity_id, value)

    async def async_turn_on(self, **kwargs):
        _LOGGER.error("{sent}: %s on", self.entity_id)

    async def async_turn_off(self, **kwargs):
        _LOGGER.error("{sent}: %s off", self.entity_id)


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    async_add_entities(Fake(*row) for row in ROWS)
    if "{platform}" == "sensor":
        day = dt_util.start_of_local_day()
        prices = [[{{"start": (day + timedelta(days=d, hours=h)).isoformat(),
                    "end": (day + timedelta(days=d, hours=h + 1)).isoformat(),
                    "value": 0.10 + 0.05 * (17 <= h < 21)}} for h in range(24)] for d in (0, 1)]
        hass.states.async_set("{price}", 0.10, {{"unit_of_measurement": "EUR/kWh", "raw_today": prices[0],
                                                "raw_tomorrow": prices[1]}})
        hass.states.async_set("{room}", 20.4, {{"unit_of_measurement": "°C", "device_class": "temperature"}})
'''
BASES = {"sensor": "SensorEntity", "binary_sensor": "BinarySensorEntity", "number": "NumberEntity",
         "switch": "SwitchEntity"}


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def make_config(cfg):
    fake = os.path.join(cfg, "custom_components", "heishamon")
    os.makedirs(fake)
    write(os.path.join(cfg, "configuration.yaml"), CONFIGURATION)
    write(os.path.join(fake, "__init__.py"), "")
    write(os.path.join(fake, "manifest.json"), json.dumps(
        {"domain": "heishamon", "name": "Made-up HeishaMon", "version": "1.0.0", "codeowners": [], "requirements": [],
         "documentation": "https://example.com", "iot_class": "local_push"}))
    for platform, rows in FAKE.items():
        write(os.path.join(fake, f"{platform}.py"), FAKE_PLATFORM.format(
            platform=platform, base=BASES[platform], rows=repr(rows), sent=SENT, price=PRICE, room=ROOM))
    shutil.copytree(os.path.join(ROOT, "custom_components", DOMAIN), os.path.join(cfg, "custom_components", DOMAIN))


class Api:
    """Home Assistant's web API, signed in as the first user."""

    def __init__(self, session):
        self.s, self.head = session, {}

    async def call(self, method, path, data=None, ok=(200, 201)):
        async with self.s.request(method, URL + path, json=data, headers=self.head) as r:
            text = await r.text()
            assert ok is None or r.status in ok, f"{method} {path}: {r.status} {text[:600]}"
            try:
                body = json.loads(text)
            except ValueError:
                body = text
            return body if ok is not None else (r.status, body)

    async def sign_in(self):
        user = {"client_id": URL + "/", "name": "Test", "username": "test", "password": secrets.token_urlsafe(16),
                "language": "en"}
        code = (await self.call("POST", "/api/onboarding/users", user))["auth_code"]
        form = {"grant_type": "authorization_code", "code": code, "client_id": URL + "/"}
        async with self.s.post(URL + "/auth/token", data=form) as r:
            self.head = {"Authorization": "Bearer " + (await r.json())["access_token"]}

    async def ws(self, **msg):
        """One websocket command's result."""
        async with self.s.ws_connect(URL + "/api/websocket", max_msg_size=0) as w:
            await w.receive_json()
            await w.send_json({"type": "auth", "access_token": self.head["Authorization"].split()[1]})
            assert (await w.receive_json())["type"] == "auth_ok"
            await w.send_json({"id": 1, **msg})
            res = await w.receive_json()
            assert res.get("success"), f"{msg}: {str(res)[:600]}"
            return res["result"]


async def until(what, limit_s, check, hass):
    end = time.time() + limit_s
    while time.time() < end:
        assert hass.poll() is None, f"Home Assistant stopped while waiting for {what}"
        try:
            got = await check()
        except aiohttp.ClientError:
            got = None
        if got:
            print(f"ok: {what}")
            return got
        await asyncio.sleep(2)
    raise AssertionError(f"no {what} within {limit_s} s")


def answers(schema, given):
    """A form filled in as shown: what the user gives, else the default or the suggested value."""
    out = {}
    for f in schema:
        if f.get("type") == "expandable":
            out[f["name"]] = answers(f["schema"], given)
            continue
        value = given.get(f["name"], f.get("default", (f.get("description") or {}).get("suggested_value")))
        if value is not None:
            out[f["name"]] = value
    return out


async def set_up(api):
    """The setup, from the first screen to the new entry; its id."""
    path = "/api/config/config_entries/flow"
    step = await api.call("POST", path, {"handler": DOMAIN, "show_advanced_options": False})
    given = {"room": ROOM, "price": PRICE, "tariff": "dynamic"}
    for _ in range(12):
        print("setup:", step["type"], step.get("step_id"), step.get("errors") or "")
        if step["type"] == "create_entry":
            return step["result"]["entry_id"]
        assert step["type"] in ("form", "menu") and not step.get("errors"), step
        data = ({"next_step_id": "model_continue"} if step["type"] == "menu" else answers(step["data_schema"], given))
        step = await api.call("POST", f"{path}/{step['flow_id']}", data)
    raise AssertionError("the setup does not end")


async def entry_state(api, entry_id):
    entries = await api.call("GET", "/api/config/config_entries/entry")
    return next((e["state"] for e in entries if e["entry_id"] == entry_id), None)


async def own_entities(api):
    return [e for e in await api.ws(type="config/entity_registry/list") if e["platform"] == DOMAIN]


async def use(hass):
    async with aiohttp.ClientSession() as session:
        api = Api(session)

        async def answers_now():
            async with session.get(URL + "/api/onboarding") as r:
                return r.status == 200
        await until("Home Assistant answers", START_S, answers_now, hass)
        await api.sign_in()

        async def running():
            return (await api.call("GET", "/api/config")).get("state") == "RUNNING"
        await until("Home Assistant started", START_S, running, hass)
        print("Home Assistant", (await api.call("GET", "/api/config"))["version"])

        entry_id = await set_up(api)
        assert await entry_state(api, entry_id) == "loaded", await entry_state(api, entry_id)
        ents = await own_entities(api)
        states = {s["entity_id"]: s for s in await api.call("GET", "/api/states")}
        lost = [e["entity_id"] for e in ents if not e["disabled_by"] and e["entity_id"] not in states]
        assert len(ents) > 20 and not lost, (len(ents), lost)
        print("entities:", len(ents))

        async def planned():
            for s in await api.call("GET", "/api/states"):
                if s["entity_id"] in own and s["attributes"].get("generated_at"):
                    return s
        own = {e["entity_id"] for e in ents}
        plan = await until("a plan", PLAN_S, planned, hass)
        print("plan:", plan["entity_id"], plan["state"], plan["attributes"].get("message"))
        assert await api.ws(type="wp_optimizer/panel_data")

        # the actions: an answer, and a clear error for a wrong value
        services = {d["domain"]: d["services"] for d in await api.call("GET", "/api/services")}
        assert set(services[DOMAIN]) >= {"set_pump_curve", "test_run", "heishamon_rules"}, services[DOMAIN]
        rules = await api.call("POST", f"/api/services/{DOMAIN}/heishamon_rules?return_response", {})
        assert rules["service_response"]["rules"], rules
        status, body = await api.call("POST", f"/api/services/{DOMAIN}/test_run", {"target": "warm"}, ok=None)
        assert status == 400, (status, body)

        diag = await api.call("GET", f"/api/diagnostics/config_entry/{entry_id}")
        assert diag["data"], diag

        await api.call("POST", f"/api/config/config_entries/entry/{entry_id}/reload", {})
        assert await entry_state(api, entry_id) == "loaded"
        assert {e["entity_id"] for e in await own_entities(api)} == own
        print("ok: reloaded")

        # switched off: the actions stay and say why they do nothing
        await api.ws(type="config_entries/disable", entry_id=entry_id, disabled_by="user")
        assert await entry_state(api, entry_id) == "not_loaded"
        status, body = await api.call("POST", f"/api/services/{DOMAIN}/test_run", {"minutes": 0}, ok=None)
        assert status >= 400, (status, body)
        rules = await api.call("POST", f"/api/services/{DOMAIN}/heishamon_rules?return_response", {})
        assert "not running" in rules["service_response"]["reason"], rules
        await api.ws(type="config_entries/disable", entry_id=entry_id, disabled_by=None)
        assert await entry_state(api, entry_id) == "loaded"
        print("ok: switched off and on")

        await api.call("DELETE", f"/api/config/config_entries/entry/{entry_id}")
        assert await entry_state(api, entry_id) is None and not await own_entities(api)
        print("ok: removed")
        await api.call("POST", "/api/services/homeassistant/stop", {}, ok=None)


def problems(log):
    """The log's lines that must not be there: something sent in shadow mode, an error or a deprecated use."""
    out = []
    for block in re.split(r"\n(?=\S*\d{4}-\d\d-\d\d \d\d:)", log):
        about = DOMAIN in block or "HeishaOpt" in block
        bad = re.search(r" (ERROR|CRITICAL) |Traceback|Detected |deprecated|will stop working", block)
        # "a custom integration that has not been tested": Home Assistant's notice for every custom integration
        if SENT in block or (about and bad and "has not been tested by Home Assistant" not in block):
            out.append(block.strip())
    return out


def main():
    cfg = os.path.abspath(sys.argv[1])
    make_config(cfg)
    log_path = os.path.join(cfg, "output.log")
    done = False
    with open(log_path, "w", encoding="utf-8") as log:
        hass = subprocess.Popen([sys.executable, "-m", "homeassistant", "-c", cfg], stdout=log,
                                stderr=subprocess.STDOUT, cwd=cfg)     # not the repository: its custom_components
        try:
            asyncio.run(use(hass))
            hass.wait(90)
            done = True
        finally:
            if hass.poll() is None:
                hass.kill()
                hass.wait()
            log.flush()
            with open(log_path, encoding="utf-8") as f:
                text = f.read()
            if not done:
                print("---- Home Assistant's log\n" + text if len(text) < 18000 else text[:9000] + "\n[...]\n" + text[-9000:])
    bad = problems(text)
    assert not bad, "in Home Assistant's log:\n" + "\n".join(bad)
    print("real Home Assistant ok")


if __name__ == "__main__":
    main()
