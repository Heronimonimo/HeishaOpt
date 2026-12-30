"""Minimal stand-ins for the Home Assistant modules the coordinator imports, so its logic can be
exercised outside HA. Only what the coordinator touches is implemented."""
import os
import sys
import types
from datetime import datetime, timedelta, timezone

os.environ.setdefault("HEISHAOPT_PLAN_IN_THREAD", "1")      # no child process per plan (tests/test_plan_process.py has its own)


def install():
    def mod(name):
        m = types.ModuleType(name)
        sys.modules[name] = m
        return m

    ha = mod("homeassistant")
    ce = mod("homeassistant.config_entries")
    core = mod("homeassistant.core")
    helpers = mod("homeassistant.helpers")
    ev = mod("homeassistant.helpers.event")
    storage = mod("homeassistant.helpers.storage")
    er = mod("homeassistant.helpers.entity_registry")
    ir = mod("homeassistant.helpers.issue_registry")
    ir.ISSUES = []
    ir.IssueSeverity = types.SimpleNamespace(WARNING="warning", ERROR="error")
    ir.async_create_issue = lambda hass, domain, issue_id, **kw: ir.ISSUES.append((domain, issue_id, kw))
    ir.DELETED = []
    ir.async_delete_issue = lambda hass, domain, issue_id: ir.DELETED.append((domain, issue_id))
    hconst = sys.modules.get("homeassistant.const") or mod("homeassistant.const")
    hconst.EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
    util = mod("homeassistant.util")
    dtm = mod("homeassistant.util.dt")
    comps = mod("homeassistant.components")
    rec = mod("homeassistant.components.recorder")
    stats = mod("homeassistant.components.recorder.statistics")
    hist = mod("homeassistant.components.recorder.history")
    ha.config_entries, ha.core, ha.helpers, ha.util, ha.components = ce, core, helpers, util, comps
    helpers.event, helpers.storage, helpers.entity_registry, helpers.issue_registry = ev, storage, er, ir
    util.dt = dtm
    comps.recorder = rec
    rec.statistics, rec.history = stats, hist

    class ConfigEntry:
        def __init__(self, options):
            self.options, self.entry_id = options, "entry1"
    ce.ConfigEntry = ConfigEntry
    ce.ConfigEntryState = types.SimpleNamespace(LOADED="loaded")
    helpers.config_validation = mod("homeassistant.helpers.config_validation")
    helpers.config_validation.config_entry_only_config_schema = lambda domain: None
    core.HomeAssistant = object
    core.callback = lambda f: f
    ev.async_call_later = lambda hass, delay, action: (lambda: None)
    ev.async_track_state_change_event = lambda hass, ids, action: (lambda: None)
    ev.async_track_time_interval = lambda hass, action, interval: (lambda: None)
    ev.async_track_time_change = lambda hass, action, **kw: (lambda: None)

    class Store:
        def __init__(self, hass, version, key):
            self.data = None
        async def async_load(self):
            return self.data
        def async_delay_save(self, fn, delay):
            self.data = fn()
        async def async_save(self, data):
            self.data = data
    storage.Store = Store

    class Reg:
        def __init__(self, hass):
            self.entities = hass.registry
    er.async_get = lambda hass: Reg(hass)

    tz = timezone(timedelta(hours=1))
    dtm.utcnow = lambda: datetime.now(timezone.utc)
    dtm.now = lambda: datetime.now(tz)
    dtm.get_default_time_zone = lambda: tz
    dtm.utc_from_timestamp = lambda t: datetime.fromtimestamp(t, timezone.utc)
    dtm.parse_datetime = lambda s: datetime.fromisoformat(s)
    dtm.as_local = lambda d: d.astimezone()
    rec.get_instance = lambda hass: None
    stats.statistics_during_period = lambda *a, **k: {}
    hist.get_significant_states = lambda *a, **k: {}


class State:
    def __init__(self, entity_id, state, attributes=None):
        self.entity_id, self.state, self.attributes = entity_id, str(state), attributes or {}
        self.domain = entity_id.split(".")[0]


class States:
    def __init__(self):
        self.d = {}
    def get(self, eid):
        return self.d.get(eid)
    def set(self, eid, state, attrs=None):
        self.d[eid] = State(eid, state, attrs)
    def async_all(self, domains=None):
        doms = [domains] if isinstance(domains, str) else (domains or [])
        return [s for s in self.d.values() if not doms or s.domain in doms]


class Bus:
    def __init__(self):
        self.once = []                                 # (event, callback) of async_listen_once
    def async_listen(self, event, cb):
        return lambda: None
    def async_listen_once(self, event, cb):
        self.once.append((event, cb))
        return lambda: None


class Services:
    def __init__(self, forecast):
        self.forecast = forecast
        self.calls = []                                # non-weather service calls (steering)
    async def async_call(self, domain, service, data, blocking=False, return_response=False):
        if domain != "weather":
            self.calls.append((domain, service, dict(data)))
            return None
        if self.forecast is None:
            raise RuntimeError("weather unavailable")
        return {data["entity_id"]: {"forecast": self.forecast}}


class Config:
    """hass.config: path() under a temporary directory per test process."""
    def __init__(self):
        import tempfile
        self.config_dir = tempfile.mkdtemp(prefix="wpo_test_")
    def path(self, *parts):
        import os
        return os.path.join(self.config_dir, *parts)


class Hass:
    def __init__(self, forecast=None):
        self.states, self.bus, self.services, self.registry = States(), Bus(), Services(forecast), {}
        self.config = Config()
    async def async_add_executor_job(self, fn, *args):
        return fn(*args)
    def async_create_task(self, coro):
        import asyncio
        return asyncio.ensure_future(coro)
    def async_create_background_task(self, coro, name):
        return self.async_create_task(coro)
