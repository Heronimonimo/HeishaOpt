"""Download diagnostics (diagnostics.py): the version, Model, mode, health, plan and fit messages, sources and settings of
a running coordinator, HeishaMon's address redacted; no crash before the coordinator is loaded."""
import importlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_config_flow as T  # noqa: E402  stand-in HA, the package as "wpo", make_hass

D = importlib.import_module("wpo.diagnostics")
CO = importlib.import_module("wpo.coordinator")
ConfigEntry = sys.modules["homeassistant.config_entries"].ConfigEntry
entry = ConfigEntry({"room": "sensor.living_room_temperature", "heishamon_host": "192.168.1.50",
                     "settings": {"markup": 0.03}})
co = CO.WpoCoordinator(T.make_hass(), entry)
d = D.diagnostics(co, entry)
json.dumps(d)                                                   # serialisable as it is
assert d["loaded"] and d["mode"] == "shadow" and d["health"]["state"] in ("ok", "degraded", "no plan"), d["health"]
assert d["options"]["heishamon_host"] == "**redacted**" and "192.168.1.50" not in json.dumps(d)
assert d["options"]["settings"]["markup"] == 0.03 and d["settings"]["markup"] == 0.03
assert d["sources"]["room"] == "sensor.living_room_temperature" and "version" in d and "fit" in d and "support" in d
assert d["version"] == d["version_on_disk"] and d["restart_pending"] is False
assert all(k.startswith("p_") for k in d["learned"]) and d["learned"]
assert D.diagnostics(None, entry)["loaded"] is False
print("diagnostics ok")

# the first days' marks and the confirmed untested Models are stored and restored (coordinator._stored / async_load)
import asyncio  # noqa: E402
co.frequency_report.untested_ack, co.first_start = {"WDG07LE5"}, 1_800_000_000.0
st = co._stored()
assert st["untested_ack"] == ["WDG07LE5"] and st["first_start"] == 1_800_000_000.0 and st["fit_applied_at"] is None
for data, start, applied in ((st, 1_800_000_000.0, None), ({"learned": {}}, 0.0, 0.0), (None, "now", None)):
    c2 = CO.WpoCoordinator(T.make_hass(), entry)
    c2._store.data = data
    asyncio.run(c2.async_load())
    assert (c2.first_start > 1e9 if start == "now" else c2.first_start == start), (data, c2.first_start)
    assert c2.local_fit.fit_applied_at == applied, (data, c2.local_fit.fit_applied_at)
    assert c2.frequency_report.untested_ack == ({"WDG07LE5"} if data is st else set())
print("first days store ok")

# the learned ΔT offset is restored, but not one stored before the pump had to be turning (#124)
co.dt_offset.offset, co.dt_offset.hours = 0.29, 4.5
st1 = co._stored()
old = {k: v for k, v in st1.items() if k != "dt_offset_turning"}
for data, want in ((st1, (0.29, 4.5)), (old, (0.0, 0.0))):
    c2 = CO.WpoCoordinator(T.make_hass(), entry)
    c2._store.data = data
    asyncio.run(c2.async_load())
    assert (c2.dt_offset.offset, c2.dt_offset.hours) == want, (want, c2.dt_offset)
print("dT offset store ok")

# the hot-water tank (ADR-0012): inert without its sources (no tank in diagnostics, the panel or the store); with the
# tank temperature and DHW installed on: the model (stored and restored) and the tank now
TMOD = importlib.import_module("wpo.models.tank_model")
assert d["tank"] is None and st["tank"] is None and co.local_fit.tank_info() is None and not co.local_fit.tank_present()
assert co.hot_water.temp is None and co.hot_water.target is None
h3 = T.make_hass()
for eid, v in (("sensor.hp_dhw_temp", 46.0), ("number.hp_dhw_target", 48.0), ("binary_sensor.hp_dhw_installed", "on")):
    h3.states.set(eid, v)
e3 = ConfigEntry({"room": "sensor.living_room_temperature", "tank_temp": "sensor.hp_dhw_temp",
                  "tank_target": "number.hp_dhw_target", "dhw_installed": "binary_sensor.hp_dhw_installed"})
c3 = CO.WpoCoordinator(h3, e3)
c3.hot_water.temp, c3.hot_water.target, c3.hot_water.run_mode = 46.0, 48.0, "Variable"
ti = c3.local_fit.tank_info()
assert ti and ti["ok"] is False and ti["temp"] == 46.0 and ti["target"] == 48.0 and ti["run_mode"] == "variable", ti   # present, no model yet
c3.local_fit.tank = TMOD.TankModel(ok=True, loss_k=0.3, use_h=[0.5] * 24, capacity=0.25, runs=8, days=6, why="ok")
assert c3.local_fit.tank_info()["use_k_day"] == 12.0 and D.diagnostics(c3, e3)["tank"]["capacity"] == 0.25
c4 = CO.WpoCoordinator(h3, e3)
c4._store.data = c3._stored()
asyncio.run(c4.async_load())
assert c4.local_fit.tank.ok and c4.local_fit.tank.capacity == 0.25, c4.local_fit.tank
h3.states.set("binary_sensor.hp_dhw_installed", "off")          # HeishaMon says no tank: nothing about it
assert c4.local_fit.tank_info() is None and not c4.local_fit.tank_present()
print("tank store and inertness ok")

# the fit's usable hours, error and standard errors (#117); nothing a JSON file cannot hold
import math as _m
_DG = importlib.import_module("wpo.diagnostics")
assert _DG._finite(_m.inf) is None and _DG._finite(_m.nan) is None and _DG._finite(None) is None and _DG._finite(0.123456) == 0.1235
print("diagnostics numbers ok")
