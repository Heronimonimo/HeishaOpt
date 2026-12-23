"""The link to the heat pump (heatpump/heishamon_link.py, step 7): the write counter (commands + HeishaMon resends, per item, 24 h, the
repair issue above the limit (tested with 20) an hour that clears after an hour under it, no throttling), the resend watch, the Installer-
settings check, the alternative sensor's offset + slope and state detection (TOP108, reading jumps), and its fail-safe
(off on unload, on Home Assistant's stop and at start-up when HeishaOpt left it on; nothing when the user switched it)."""
import asyncio, importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # noqa: E402  stand-in HA, the package as "wpo"
from parts_stub import flat  # noqa: E402
H = importlib.import_module("wpo.heatpump.heishamon_link")
CAP = importlib.import_module("wpo.models.capacity")
ir = sys.modules["homeassistant.helpers.issue_registry"]

# ---- the write counter
w = H.WriteCounter(limit=20, clear_s=3600)
for i in range(20):
    w.add(i * 60, "target")
assert w.update(1200) is None and not w.over                       # 20: not above
w.add(1210, "pump", "resend", 2)
assert w.update(1220) is True and w.over                          # 22 > 20: the issue
info = w.info(1220)
assert info["per_item"] == {"pump (resend)": 2, "target": 20} and info["commands"] == 20 and info["resends"] == 2
assert w.update(2000) is None and w.over                          # still above / not yet an hour under
assert w.last_hour(4000) < 20 and w.update(4000) is None and w.over       # under since 4000 ...
assert w.update(4000 + 3599) is None and w.update(4000 + 3600) is False and not w.over   # ... an hour: cleared
assert w.info(4000 + 3600)["total_24h"] == 22                     # the day keeps them
saved = w.to_list()
assert w.info(1220 + 86400 + 1)["total_24h"] == 0
w2 = H.WriteCounter()
w2.load(saved, 1300)
assert len(w2.events) == 22
print("write counter ok")

# ---- the HeishaMon integration's resends and failed commands, from its retry attributes
r = H.RetryWatch()
assert r.sample(0, "number.duty", {"retry_total_retries": 260, "retry_failed_commands": 85}) == 0     # first look
assert r.sample(300, "number.duty", {"retry_total_retries": 263, "retry_failed_commands": 86}) == 3
assert r.failed_24h(300, {"number.duty"}) == 1 and r.failed_24h(300, {"number.z1_target"}) == 0    # per entity
assert r.failed_24h(300 + 86401, {"number.duty"}) == 0                                               # kept 24 h
assert r.sample(600, "number.duty", {"retry_total_retries": 1, "retry_failed_commands": 0}) == 0       # restarted
assert r.sample(900, "number.duty", {}) == 0
# the Installer-settings check
assert H.installer_topics_missing(None, True, 0, 100) is None                     # grace after a start
assert "TOP108" in H.installer_topics_missing("unavailable", True, 0, 3600)
assert H.installer_topics_missing("off", True, 2, 3600) is None                    # TOP108 is there: the topics are on
assert H.installer_topics_missing(None, False, 2, 3600) == "2 commands in 24 h were not confirmed by the heat pump"
assert H.installer_topics_missing(None, False, 1, 3600) == "1 command in 24 h was not confirmed by the heat pump"
assert H.installer_topics_missing("off", True, 0, 3600) is None and H.installer_topics_missing(None, False, 0, 3600) is None
print("retry watch and Installer check ok")

# ---- the alternative sensor: reading = T + a + b·T
a, b = -6.0, -0.16
assert CAP.alt_reading(0.0, a, b) == -6.0 and abs(CAP.alt_reading(5.0, a, b) - (5 - 6 - 0.8)) < 1e-9
assert CAP.alt_reading(None, a, b) is None

# state: TOP108 when published; else a jump of the reading; the start from reading − real
offs = {"off": 0.5, "on": -6.0}
s = CAP.AltState()
assert s.update(2.0, 2.0, offs, "on", now=0) == "off" and "start" in s.source       # a stuck 'on' is not believed
assert s.update(2.0, 2.0, offs, "off", now=60) == "off"
assert s.update(-4.0, 2.0, offs, "off", now=120) == "on" and "jump" in s.source     # 6 K down within 15 min
assert s.update(-4.0, 6.0, offs, "off", now=900) == "on"                            # the real temperature moving: kept
assert s.update(3.0, 6.0, offs, "on", now=1500) == "off" and s.last_jump == (1500, "off")
assert s.update(3.0, 6.0, offs, "on", now=1600, trusted=True) == "on" and "TOP108" in s.source   # TOP108 rules
s = CAP.AltState()
assert s.update(None, 3.0, offs, "on", now=0) == "on" and s.source.startswith("reported")
assert s.update(-3.0, 3.0, offs, "off", now=60) == "on"             # reading back: judged at the start, −6 → on
# a slow drift of 4 K over 20 min is not a jump
s = CAP.AltState()
s.update(5.0, 5.0, offs, None, now=0)
for i, v in enumerate((4.0, 3.0, 2.0, 1.0)):
    s.update(v, 5.0 - i, offs, None, now=(i + 1) * 300)
assert s.state == "off" and s.last_jump is None
print("alternative sensor reading and state ok")


# ---- the fail-safe, the write count and the repair issue on the coordinator
async def failsafe():
    hass, c = T.setup(T.fc)
    c._sources = {**c.sources, "alt_sensor": "switch.alt"}
    hass.states.set("switch.alt", "on")
    calls = hass.services.calls
    assert not await c.heishamon.async_alt_failsafe("test") and not calls      # switched on by the user: left alone
    c.heishamon.count_command(0.0, "alt", True)
    assert c.alt_on_by_us and c.heishamon.writes.last_hour(1.0) == 1
    assert await c.heishamon.async_alt_failsafe("HeishaOpt unloads")
    assert calls[-1] == ("switch", "turn_off", {"entity_id": "switch.alt"}) and not c.alt_on_by_us
    assert not await c.heishamon.async_alt_failsafe("again")                    # once
    # stored across a restart; at start-up switched off when still on, and on Home Assistant's stop
    c.heishamon.count_command(10.0, "alt", True)
    stored = c.heishamon.to_dict()
    hass2, c2 = T.setup(T.fc)
    c2._sources = {**c2.sources, "alt_sensor": "switch.alt"}
    hass2.states.set("switch.alt", "on")
    c2.heishamon.load(stored)
    assert c2.alt_on_by_us                                         # (the old test timestamps are past the 24 h)
    c2.start()
    await asyncio.sleep(0)
    assert ("switch", "turn_off", {"entity_id": "switch.alt"}) in hass2.services.calls
    assert any(e == "homeassistant_stop" for e, _ in hass2.bus.once)
    c2.heishamon.count_command(20.0, "alt", True)
    n = len(hass2.services.calls)
    await next(cb for e, cb in hass2.bus.once if e == "homeassistant_stop")(None)
    assert len(hass2.services.calls) == n + 1 and hass2.services.calls[-1][1] == "turn_off"
    c2.stop()
    # the write counter's repair issue through the tick: one command more than the limit in an hour, then an hour under it
    import time as _t
    t0 = _t.time()
    for i in range(H.WRITES_LIMIT + 1):
        c.heishamon.writes.add(t0 - 3000 * i / (H.WRITES_LIMIT + 1), "target")
    ir.ISSUES.clear(); ir.DELETED.clear()
    c.heishamon.tick(t0)
    assert [i[1] for i in ir.ISSUES] == ["too_many_writes"] and "target: " in ir.ISSUES[0][2]["translation_placeholders"]["items"]
    c.heishamon.tick(t0 + 3600 + 60)
    c.heishamon.tick(t0 + 2 * 3600 + 120)
    assert ("wp_optimizer", "too_many_writes") in ir.DELETED
    # the resends of an entity HeishaOpt writes count too
    c._sources = {**c._sources, "water_target_set": "number.z1_target"}
    hass.states.set("number.z1_target", 30, {"retry_total_retries": 5, "retry_failed_commands": 0})
    c.heishamon.tick(t0 + 3 * 3600)
    hass.states.set("number.z1_target", 30, {"retry_total_retries": 8, "retry_failed_commands": 0})
    c.heishamon.tick(t0 + 3 * 3600 + 300)
    assert c.heishamon.writes_info()["per_item"].get("target (resend)") == 3, c.heishamon.writes_info()


asyncio.run(failsafe())


print("fail-safe, write count and repair issue ok")
print("hplink tests ok")


# ---- the heating curve after a fit: computed always, written in mode on only, only points that moved ≥ 0.5 K
async def curve():
    import time as _t
    hass, c = T.setup(T.fc)
    pre = "panasonic_heat_pump_main_"
    c._sources = {**c.sources, "water_target_set": f"number.{pre}z1_heat_request_temp"}
    hass.states.set(f"number.{pre}z1_heat_request_temp", 30)
    hass.states.set(f"number.{pre}heat_delta", 5)
    # a unit's four values before HeishaOpt writes (any): HeishaMon's Target_High is the water at Outside_Low (#52)
    for k, v in (("target_high", 20.0), ("target_low", 35.0), ("outside_high", 15.0), ("outside_low", -5.0)):
        hass.states.set(f"number.{pre}z1_heat_curve_{k}_temp", v)
    now = _t.time()
    c.wx_hist.add([(now - 3600 * k, -12.0 if k == 50 else 3.0, 10.0, 0.0, 90.0) for k in range(1, 200)], now)
    p = c.local_fit.params()
    p.heat_loss, p.internal_heat_gain, p.emitter_u, p.emitter_n = 0.233, 1.1, 0.267, 1.2
    c.local_fit.params = lambda: p
    c.settings["target_temp"] = 21.25
    hass.states.set("sensor.flow", 10.5)
    c.settings["mode"] = "shadow"
    hass.states.set("sensor.flow", 0.0)                 # stopped before any running sample: the default flow rate
    assert c.heat_curve.compute() is not None and c.heat_curve._curve_lpm is None
    hass.states.set("sensor.flow", 10.5)
    c.heat_curve.compute()
    hass.states.set("sensor.flow", 0.0)                 # stopped after a running sample: the last flow rate kept
    assert c.heat_curve.compute() is not None and c.heat_curve._curve_lpm == 10.5
    c.heat_curve._curve_lpm = None                      # the rest as before (the first running sample)
    hass.states.set("sensor.flow", 10.5)
    assert await c.heat_curve.async_update() == {} and "not written" in c.heat_curve.info["written"], c.heat_curve.info
    assert c.heat_curve.curve.t_cold == -12 and c.heat_curve.curve.w_warm == 27 and c.heat_curve.info["heat_delta"] == 5.0, c.heat_curve.info
    c.settings["mode"], c.settings["control_curve"] = "on", True
    n = len(hass.services.calls)
    todo = await c.heat_curve.async_update()
    assert set(todo) == {"target_high", "target_low", "outside_high", "outside_low"}, todo
    assert hass.services.calls[n][:2] == ("number", "set_value") and c.heishamon.writes_info()["per_item"]["curve"] == 4
    # the pairing (#52): the cold point is Target_High with Outside_Low, the warm point Target_Low with Outside_High
    # (a compensation curve reads 48 °C at −11 °C as Target_High 48, Outside_Low −11)
    sent = {call[2]["entity_id"]: call[2]["value"] for call in hass.services.calls[n:]}
    assert sent == {f"number.{pre}z1_heat_curve_target_high_temp": 41.0, f"number.{pre}z1_heat_curve_outside_low_temp": -12.0,
                    f"number.{pre}z1_heat_curve_target_low_temp": 27.0,
                    f"number.{pre}z1_heat_curve_outside_high_temp": 10.0}, sent
    for k in ("target_high", "target_low", "outside_high", "outside_low"):
        assert c.heishamon.entity(f"z1_heat_curve_{k}_temp") == f"number.{pre}z1_heat_curve_{k}_temp"
    for k, v in todo.items():
        hass.states.set(f"number.{pre}z1_heat_curve_{k}_temp", v)
    assert await c.heat_curve.async_update() == {} and c.heat_curve.info["written"] == "nothing moved"
    print("heating curve:", c.heat_curve.info["curve"])
    # the water sensors' offset (2.29 K: the raw outlet reads above the true water): the water points are written on
    # the heat pump's raw scale (+ the offset), only with *Correct the water temperatures* on (as the direct target)
    assert c.heat_curve.info["water_offset_k"] == 0.0
    c.watercal.days = [(_t.time() - 86400, 2.29, 12)]
    c.settings["correct_water_temps"] = True
    n = len(hass.services.calls)
    todo = await c.heat_curve.async_update()
    assert todo == {"target_high": 43.0, "target_low": 29.0} and c.heat_curve.info["water_offset_k"] == 2.29, (todo, c.heat_curve.info)
    for k, v in todo.items():
        hass.states.set(f"number.{pre}z1_heat_curve_{k}_temp", v)
    c.settings["correct_water_temps"] = False
    assert await c.heat_curve.async_update() == {"target_high": 41.0, "target_low": 27.0}
    # direct mode (13 Dec 2026): Target_High is the direct water target the steering owns: never written; the cold
    # point's water goes to Target_Low (the fallback rules take the higher target as the cold point's), the floor not
    hass.states.set(f"sensor.{pre}heating_mode", "direct")
    hass.states.set(f"number.{pre}z1_heat_curve_target_low_temp", 35.0)
    hass.states.set(f"number.{pre}z1_heat_curve_target_high_temp", 32.0)
    n = len(hass.services.calls)
    assert await c.heat_curve.async_update() == {"target_low": 41.0}
    assert all(call[2]["entity_id"] != f"number.{pre}z1_heat_curve_target_high_temp" for call in hass.services.calls[n:])
    assert "target_high_skipped" in c.heat_curve.info
    # the fallback rules hold HeishaOpt's curve (#52), at the flow of the user's own pump duty: the last water target
    # (Target_High in direct mode) does not change them
    c.settings["hp_model"] = "MDC05J3E5"
    want, why = c.defrost_guard.guard_rules()
    assert want is not None and want.values["curve"][0][0] == -20 and want.values["w_max"] == c.settings["flow_max"], why
    hass.states.set(f"number.{pre}z1_heat_curve_target_high_temp", 45.0)
    assert c.defrost_guard.guard_rules()[0].text == want.text and "Heat_Curve" not in want.text
    pts, known = c.heat_curve.rules_curve()
    assert known and pts == want.values["curve"]
    keep, c.heat_curve._curve_lpm = c.heat_curve._curve_lpm, None
    assert c.heat_curve.rules_curve()[1] is False                      # no flow rate known yet: a guess
    c.heat_curve._curve_lpm = keep


asyncio.run(curve())
print("heating curve writer ok")

# ---- one weather source: the fit takes the local weather history (Open-Meteo) when it holds any hours
FM = importlib.import_module("wpo.history.fit_run")
WH = importlib.import_module("wpo.history.weather_history")
class _F:
    settings = {}
    wx_hist = WH.WeatherHistory()
f = flat(_F())
assert FM.LocalFit._fit_weather(f) is None                     # empty history: the measured weather
f.wx_hist.rows[3600] = [1.0, 2.0, 0.0, 80.0]
assert FM.LocalFit._fit_weather(f) is f.wx_hist                 # Open-Meteo, the one weather source (step 7)
print("fit weather source ok")
