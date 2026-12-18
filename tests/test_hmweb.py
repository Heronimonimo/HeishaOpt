"""HeishaMon setup (heatpump/heishamon_web.py) against a fake HeishaMon that behaves like its firmware (webfunctions.cpp saveSettings):
unsent checkboxes reset to disabled, a password made only of '*' is kept, /getsettings masks passwords. Only the two
keys change; the read-back verifies; nothing posted when they are already on; no password in the log."""
import asyncio, importlib, logging, os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import flow_stub
flow_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
W = importlib.import_module("wpo.heatpump.heishamon_web")
asyncio.set_event_loop(asyncio.new_event_loop())
run = lambda c: asyncio.get_event_loop().run_until_complete(c)

CHECKBOXES = ("use_1wire", "use_s0", "hotspot", "listenonly", "rules_mqtt_events", "force_rules", "logMqtt", "logHexdump",
              "logSerial1", "optionalPCB", "opentherm", "topics_heatcool", "topics_zone2", "topics_dhw_heaters",
              "topics_diagnostics", "topics_buffer_solar_pool", "topics_bivalent", "topics_external_sgready",
              "topics_installer")


class FakeHeishaMon:
    def __init__(self, broken_key=None):
        self.cfg = {"wifi_hostname": "HeishaMon", "description": "", "wifi_password": "s3cret-wifi", "wifi_ssid": "net",
                    "ota_password": "heisha", "mqtt_topic_base": "panasonic_heat_pump", "mqtt_server": "192.0.2.5",
                    "mqtt_port": "1883", "mqtt_username": "hm", "mqtt_password": "s3cret-mqtt", "ntp_servers": "pool.ntp.org",
                    "timezone": 0, "waitTime": 5, "waitDallasTime": 5, "dallasResolution": 12, "updateAllTime": 300,
                    "updataAllDallasTime": 300, "s0_1_ppkwh": 1000, "gpio_1_mode": 0,
                    **{k: "disabled" for k in CHECKBOXES}}
        self.cfg.update(use_s0="enabled", topics_heatcool="enabled", topics_dhw_heaters="enabled", logMqtt="enabled")
        self.posts, self.broken_key = [], broken_key

    async def get_json(self, path):
        assert path == "/getsettings"
        out = {k: v for k, v in self.cfg.items() if k != "ota_password"}
        for k in ("wifi_password", "mqtt_password"):
            out[k] = "*" * len(self.cfg[k])
        return out

    async def post_form(self, path, fields):
        assert path == "/savesettings"
        self.posts.append(list(fields))
        new = dict(self.cfg)
        for k in CHECKBOXES:
            new[k] = "disabled"                     # unchecked checkboxes are not posted
        for k, v in fields:
            if k in ("wifi_password", "mqtt_password"):
                if any(c != "*" for c in v):
                    new[k] = v
            elif k != self.broken_key:
                new[k] = v
        self.cfg = new


hm = FakeHeishaMon()
before = dict(hm.cfg)
logging.basicConfig(level=logging.DEBUG)
records = []
logging.getLogger("wpo.heatpump.heishamon_web").addHandler(type("H", (logging.Handler,), {"emit": lambda self, r: records.append(r.getMessage())})())
res = run(W.enable(hm))
assert res["enabled"] == ["topics_installer", "rules_mqtt_events"] and not res["not_on"] and not res["changed"], res
assert hm.cfg["topics_installer"] == "enabled" and hm.cfg["rules_mqtt_events"] == "enabled"
for k in before:                                    # everything else as it was, passwords included
    if k not in W.SETUP_KEYS:
        assert str(hm.cfg[k]) == str(before[k]), (k, hm.cfg[k], before[k])
form = dict(hm.posts[0])
assert form["wifi_password"] == "*" * 11 and form["mqtt_password"] == "*" * 11 and "ota_password" not in form
assert form["use_s0"] == "enabled" and "hotspot" not in form          # a checkbox only when on, as a browser posts
assert not any("s3cret" in r for r in records), records
print("enable:", W.result_text(res))

# already on: nothing posted
res = run(W.enable(hm))
assert hm.posts.__len__() == 1 and res["already"] == ["topics_installer", "rules_mqtt_events"] and not res["enabled"]

# a HeishaMon that does not take the key: the read-back says so
hm2 = FakeHeishaMon(broken_key="rules_mqtt_events")
res = run(W.enable(hm2))
assert res["not_on"] == ["rules_mqtt_events"] and res["enabled"] == ["topics_installer"], res
assert "NOT on" in W.result_text(res)

# an older HeishaMon without the key: not posted, reported
hm3 = FakeHeishaMon(); del hm3.cfg["rules_mqtt_events"]
res = run(W.enable(hm3))
assert res["unknown"] == ["rules_mqtt_events"] and res["enabled"] == ["topics_installer"], res
assert "rules_mqtt_events" not in dict(hm3.posts[0])

# unreachable
class Down:
    async def get_json(self, path):
        raise W.HmError("GET /getsettings: ClientConnectorError")
try:
    run(W.enable(Down())); raise SystemExit("no error")
except W.HmError:
    pass
assert W.host_from_url("http://192.0.2.10") == "192.0.2.10" and W.host_from_url("192.0.2.10:80") == "192.0.2.10:80"

# the panel's HeishaMon setup (Settings → Advanced): shows the state, posts only on turn_on (after the confirmation)
IR = types.SimpleNamespace(deleted=[])
IR.async_delete_issue = lambda h, d, i: IR.deleted.append(i)
sys.modules["homeassistant.helpers.issue_registry"] = IR
sys.modules["homeassistant.helpers"].issue_registry = IR
hass = types.SimpleNamespace(config_entries=flow_stub.ConfigEntries())
entry = flow_stub.Entry({"heishamon_host": "192.0.2.10"})
hm4 = FakeHeishaMon()
fac = lambda h, host: hm4
r, err = run(W.panel_setup(hass, entry, client_factory=fac))
assert err is None and r["host"] == "192.0.2.10" and "Installer settings: off" in r["lines"] and "Installer settings" in r["off"] and not hm4.posts, r
r, err = run(W.panel_setup(hass, entry, turn_on=True, client_factory=fac))
assert err is None and r["done"] and r["ok"] and hm4.cfg["topics_installer"] == "enabled", r
assert IR.deleted == ["heishamon_installer_topics"]
r, err = run(W.panel_setup(hass, entry, client_factory=fac))
assert err is None and r["off"] == [] and all(l.endswith(": on") for l in r["lines"]), r
r, err = run(W.panel_setup(hass, entry, client_factory=lambda h, host: Down()))
assert r is None and "did not answer" in err
r, err = run(W.panel_setup(hass, entry, turn_on=True, client_factory=lambda h, host: Down()))
assert r is None and "could not be reached" in err
r, err = run(W.panel_setup(hass, flow_stub.Entry({}), client_factory=fac))       # no device, no host: Reconfigure
assert r is None and "Reconfigure" in err
# a POST that fails is not the verdict (ServerDisconnectedError, 18 Dec 2026): read back after a wait, post once more
W.SAVE_RETRY_WAIT_S = 0


class Dropping(FakeHeishaMon):
    """drops the first `drop` POSTs; `save_then_drop`: saves, then drops the reply (as a lost 301)"""
    def __init__(self, drop=1, save_then_drop=False):
        super().__init__(); self.drop, self.save_then_drop, self.tries = drop, save_then_drop, 0

    async def post_form(self, path, fields):
        self.tries += 1
        if self.save_then_drop:
            await super().post_form(path, fields)
            raise W.HmError("POST /savesettings: ServerDisconnectedError")
        if self.tries <= self.drop:
            raise W.HmError("POST /savesettings: ServerDisconnectedError")
        await super().post_form(path, fields)


d = Dropping(drop=1)                                  # dropped once: the second POST saves
res = run(W.enable(d))
assert d.tries == 2 and res["enabled"] == ["topics_installer", "rules_mqtt_events"] and not res["not_on"] and not res["changed"], res
d = Dropping(save_then_drop=True)                     # saved, the reply lost: no second POST
res = run(W.enable(d))
assert d.tries == 1 and res["enabled"] == ["topics_installer", "rules_mqtt_events"] and not res["not_on"], res
d = Dropping(drop=5)                                  # dropped every time: reported as not on, no exception
res = run(W.enable(d))
assert d.tries == 2 and res["not_on"] == ["topics_installer", "rules_mqtt_events"] and "NOT on" in W.result_text(res), res
assert not any("s3cret" in r for r in records), records

# the real client: every request asks HeishaMon to close the connection (it drops kept-alive ones: the shared
# session's reuse gave ServerDisconnectedError on POST /savesettings, 11 Dec 2026)
seen = []


class _Resp:
    status = 200
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def json(self, content_type=None): return {"x": 1}
    async def text(self): return ""


class _Sess:
    opened = closed = 0
    async def __aenter__(self): _Sess.opened += 1; return self
    async def __aexit__(self, *a): _Sess.closed += 1; return False
    def get(self, url, **kw): seen.append(("GET", kw.get("headers"))); return _Resp()
    def post(self, url, **kw): seen.append(("POST", kw.get("headers"))); return _Resp()


if "aiohttp" not in sys.modules:
    try:
        import aiohttp  # noqa: F401
    except ImportError:                                     # a stand-in: only what the client touches
        sys.modules["aiohttp"] = types.SimpleNamespace(ClientTimeout=lambda total=None: None, ClientError=OSError)
cl = W.HmClient(None, "192.0.2.10"); cl._session = lambda: _Sess()
run(cl.get_json("/getsettings")); run(cl.post_form("/savesettings", [("a", "b")])); run(cl.get_text("/x"))
assert len(seen) == 3 and all(h == {"Connection": "close"} for _, h in seen), seen
assert _Sess.opened == _Sess.closed == 3              # a session (a connection) of its own per request, closed after
src = open(W.__file__).read()
assert "force_close=True" in src and "async_get_clientsession" not in src   # never the shared, connection-pooling session
print("hmweb tests ok")
