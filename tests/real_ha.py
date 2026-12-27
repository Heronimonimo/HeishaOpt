"""HeishaOpt in a real Home Assistant (GitHub only, .github/workflows/tests.yml: the oldest supported version and the
newest): starts `hass` with a made-up HeishaMon, a room sensor and a price sensor, goes through the setup as a user
does (Home Assistant's own web API), waits for the first plan, calls the actions, downloads the diagnostics, reloads
and removes HeishaOpt. In shadow mode nothing may be sent to the heat pump, and Home Assistant's log may hold no error
or deprecation warning about HeishaOpt.

With MEMORY_TEST set (the job runs it in a control group with a memory limit, as on a small machine) also a heavy plan
within that limit. No hot water in the plan: that needs days of history (tests/test_plan_extremes.py). What happens
when memory runs out: tests/plan_out_of_memory.py.

With UPDATE_FROM set (the folder of an older HeishaOpt, custom_components/wp_optimizer of the last release) an update
instead: set up with the older one, settings of before added that later versions no longer have or no longer allow, then
this version on the same configuration: it loads, keeps the settings, makes a new plan and logs no error.

Usage: python tests/real_ha.py CONFIG_DIR (an empty folder; Home Assistant installed in this Python)."""
import asyncio
import datetime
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
MEMORY_TEST = bool(os.environ.get("MEMORY_TEST"))
UPDATE_FROM = os.environ.get("UPDATE_FROM")
# stored by an older HeishaOpt: what stays, and what has gone or changed since (the settings review, 26 Dec 2026)
TARGET = 20.5                                   # its own entity: kept by Home Assistant, not in the entry
KEPT = {"min_on": 45, "flow_max": 41}
GONE = {"flow_min": 25, "target_low": 24, "pump_dt_k": 4.5, "heater_kw": 3, "heating_liquid": "glycol"}
OLD_OPTIONS = {"hide_panel": True, "heat_sources": [
    {"name": "Stove", "kind": "fuel", "on_entity": "sensor.stove_temperature", "threshold": 35, "power_entity": None,
     "own_room": True, "own_room_below_c": 5}]}
OVER = {"tank_target_max": 55}                   # above what a J reaches by itself
HEAVY = {"min_on": 120, "min_off": 60}           # what makes a plan large
MB = 1024 * 1024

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
    scan_interval: 5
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
    def __init__(self, name, topic, state, unit):
        self._attr_should_poll = topic == "TOP6"           # the outlet: a new reading every 5 s, as HeishaMon gives
        self._attr_name = "Panasonic heat pump " + name.replace("_", " ")
        self._attr_unique_id = "panasonic_heat_pump-main-" + topic
        if "{platform}" in ("switch", "binary_sensor"):
            self._attr_is_on = state
        else:
            self._attr_native_value, self._attr_native_unit_of_measurement = state, unit
        if "{platform}" == "number":
            self._attr_native_min_value, self._attr_native_max_value = 0, 254

    async def async_update(self):
        self._attr_native_value = 30.0 if self._attr_native_value != 30.0 else 30.25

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


def put_heishaopt(cfg, source):
    """HeishaOpt from this folder into the configuration, in place of what is there."""
    own = os.path.join(cfg, "custom_components", DOMAIN)
    shutil.rmtree(own, ignore_errors=True)
    shutil.copytree(source, own)
    tuning = os.path.join(own, "tuning.yaml")            # no 3 minutes for the room sensor to settle at every start
    if not os.path.exists(tuning):                       # (up to 2026.12.0b56 in settings.yaml)
        tuning = os.path.join(own, "settings.yaml")
    with open(tuning, encoding="utf-8") as f:
        text, n = re.subn(r"room_settle_s: \d+", "room_settle_s: 5", f.read())
    assert n == 1
    write(tuning, text)


def make_config(cfg, source):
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
    put_heishaopt(cfg, source)


class Memory:
    """The memory of the control group this test and Home Assistant run in (Linux, version 2)."""

    def __init__(self):
        with open("/proc/self/cgroup", encoding="ascii") as f:
            self.dir = "/sys/fs/cgroup" + f.read().strip().split("::")[1]
        self.peak = 0.0
        self.limit = self.read("memory.max")

    def read(self, name):
        with open(os.path.join(self.dir, name), encoding="ascii") as f:
            return f.read().strip()

    def used_mb(self):
        """What the processes and the system hold for them (without the caches: the system takes those back)."""
        stat = dict(line.split() for line in self.read("memory.stat").splitlines())
        return (sum(int(stat[k]) for k in ("anon", "kernel", "shmem")) - int(stat["slab_reclaimable"])) / MB

    async def watch(self):
        while True:
            self.peak = max(self.peak, self.used_mb())
            await asyncio.sleep(0.1)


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

    async def refused(self, action, data):
        """Why Home Assistant refuses this action, called as the interface does."""
        res = await self.ws(ok=False, type="call_service", domain=DOMAIN, service=action, service_data=data)
        assert not res["success"], (action, data, res)
        return str(res["error"])

    async def ws(self, ok=True, **msg):
        """One websocket command's result (ok False: the whole answer, also an error)."""
        async with self.s.ws_connect(URL + "/api/websocket", max_msg_size=0) as w:
            await w.receive_json()
            await w.send_json({"type": "auth", "access_token": self.head["Authorization"].split()[1]})
            assert (await w.receive_json())["type"] == "auth_ok"
            await w.send_json({"id": 1, **msg})
            res = await w.receive_json()
            if not ok:
                return res
            assert res.get("success"), f"{msg}: {str(res)[:600]}"
            return res["result"]


async def until(what, limit_s, check, hass, status=None):
    """Wait for check(); status() is shown whenever it changes (what HeishaOpt says it is doing)."""
    end, start, said = time.time() + limit_s, time.time(), None
    while time.time() < end:
        assert hass.poll() is None, f"Home Assistant stopped while waiting for {what}"
        try:
            got = await check()
        except aiohttp.ClientError:
            got = None
            now = said
        else:
            now = await status() if status else None
        if now != said:
            said = now
            print(f"  {time.time() - start:.0f} s: {said}")
        if got:
            print(f"ok: {what} ({time.time() - start:.0f} s)")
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


async def set_up(api, entry_id=None):
    """The setup, from the first screen to the new entry; its id. With entry_id: Reconfigure with More settings, each
    form sent as it is shown."""
    path = "/api/config/config_entries/flow"
    given = {"room": ROOM, "price": PRICE, "tariff": "dynamic"} if entry_id is None else {"advanced": True}
    step = await api.call("POST", path, {"handler": DOMAIN, "show_advanced_options": False,
                                         **({} if entry_id is None else {"entry_id": entry_id})})
    for _ in range(12):
        print("setup:", step["type"], step.get("step_id"), step.get("errors") or "")
        if step["type"] == "create_entry":
            return step["result"]["entry_id"]
        if entry_id is not None and step["type"] == "abort":
            assert step["reason"] == "reconfigure_successful", step
            return entry_id
        assert step["type"] in ("form", "menu") and not step.get("errors"), step
        data = ({"next_step_id": "model_continue"} if step["type"] == "menu" else answers(step["data_schema"], given))
        step = await api.call("POST", f"{path}/{step['flow_id']}", data)
    raise AssertionError("the setup does not end")


async def entry_state(api, entry_id):
    entries = await api.call("GET", "/api/config/config_entries/entry")
    return next((e["state"] for e in entries if e["entry_id"] == entry_id), None)


async def loaded(api, entry_id):
    return await entry_state(api, entry_id) == "loaded"


async def own_entities(api):
    return [e for e in await api.ws(type="config/entity_registry/list") if e["platform"] == DOMAIN]


async def plan_state(api, own, after=0.0):
    """The state of the plan's sensor, once a plan was made after that time (else None)."""
    for s in await api.call("GET", "/api/states"):
        made = s["attributes"].get("generated_at") if s["entity_id"] in own else None
        if made and datetime.datetime.fromisoformat(made).timestamp() > after:
            return s
    return None


def doing(api, own):
    """What HeishaOpt says it is doing: its plan status and its activity."""
    ids = [next(e for e in own if e.endswith(k)) for k in ("plan_status", "activity")]

    async def status():
        return " | ".join(s["state"] for s in await api.call("GET", "/api/states") if s["entity_id"] in ids)
    return status


async def little_memory(api, own, hass):
    """The usual plan and a heavy one within the memory limit."""
    mem = Memory()
    print(f"memory limit {int(mem.limit) / MB:.0f} MB, in use {mem.used_mb():.0f} MB")
    watch = asyncio.create_task(mem.watch())
    replan = next(e for e in own if e.startswith("button.") and e.endswith("replan_now"))

    async def press():
        await api.call("POST", "/api/services/button/press", {"entity_id": replan})

    t = time.time()
    await press()
    took = time.time() - t      # the button answers once the plan is made; its sensor can follow a little later
    await until("the usual plan", PLAN_S, lambda: plan_state(api, own, t), hass, doing(api, own))
    print(f"ok: the usual plan, at most {mem.peak:.0f} MB in use, {took:.1f} s")
    for key, value in HEAVY.items():
        await api.ws(type=f"{DOMAIN}/set_setting", key=key, value=value)
    t, mem.peak = time.time(), 0.0
    await until("a heavy plan", PLAN_S, lambda: plan_state(api, own, t), hass, doing(api, own))
    print(f"ok: at most {mem.peak:.0f} MB in use")
    watch.cancel()


async def started(api, hass, head=None):
    """Home Assistant has started, and we are signed in (head: as before)."""
    async def answers_now():
        async with api.s.get(URL + ("/api/onboarding" if head is None else "/manifest.json")) as r:
            return r.status == 200
    await until("Home Assistant answers", START_S, answers_now, hass)
    if head is None:
        await api.sign_in()
    else:
        api.head = head

    async def running():
        return (await api.call("GET", "/api/config")).get("state") == "RUNNING"
    await until("Home Assistant started", START_S, running, hass)
    print("Home Assistant", (await api.call("GET", "/api/config"))["version"])


async def use_older(hass):
    """The setup and a first plan with the older HeishaOpt; what the update needs."""
    async with aiohttp.ClientSession() as session:
        api = Api(session)
        await started(api, hass)
        entry_id = await set_up(api)
        own = {e["entity_id"] for e in await own_entities(api)}
        await until("a plan of the older version", PLAN_S, lambda: plan_state(api, own), hass, doing(api, own))
        await api.call("POST", "/api/services/number/set_value",
                       {"entity_id": "number.wpo_target_temp", "value": TARGET})
        await api.call("POST", "/api/services/homeassistant/stop", {}, ok=None)
        return api.head, entry_id, own


def store_older(cfg, entry_id):
    """The settings of before in the stored entry, as an installation of some weeks has them."""
    path = os.path.join(cfg, ".storage", "core.config_entries")
    with open(path, encoding="utf-8") as f:
        store = json.load(f)
    entry = next(e for e in store["data"]["entries"] if e["entry_id"] == entry_id)
    entry["options"].update(OLD_OPTIONS)
    entry["options"].setdefault("settings", {}).update({**KEPT, **GONE, **OVER})
    write(path, json.dumps(store))


async def use_updated(hass, head, entry_id, own_before, stopped):
    """This version on the older one's configuration."""
    async with aiohttp.ClientSession() as session:
        api = Api(session)
        await started(api, hass, head)
        assert await entry_state(api, entry_id) == "loaded", await entry_state(api, entry_id)
        own = {e["entity_id"] for e in await own_entities(api)}
        print("entities: gone", sorted(own_before - own), "new", sorted(own - own_before))
        assert len(own) > 20
        await until("a new plan", PLAN_S, lambda: plan_state(api, own, stopped), hass, doing(api, own))
        assert await api.ws(type=f"{DOMAIN}/panel_data")
        assert "heishaopt" in await api.ws(type="get_panels"), "no panel in the sidebar"
        diag = (await api.call("GET", f"/api/diagnostics/config_entry/{entry_id}"))["data"]
        now = diag["settings"]
        assert {k: now.get(k) for k in KEPT} == KEPT, now
        assert now["target_temp"] == TARGET, now["target_temp"]
        assert not set(GONE) & set(now), sorted(set(GONE) & set(now))
        print("tank_target_max:", now.get("tank_target_max"))

        # a setting changed and a reload with the older options still there
        await api.ws(type=f"{DOMAIN}/set_setting", key="min_on", value=60)
        await api.call("POST", f"/api/config/config_entries/entry/{entry_id}/reload", {})
        assert await entry_state(api, entry_id) == "loaded"
        diag = (await api.call("GET", f"/api/diagnostics/config_entry/{entry_id}"))["data"]
        assert diag["settings"]["min_on"] == 60, diag["settings"]
        print("ok: updated, a setting changed, reloaded")

        await set_up(api, entry_id)
        await until("loaded again after Reconfigure", 60, lambda: loaded(api, entry_id), hass)
        diag = (await api.call("GET", f"/api/diagnostics/config_entry/{entry_id}"))["data"]
        sources = diag["options"]["heat_sources"]
        assert [x["name"] for x in sources] == ["Stove"] and "threshold" not in sources[0], sources
        assert diag["settings"]["target_temp"] == TARGET, diag["settings"]
        print("ok: Reconfigure with the older options")
        await api.call("POST", "/api/services/homeassistant/stop", {}, ok=None)


async def use(hass):
    async with aiohttp.ClientSession() as session:
        api = Api(session)
        await started(api, hass)
        entry_id = await set_up(api)
        assert await entry_state(api, entry_id) == "loaded", await entry_state(api, entry_id)
        ents = await own_entities(api)
        states = {s["entity_id"]: s for s in await api.call("GET", "/api/states")}
        lost = [e["entity_id"] for e in ents if not e["disabled_by"] and e["entity_id"] not in states]
        assert len(ents) > 20 and not lost, (len(ents), lost)
        print("entities:", len(ents))

        own = {e["entity_id"] for e in ents}
        plan = await until("a plan", PLAN_S, lambda: plan_state(api, own), hass, doing(api, own))
        print("plan:", plan["entity_id"], plan["state"], plan["attributes"].get("message"))
        assert await api.ws(type="wp_optimizer/panel_data")

        if MEMORY_TEST:
            await little_memory(api, own, hass)

        # the actions: an answer, and a clear error for a wrong value
        services = {d["domain"]: d["services"] for d in await api.call("GET", "/api/services")}
        assert set(services[DOMAIN]) >= {"set_pump_curve", "test_run", "heishamon_rules"}, services[DOMAIN]
        rules = await api.call("POST", f"/api/services/{DOMAIN}/heishamon_rules?return_response", {})
        assert rules["service_response"]["rules"], rules
        why = await api.refused("test_run", {"target": "warm"})
        assert "expected float" in why, why

        diag = await api.call("GET", f"/api/diagnostics/config_entry/{entry_id}")
        assert diag["data"], diag

        await api.call("POST", f"/api/config/config_entries/entry/{entry_id}/reload", {})
        assert await entry_state(api, entry_id) == "loaded"
        assert {e["entity_id"] for e in await own_entities(api)} == own
        print("ok: reloaded")

        # switched off: the actions stay and say why they do nothing
        await api.ws(type="config_entries/disable", entry_id=entry_id, disabled_by="user")
        assert await entry_state(api, entry_id) == "not_loaded"
        why = await api.refused("test_run", {"minutes": 0})
        assert "not running" in why, why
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
        # not ours: Home Assistant's notice for every custom integration, and its line for an action it refused (use())
        usual = ("has not been tested by Home Assistant" in block
                 or re.search(r"\[homeassistant\.components\.websocket_api\S*\] \[\d+\] HeishaOpt is not running$",
                              block.strip()))
        if SENT in block or (about and bad and not usual):
            out.append(block.strip())
    return out


def run(cfg, job, log_name="output.log"):
    """Home Assistant started, used by this job until it has stopped; (the job's answer, the log)."""
    log_path = os.path.join(cfg, log_name)
    done = False
    with open(log_path, "w", encoding="utf-8") as log:
        hass = subprocess.Popen([sys.executable, "-m", "homeassistant", "-c", cfg], stdout=log,
                                stderr=subprocess.STDOUT, cwd=cfg)     # not the repository: its custom_components
        try:
            got = asyncio.run(job(hass))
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
                print("---- Home Assistant's log")
                print(text if len(text) < 18000 else text[:9000] + "\n[...]\n" + text[-9000:])
    return got, text


def main():
    cfg = os.path.abspath(sys.argv[1])
    here = os.path.join(ROOT, "custom_components", DOMAIN)
    if UPDATE_FROM:
        make_config(cfg, UPDATE_FROM)
        (head, entry_id, own), _ = run(cfg, use_older, "older.log")
        store_older(cfg, entry_id)
        put_heishaopt(cfg, here)
        stopped = time.time()
        _, text = run(cfg, lambda hass: use_updated(hass, head, entry_id, own, stopped))
    else:
        make_config(cfg, here)
        _, text = run(cfg, use)
    bad = problems(text)
    assert not bad, "in Home Assistant's log:\n" + "\n".join(bad)
    print("real Home Assistant ok")


if __name__ == "__main__":
    main()
