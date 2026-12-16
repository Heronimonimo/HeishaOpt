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
