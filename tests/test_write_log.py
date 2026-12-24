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

# ---- counters as their change, HeishaMon's -128 (not installed) left out
src2 = {"heater_hours": "sensor.hours", "tank_temp": "sensor.tank"}
stats2 = {"sensor.hours": [{"start": t0 + 300, "mean": 16.0, "change": 0.08}],
          "sensor.tank": [{"start": t0 + 300, "mean": -128.0}, {"start": t0 + 600, "mean": -128.0}]}
c2 = X.columns(src2, stats2, t0, t0 + 1200, {"sensor.hours": "h"}, {"sensor.hours"})
assert c2["heater_hours"] == [None, 0.08, None, None] and c2["kind"]["heater_hours"] == "change" and "tank_temp" not in c2
assert X.is_counter("h", None) and X.is_counter("W", "total_increasing") and not X.is_counter("W", "measurement")
print("counters and not installed ok")

# ---- no entity id survives: known ones become their role, others <entity>; the HeishaMon address and device out
r = X.redact({"options": {"room": "sensor.average_indoor_temperature", "heishamon_host": "192.168.1.50",
                          "heishamon_device": "abc123"},
              "model_reason": "auto: sensor.panasonic_model reports WH-MDC05J3E5",
              "log": [{"reason": "set by you: number.z1_target and switch.other_thing"}],
              "sensor.average_indoor_temperature": 1},
             {"sensor.average_indoor_temperature": "room", "sensor.panasonic_model": "model", "number.z1_target": "water_target_set"})
assert r["options"]["room"] == "<room>" and r["options"]["heishamon_host"] == "**redacted**" and r["options"]["heishamon_device"] == "**redacted**"
assert r["model_reason"] == "auto: <model> reports WH-MDC05J3E5"
assert r["log"][0]["reason"] == "set by you: <water_target_set> and <entity>" and "<room>" in r
import json as _json, re as _re
assert not _re.search(r"\b(sensor|number|switch)\.[a-z0-9_]+", _json.dumps(r))
print("redaction ok")

# ---- state changes and the plan as columns
sc = X.states_compact([(t0 + 10, "on"), (t0 + 70, "31"), (t0 + 100, "off")], t0)
assert sc == [[10.0, "on"], [70.0, 31.0], [100.0, "off"]]
pc = X.plan_columns([{"ts": 1.0, "price": 0.21234567, "mode": "normal", "x": [1]}, {"ts": 2.0, "price": 0.3, "mode": "off"}])
assert pc == {"mode": ["normal", "off"], "price": [0.21235, 0.3], "ts": [1.0, 2.0]} and X.plan_columns([]) is None
print("states and plan columns ok")

# ---- the hourly history (#117): what the House model learns from, the sun and wind rounded so they show no place
hr = [{"ts": t0 + 3600 * i, "room": 20.123 + i, "hp_out": 5.04, "out_weather": 3.6 - i, "q": 2.34567, "irr": 47.0 + i, "wind": 13.4, "pel": None} for i in range(3)]
hc = X.hourly_columns(hr, {t0: 2.5, t0 + 7200: 2.6})
assert hc["ts"] == [t0, t0 + 3600, t0 + 7200] and hc["room"] == [20.12, 21.12, 22.12] and hc["heat_kw"][0] == 2.346, hc
assert hc["house_heat_kw"] == [2.5, None, 2.6] and hc["sun_wm2"] == [40, 40, 40] and hc["wind_kmh"] == [15, 15, 15], hc
assert hc["outdoor_weather"] == [4, 3, 2] and hc["outdoor_hp"] == [5.0, 5.0, 5.0], hc
assert "elec_kw" not in hc and "outlet" not in hc and X.hourly_columns([]) is None
assert not any(k.startswith("meter_") for k in hc), hc                      # no heat meter: no columns for one
hm = X.hourly_columns([{**hr[0], "m_q": 4.12345, "m_flow": 35.123, "m_inlet": 30.456, "m_lpm": 14.0}, hr[1]])
assert hm["meter_heat_kw"] == [4.123, None] and hm["heat_kw"][0] == 2.346, hm    # beside HeishaMon's, not instead of it
assert (hm["meter_outlet"][0], hm["meter_inlet"][0], hm["meter_lpm"][0]) == (35.12, 30.46, 14.0), hm
import asyncio as _aio, types as _types, importlib as _imp
MH = _imp.import_module("wpo.history.measured_history")
asked = []


async def _rows(hass, src, days, report=None):
    asked.append((sorted(src), days))
    return ([{"ts": t0, "q": 2.5}] if len(src) == 1 else
            [{**{k: v for k, v in r.items() if k != "out_weather"}, "out": -4.9} for r in hr[:2]]), []


class _Wx:
    def apply(self, rows, step):
        for r in rows:
            r["irr"], r["wind"] = 100.0, 21.0
        rows[0].update(out_sensor=rows[0]["out"], out=1.4)          # the history covers the first hour only


class _Hass:
    async def async_add_executor_job(self, f, *a):
        return f(*a)
_was, MH.fetch_rows = MH.fetch_rows, _rows
try:
    got = _aio.run(X._hourly(_Hass(), _types.SimpleNamespace(sources={"room": "sensor.r", "outlet": "sensor.o"}, wx_hist=_Wx())))
finally:
    MH.fetch_rows = _was
assert got["sun_wm2"] == [100, 100] and got["wind_kmh"] == [20, 20] and got["house_heat_kw"] == [2.5, None], got
assert got["outdoor_weather"] == [1, None] and got["outdoor_hp"] == [5.0, 5.0], got   # never the heat pump's reading
assert [d for _, d in asked] == [X.HOURLY_DAYS] * 2 and X.HOURLY_DAYS >= 60, asked
print("hourly history ok")
