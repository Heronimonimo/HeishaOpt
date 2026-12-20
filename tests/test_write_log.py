"""The write log (history/write_log.py) and Diagnostics for an issue (ha/diagnostics_export.py): every value sent kept for
7 days with its second and reason, through a restart; the controller's notes reach it; the 5-minute columns carry roles,
not entity ids, a meter as its change and the rest as the mean."""
import importlib, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_config_flow as T  # noqa: E402  stand-in HA, the package as "wpo", make_hass

W = importlib.import_module("wpo.history.write_log")
X = importlib.import_module("wpo.ha.diagnostics_export")
C = importlib.import_module("wpo.heatpump.controller")
CO = importlib.import_module("wpo.coordinator")

# ---- kept 7 days, trimmed, restored
now = 1_800_000_000.0
w = W.WriteLog()
w.add(now - 8 * 86400, "target", "set", 30.0)
w.add(now - 3600, "target", "set", 32.0, False, "rising to 38 Hz " + "x" * 400)
w.add(now - 60, "target", "changed by someone else to 30.0: paused for 2 h", 30.0)
w.prune(now)
assert [e[3] for e in w.entries] == [32.0, 30.0] and len(w.entries[0][5]) == W.REASON_MAX
w2 = W.WriteLog()
w2.load(w.to_list() + [["bad"], [now, "x"]], now)
assert w2.to_list() == w.to_list()
rows = w2.since(now - 7200)
assert rows[0]["item"] == "target" and rows[0]["value"] == 32.0 and rows[1]["reason"] is None
big = W.WriteLog()
for i in range(W.MAX_ENTRIES + 600):
    big.add(now + i, "target", "set", 30.0)
assert len(big.entries) <= W.MAX_ENTRIES + 500
big.prune(now + W.MAX_ENTRIES + 600)
assert len(big.entries) == W.MAX_ENTRIES and big.entries[-1][0] == now + W.MAX_ENTRIES + 599
print("write log ok")

# ---- the controller's notes are journalled (drained by the live control into the write log)
ctl = C.Controller()
cs = C.ControlSettings(t_low=20.0, flow_max=45.0, fallback_target=None, items=("target",))
out = ctl.decide(now, C.Want(target=32.0), C.Now(target=30.0, outlet=30.0, running=True), cs, dry=False)
assert out == [("target", 32.0)] and len(ctl.journal) == 1 and ctl.journal[0]["value"] == 32.0
assert ctl.log[0] is ctl.journal[0]
print("controller journal ok")

# ---- the coordinator keeps one, a start is an entry
co = CO.WpoCoordinator(T.make_hass(), sys.modules["homeassistant.config_entries"].ConfigEntry({}))
assert isinstance(co.write_log, W.WriteLog)
print("coordinator write log ok")

# ---- 5-minute columns by role
t0 = 1_800_000_000 // 300 * 300
src = {"outlet": "sensor.my_living_room_outlet", "elec_energy": "sensor.meter_kwh", "empty": "sensor.nothing"}
stats = {"sensor.my_living_room_outlet": [{"start": t0 + 300, "mean": 30.123456}, {"start": t0 + 900, "mean": 31.0},
                                          {"start": t0 - 300, "mean": 1.0}],
         "sensor.meter_kwh": [{"start": t0 + 300, "mean": None, "change": 0.05}]}
c = X.columns(src, stats, t0, t0 + 1200, {"sensor.meter_kwh": "kWh", "sensor.my_living_room_outlet": "°C"})
assert c["ts"] == [t0, t0 + 300, t0 + 600, t0 + 900]
assert c["outlet"] == [None, 30.12346, None, 31.0] and c["elec_energy"] == [None, 0.05, None, None]
assert c["kind"] == {"outlet": "mean", "elec_energy": "change"} and "empty" not in c
assert "sensor." not in repr(c)
print("diagnostics columns ok")
