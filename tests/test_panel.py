"""The HeishaOpt sidebar panel (ha/panel.py): registered once with the right title, icon and URL, visible to non-admins,
hidden by the option, removed on unload; the static files exist; the websocket command returns the sources, the
entity ids by key and the attributes the panel draws."""
import asyncio
import importlib
import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(__file__))
from parts_stub import flat  # noqa: E402
import ha_stub  # noqa: E402

ha_stub.install()
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo")
pkg.__path__ = [PKG]
sys.modules["wpo"] = pkg


def mod(name):
    m = types.ModuleType(name)
    sys.modules[name] = m
    parent, _, child = name.rpartition(".")
    if parent in sys.modules:
        setattr(sys.modules[parent], child, m)
    return m


CALLS = {"panels": [], "removed": [], "static": [], "ws": [], "js": []}
pc = mod("homeassistant.components.panel_custom")


async def register_panel(hass, **kw):
    CALLS["panels"].append(kw)
pc.async_register_panel = register_panel
fe = mod("homeassistant.components.frontend")
fe.async_remove_panel = lambda hass, path: CALLS["removed"].append(path)
fe.add_extra_js_url = lambda hass, url: CALLS["js"].append(url)
http = mod("homeassistant.components.http")


class StaticPathConfig:
    def __init__(self, url, path, cache):
        self.url, self.path, self.cache = url, path, cache
http.StaticPathConfig = StaticPathConfig
wsapi = mod("homeassistant.components.websocket_api")
wsapi.async_register_command = lambda hass, handler: CALLS["ws"].append(handler)
wsapi.websocket_command = lambda schema: (lambda f: f)
wsapi.async_response = lambda f: f
er = sys.modules["homeassistant.helpers.entity_registry"]


class RegEntry:
    def __init__(self, entity_id, unique_id):
        self.entity_id, self.unique_id = entity_id, unique_id
er.async_entries_for_config_entry = lambda reg, entry_id: [
    RegEntry("sensor.wpo_plan_heat", f"{entry_id}_plan_heat"),
    RegEntry("sensor.my_fit", f"{entry_id}_fit_status"),          # renamed by the user: still found by key
    RegEntry("number.wpo_target_temp", f"{entry_id}_target_temp"),
    RegEntry("sensor.other", "elsewhere_x")]

P = importlib.import_module("wpo.ha.panel")


class Http:
    async def async_register_static_paths(self, cfgs):
        CALLS["static"].extend(cfgs)


class Coord:
    def __init__(self):
        flat(self)

    sources = {"room": "sensor.room", "price": "sensor.price"}
    settings = {"price_incl": False, "markup": 0.02, "mode": "shadow"}


class Entry:
    def __init__(self, options=None):
        self.entry_id, self.options, self.runtime_data = "entry1", options or {}, Coord()


class ConfigEntries:
    def __init__(self, entries):
        self.entries = entries
    def async_entries(self, domain):
        return self.entries


hass = ha_stub.Hass()
hass.data, hass.http = {}, Http()
hass.states.set("sensor.wpo_plan_heat", 0.5, {"plan": [{"start": "2026-12-09T17:00:00+00:00", "q_set": 1.0}],
                                              "generated_at": "2026-12-09T17:00:00+00:00"})
hass.states.set("sensor.my_fit", "ok", {"fitted_at": "2026-12-09T13:00:00+00:00", "validation": []})
entry = Entry()
hass.config_entries = ConfigEntries([entry])

# registration: one panel, everyone may view it, the module under the static path with the version
assert asyncio.run(P.async_setup_panel(hass, entry)) is True
assert len(CALLS["panels"]) == 1, CALLS
kw = CALLS["panels"][0]
assert kw["frontend_url_path"] == "heishaopt" and kw["webcomponent_name"] == "heishaopt-panel", kw
assert kw["sidebar_title"] == "HeishaOpt" and kw["sidebar_icon"] == "heishaopt:logo", kw
assert len(CALLS["js"]) == 1 and CALLS["js"][0].startswith("/wp_optimizer_panel/heishaopt-icons.js?v="), CALLS["js"]
assert kw["require_admin"] is False and kw["embed_iframe"] is False, kw
assert kw["module_url"].startswith("/wp_optimizer_panel/heishaopt-panel.js?v="), kw
tag = P.asset_tag()                           # the cache-buster: the frontend files' hash, not the version
assert len(tag) == 10 and kw["module_url"].endswith("?v=" + tag) and kw["config"]["asset"] == tag, (tag, kw)
assert kw["config"]["entry_id"] == "entry1", kw
assert len(CALLS["static"]) == 1 and CALLS["static"][0].url == "/wp_optimizer_panel", CALLS["static"]
assert os.path.isdir(CALLS["static"][0].path)
assert len(CALLS["ws"]) == 1

# a reload: registered again (the old one removed first), static paths and the command not twice
assert asyncio.run(P.async_setup_panel(hass, entry)) is True
assert len(CALLS["panels"]) == 2 and CALLS["removed"] == ["heishaopt"], CALLS
assert len(CALLS["static"]) == 1 and len(CALLS["ws"]) == 1 and len(CALLS["js"]) == 1

# hidden by the option: removed, not registered again; unload removes nothing more
hidden = Entry({P.OPT_HIDE_PANEL: True})
assert asyncio.run(P.async_setup_panel(hass, hidden)) is False
assert len(CALLS["panels"]) == 2 and CALLS["removed"] == ["heishaopt", "heishaopt"], CALLS
P.async_remove_panel(hass)
assert CALLS["removed"] == ["heishaopt", "heishaopt"], CALLS


# the websocket command
class Conn:
    def __init__(self):
        self.result = self.error = None
    def send_result(self, mid, data):
        self.result = (mid, data)
    def send_error(self, mid, code, message):
        self.error = (mid, code, message)


conn = Conn()
asyncio.run(P._ws_panel_data(hass, conn, {"id": 7, "type": P.WS_PANEL_DATA}))
mid, data = conn.result
assert mid == 7 and conn.error is None
json.dumps(data)                                   # serialisable as it is sent
assert data["sources"] == Coord.sources, data["sources"]
assert data["entities"] == {"plan_heat": "sensor.wpo_plan_heat", "fit_status": "sensor.my_fit",
                            "target_temp": "number.wpo_target_temp"}, data["entities"]
assert data["attributes"]["plan_heat"]["attributes"]["plan"][0]["q_set"] == 1.0
assert data["attributes"]["fit_status"]["entity_id"] == "sensor.my_fit"
assert "water_target" not in data["attributes"]    # no such entity: left out, not an error
assert data["settings"]["mode"] == "shadow" and data["notices"] == []
assert data["saving"] is None                      # the measured saving not running: None, not an error
assert data["reload_pending"] is False
# an advanced setting saved, its reload still to come (ha/reload_soon.py): the panel gets the saved value and that it waits
entry.runtime_data.reload_pending, _o = True, entry.options
entry.options = {**(_o or {}), "settings": {"flow_max": 41.0}}
asyncio.run(P._ws_panel_data(hass, conn, {"id": 6, "type": P.WS_PANEL_DATA}))
assert conn.result[1]["reload_pending"] is True and conn.result[1]["settings"]["flow_max"] == 41.0, conn.result[1]["settings"]
assert conn.result[1]["settings"]["mode"] == "shadow"
entry.runtime_data.reload_pending, entry.options = False, _o


class Tracker:
    def panel(self):
        return {"version": 1, "days": [{"date": "2026-12-01", "status": "ok", "saving": 0.5}]}
entry0 = hass.config_entries.async_entries(P.DOMAIN)[0]
hass.data["wp_optimizer_saving"] = {entry0.entry_id: Tracker()}
conn = Conn()
asyncio.run(P._ws_panel_data(hass, conn, {"id": 9, "type": P.WS_PANEL_DATA}))
assert conn.result[1]["saving"]["days"][0]["saving"] == 0.5
assert conn.result[1]["air"] is None               # no params(): the panel shows the station's forecast


# the local air shift's parameters, for the forecast of the air at the outdoor unit (model.local_air)
class Params:
    air_offset, air_sun, air_wind = 0.4, 0.3, -0.6
Coord.params = lambda self: Params()
conn = Conn()
asyncio.run(P._ws_panel_data(hass, conn, {"id": 10, "type": P.WS_PANEL_DATA}))
air = conn.result[1]["air"]
assert air["offset"] == 0.4 and air["sun"] == 0.3 and air["wind"] == -0.6 and air["wind_ref"] > 0, air
json.dumps(conn.result[1])
del Coord.params

# the panel shows the own corrected values (raw readings optional): its series read these entities
JS = open(os.path.join(PKG, "frontend", "heishaopt-panel.js"), encoding="utf-8").read()
for key in ("corrected_flow_temperature", "corrected_return_temperature", "corrected_flow_rate", "house_heat_power",
            "outdoor_air"):
    assert f"hist: 'E:{key}'" in JS, key
assert "S('out_m'" in JS and "hist: 'S:outdoor' }" not in JS   # never the outdoor source as such (may be the HP's)

hass.config_entries = ConfigEntries([])
conn = Conn()
asyncio.run(P._ws_panel_data(hass, conn, {"id": 8, "type": P.WS_PANEL_DATA}))
assert conn.result is None and conn.error[1] == "not_loaded"

# the files the panel loads, and the manifest's dependencies for them
FE = os.path.join(PKG, "frontend")
for f in ("heishaopt-panel.js", "heishaopt-icons.js", "heishaopt-logo.svg", "vendor/uPlot.iife.min.js", "vendor/uPlot.LICENSE"):
    assert os.path.isfile(os.path.join(FE, f)), f
man = json.load(open(os.path.join(PKG, "manifest.json"), encoding="utf-8"))
assert {"frontend", "http", "panel_custom", "websocket_api"} <= set(man["dependencies"]), man
for p in ("strings.json", "translations/en.json"):
    s = json.load(open(os.path.join(PKG, p), encoding="utf-8"))
    assert P.OPT_HIDE_PANEL in s["options"]["step"]["init"]["data"], p         # Configure: only the sidebar switch
# the icon set defines the sidebar icon; without it (old frontend API missing) the panel falls back to the mdi icon
ICONS_JS = open(os.path.join(FE, "heishaopt-icons.js"), encoding="utf-8").read()
assert "customIconsets.heishaopt" in ICONS_JS and "logo:" in ICONS_JS
# HA draws icons with the nonzero fill rule: the H must wind opposite to the rounded square, else it is no hole and the
# sidebar shows a blank square (13 Dec 2026, after the 12 Dec tilt redrew the H clockwise)
import re as _re
_d = _re.search(r'logo: "([^"]+)"', ICONS_JS).group(1)
def _area(sub):
    n = [float(x) for x in _re.findall(r"-?[\d.]+", sub)]
    p = list(zip(n[0::2], n[1::2]))
    return sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p))) / 2
_subs = [x for x in _d.split("M") if x.strip()]
assert len(_subs) == 2, len(_subs)
_box = [(6, 2), (18, 2), (22, 6), (22, 18), (18, 22), (6, 22), (2, 18), (2, 6)]   # the rounded square's corners, same order
_box_a = sum(_box[i][0] * _box[(i + 1) % 8][1] - _box[(i + 1) % 8][0] * _box[i][1] for i in range(8)) / 2
assert _subs[0].startswith("6 2h12") and _box_a > 0 and _area(_subs[1]) < 0, "the H must wind opposite to the square"
for f in ("icon.png", "icon@2x.png", "dark_icon.png", "dark_icon@2x.png",
          "logo.png", "logo@2x.png", "dark_logo.png", "dark_logo@2x.png"):
    assert os.path.isfile(os.path.join(PKG, "brand", f)), f
del fe.add_extra_js_url
hass.data = {}
CALLS["panels"].clear()
assert asyncio.run(P.async_setup_panel(hass, Entry())) is True
assert CALLS["panels"][-1]["sidebar_icon"] == "mdi:heat-pump", CALLS["panels"][-1]
# the first days' notice (first_days_notice): from the first start until the first applied fit and 3 days; none for an
# install from before the mark (first_start 0 / None); a link to the First days page
NS = types.SimpleNamespace
T0 = 1_800_000_000.0
fd = lambda start, applied, now, mode="shadow": P.first_days_notice(
    NS(first_start=start, local_fit=NS(fit_applied_at=applied), settings={"mode": mode}), now)
n = fd(T0, None, T0 + 3600)
assert n and n["id"] == "first_days" and n["level"] == "info" and "default house values" in n["text"], n
assert "heronimonimo.github.io/HeishaOpt/first-days/" in n["text"] and "shadow" in n["text"], n["text"]
assert "fit of your house is applied" in fd(T0, T0 + 7200, T0 + 86400)["text"]        # applied, but still day 1
assert fd(T0, None, T0 + 10 * 86400)                                                 # no applied fit yet: still shown
assert fd(T0, T0 + 7200, T0 + 3 * 86400 + 1) is None                                 # applied and 3 days: gone
assert fd(0.0, 0.0, T0) is None and fd(None, None, T0) is None                       # an older install: never
assert "Mode is on" in fd(T0, None, T0 + 60, "on")["text"]
assert P.notices(None) == [] and P.notices(NS(first_start=None, local_fit=NS(fit_applied_at=None), settings={})) == []
# the all-in price now and its parts (Settings → Costs and tariff; issue #10: to check against the bill)
I = importlib.import_module("wpo.plan.inputs")
b = I.price_breakdown(0.10, "from sensor.np", {"price_incl": False, "markup": 0.02, "energy_tax": 0.1016, "vat": 21})
assert abs(b["all_in"] - (0.10 + 0.02 + 0.1016) * 1.21) < 1e-12 and abs(b["ex_vat"] + b["vat"] - b["all_in"]) < 1e-12, b
assert b["base_from"] == "from sensor.np" and b["incl"] is False
assert I.price_breakdown(0.27, "x", {"price_incl": True}) == {"base": 0.27, "base_from": "x", "incl": True, "all_in": 0.27}
assert I.price_breakdown(None, "x", {}) is None
from datetime import timezone as _tzu   # noqa: E402
sys.modules["homeassistant.util.dt"].get_default_time_zone = lambda: _tzu.utc
st = {"tariff": "fixed", "tariff_price": 0.3, "price_incl": False, "markup": 0.0, "energy_tax": 0.1, "vat": 10}
pn = P.price_now_info(NS(settings=st, planner=NS(), sources={}, hass=None))
assert pn["base_from"] == "from the fixed tariff setting" and abs(pn["all_in"] - 0.44) < 1e-12, pn
# the past weather of the sun, wind and humidity graphs (wp_optimizer/weather_past): the stored Open-Meteo hours in the
# window, [ts, wind, sun, humidity]; an hour with none of the three left out; a short stored row padded; the sun, stored
# at the end of its hour, given with the hour it belongs to (the last hour: the last known)
from wpo.history.weather_history import WeatherHistory  # noqa: E402
_wh = WeatherHistory()
_wh.load([[3600, 5.0, 12.0, 0.0, 90.0], [7200, 4.0, None, None, None], [10800, 3.0, 8.0], [14400, 2.0, 9.0, 150.0, 70.0]])
_c = Coord(); _c.wx_hist = _wh
assert P.weather_past(_c, 0, 20000) == [[3600, 12.0, None, 90.0], [10800, 8.0, 150.0, None], [14400, 9.0, 150.0, 70.0]], P.weather_past(_c, 0, 20000)
assert P.weather_past(_c, 4000, 12000) == [[10800, 8.0, 150.0, None]]
assert P.weather_past(Coord(), 0, 1e9) == []                     # no history yet
_e = Entry(); _e.runtime_data = _c
hass.config_entries = ConfigEntries([_e])
conn = Conn()
asyncio.run(P.ws_weather_past(hass, conn, {"id": 11, "type": P.WS_WEATHER_PAST, "start": 0, "end": 20000}))
assert conn.error is None and conn.result[0] == 11 and len(conn.result[1]["rows"]) == 3, conn.result
json.dumps(conn.result[1])
print("panel ok")
