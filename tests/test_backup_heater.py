"""0.28: Steer the backup heater (HeishaMon SET45 blocked / free): free only when the heat pump cannot keep up, within
the power limit; the heater's power from the Model (manifest); the controller's command; the coordinator's wiring."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
HC = importlib.import_module("wpo.heatpump.heater_control")
C = importlib.import_module("wpo.heatpump.controller")

# the heater's power: the setting, the installer menu (TOP147), the Model's (manifest backup_heater_kw, Model file)
MF = importlib.import_module("wpo.models.unit_map")
assert all(e.get("backup_heater_kw") == 3.0 for e in MF.models() if e["series"] == "J")   # the J monoblocs: 3 kW
assert all(e.get("backup_heater_kw") is None for e in MF.models() if e["series"] == "L")  # L: 3 or 6 kW by indoor unit (TOP147, else the default)

step = {"q_set": 6.1, "q_max": 6.2, "tmin": 21.0}
D = HC.HeaterDecider()
up = lambda now, st=step, room=20.8, lim=0.0, elec=1.4, on=False, run=True, dhw=False, dfr=False: \
    D.update(now, st, room, 3.0, lim, elec, on, run, dhw, dfr)
assert up(0, room=20.95) is False                                # at its maximum, but only 0.05 below: blocked
assert up(1) is True and "free" in D.reason                      # 0.2 below with the heat pump at its maximum: free
assert up(2, room=20.95) is True                                 # still below the edge: stays free
assert up(3, room=21.0) is True and "after" in D.reason          # back at the edge: blocked, but not within 10 min
assert up(3 + HC.DWELL_S, room=21.0) is False                    # ... after it
assert up(4 + HC.DWELL_S, st={**step, "q_set": 4.0}) is False    # not at its maximum: blocked (and dwell)
assert up(5 + 2 * HC.DWELL_S, st={**step, "q_set": 4.0}) is False and "keeps up" in D.reason
# the power limit: heat pump 1.4 kW + heater 3 kW = 4.4 kW must fit
D = HC.HeaterDecider()
assert up(0, lim=4000) is False and "power limit" in D.reason
assert up(1, lim=5000) is True
assert up(2, lim=4000, elec=4.4, on=True) is False               # the limit drops while it heats: blocked at once
assert up(3, lim=5000, elec=1.4) is False                        # free again only after the dwell
assert up(3 + HC.DWELL_S, lim=5000, elec=1.4) is True
# hot water, no plan: blocked; defrost: left as it is
assert up(10_000, dhw=True) is False
D2 = HC.HeaterDecider(); D2.want = True
assert D2.update(0, step, 20.5, 3.0, 0, 1.0, False, True, False, True) is True and "defrost" in D2.reason
assert HC.HeaterDecider().update(0, None, 20.5, 3.0, 0, 1.0, False, True, False, False) is False

# the controller: a command when the wish differs from the select
ctl = C.Controller()
cs = C.ControlSettings(t_low=20, flow_max=40, fallback_target=35, items=("heater",))
out = ctl.decide(0.0, C.Want(heater_free=True), C.Now(heater_free=False), cs, dry=False)
assert out == [("heater", True)], out
assert ctl.decide(1.0, C.Want(heater_free=True), C.Now(heater_free=False), cs, dry=False) == []   # echo pending
assert ctl.decide(2.0, C.Want(heater_free=True), C.Now(heater_free=True), cs, dry=False) == []
assert ctl.decide(3.0, C.Want(heater_free=False), C.Now(heater_free=True), cs, dry=False) == [("heater", False)]
print("backup heater logic ok")


async def _coord():
    saved = dict(T.src)
    T.src.update(room_heater_set="select.heater", heater_on="binary_sensor.heater", model="sensor.model")
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    hass.states.set("select.heater", "blocked"); hass.states.set("binary_sensor.heater", "off")
    hass.states.set("sensor.model", "WH-MDC05J3E5 5 1ph HP")
    await c.planner.async_replan()
    assert c.live.heater_kw() == 3.0
    c.set_setting("heater_kw", 6.0); assert c.live.heater_kw() == 6.0; c.set_setting("heater_kw", 0)
    now = _t.time()
    st = c.planner.step_at(now)
    st.update(q_set=6.0, q_max=6.0, tmin=21.0, mode="normal")
    c.live._was_running, c.live._start_ts, c.live.dhw_now = True, now - 3600, False
    c.room_filter.value = 20.7
    c.live._heater_update(now, True, False, c.planner.current_step(), False)
    assert c.heater.want is None                                 # not switched on: not steered
    c.set_setting("control_heater", True)
    c.live._heater_update(now, True, False, c.planner.current_step(), False)
    assert c.heater.want is True, (c.heater.reason, c.settings.get("control_heater"), c.sources.get("room_heater_set"))
    assert c.live._heater_free_now() is False and c.live._heater_info()["want"] == "free" and c.live._heater_info()["kw"] == 3.0
    T.src.clear(); T.src.update(saved)                         # the config entry holds this dict: restore at the end
    print("backup heater in the coordinator ok")

asyncio.run(_coord())


# making the heat pump really start it: Heater on outdoor temp to 20 °C while steered (yours back after), the water
# target outlet + 6 K while it is wanted but off, and a report when it still has not started after 45 minutes
D = HC.HeaterDecider(); D.want = True
D.check(0, False); assert not D.not_started
D.check(HC.VERIFY_S - 1, False); assert not D.not_started
D.check(HC.VERIFY_S, False); assert D.not_started
D.check(HC.VERIFY_S + 1, True); assert not D.not_started        # running: fine


async def _coord2():
    saved = dict(T.src)
    T.src.update(room_heater_set="select.heater", heater_on="binary_sensor.heater", model="sensor.model",
                 heater_outdoor_set="number.heater_out", heater_capacity="sensor.heater_cap")
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    hass.states.set("select.heater", "blocked"); hass.states.set("binary_sensor.heater", "off")
    hass.states.set("sensor.model", "WH-MDC09H3E8"); hass.states.set("number.heater_out", 0.0)
    hass.states.set("sensor.heater_cap", -1)
    assert c.live.heater_kw() == 3.0                                    # TOP147 unknown (-1): the Model's (or the default)
    hass.states.set("sensor.heater_cap", 6); assert c.live.heater_kw() == 6.0   # the installer menu's setting wins
    await c.planner.async_replan()
    c.set_setting("control_heater", True)
    c.live._heater_outdoor_update()
    assert c.live.heater_outdoor_want == 20.0 and c.live.heater_outdoor_user == 0.0
    hass.states.set("number.heater_out", 20.0)
    c.set_setting("control_heater", False)
    c.live._heater_outdoor_update()
    assert c.live.heater_outdoor_want == 0.0                            # steering off: yours back
    hass.states.set("number.heater_out", 0.0); c.live._heater_outdoor_update()
    assert c.live.heater_outdoor_want is None and c.live.heater_outdoor_user is None
    # #48: a setting within 1 K of the highest already never blocks: no write; the entity's own maximum caps it
    c.set_setting("control_heater", True)
    hass.states.set("number.heater_out", 19.0); c.live._heater_outdoor_update()
    assert c.live.heater_outdoor_want is None and c.live.heater_outdoor_user is None
    hass.states.set("number.heater_out", 5.0, {"max": 15, "min": -15}); c.live._heater_outdoor_update()
    assert c.live.heater_outdoor_want == 15.0 and c.live.heater_outdoor_user == 5.0
    hass.states.set("number.heater_out", 15.0, {"max": 15}); c.live._heater_outdoor_update()
    assert c.live.heater_outdoor_want is None
    c.set_setting("control_heater", False)
    T.src.clear(); T.src.update(saved)
    print("backup heater start helpers ok")

asyncio.run(_coord2())


# an unavailable heater capacity (HeishaMon's installer group off) does not degrade health
async def _health():
    saved = dict(T.src)
    T.src.update(heater_capacity="sensor.heater_cap")
    hass, c = T.setup(T.fc)
    hass.states.set("sensor.heater_cap", "unavailable")
    c.check_availability()
    assert "heater_capacity" not in c._unavailable, c._unavailable
    T.src.clear(); T.src.update(saved)
    print("heater capacity health ok")

asyncio.run(_health())


# after our on/off command, values the heat pump changes itself are not "changed by someone else" (5 Dec 00:20)
ctl = C.Controller()
cs = C.ControlSettings(t_low=20, flow_max=40, fallback_target=35, items=("target", "pump", "hp"))
ctl.sent["target"] = (0.0, 20.0); ctl.sent["hp"] = (100.0, False); ctl._first_check = -1e6
assert ctl._override(200.0, "target", 28.0, cs, False) is False and "target" not in ctl.paused      # within 5 min of the switch
assert ctl._override(100.0 + C.HP_SWITCH_SETTLE_S + 1, "target", 28.0, cs, False) is True          # later: a real override
print("no false override after an on/off switch ok")

# just after a (re)start a differing value may be stale (an MQTT retained state): not someone else (6 Dec 02:30)
ctl = C.Controller()
ctl.sent["pump"] = (0.0, 84)
assert ctl._override(1000.0, "pump", 96.0, cs, False) is False and "pump" not in ctl.paused
assert ctl._override(1000.0 + C.STARTUP_SETTLE_S - 1, "pump", 96.0, cs, False) is False
assert ctl._override(1000.0 + C.STARTUP_SETTLE_S + 1, "pump", 96.0, cs, False) is True
print("no false override just after a restart ok")


# #48: a Heater on outdoor temp the heat pump does not take is sent give_up_n times, then once a day
ctl = C.Controller()
cs = C.ControlSettings(t_low=20, flow_max=40, fallback_target=35, items=("heater_outdoor",))
sends = []
for t in range(0, 3 * 3600, 60):
    if ctl.decide(t, C.Want(heater_outdoor=20.0), C.Now(heater_outdoor=19.0), cs, False):
        sends.append(t)
assert len(sends) == cs.give_up_n and sends[1] - sends[0] >= cs.echo_s, sends
assert "next try" in ctl.log[0]["action"]
assert ctl.decide(sends[-1] + cs.give_up_s + 60, C.Want(heater_outdoor=20.0), C.Now(heater_outdoor=19.0), cs, False)
assert not ctl.decide(sends[-1] + cs.give_up_s + 120, C.Want(heater_outdoor=20.0), C.Now(heater_outdoor=20.0), cs, False)
assert "heater_outdoor" not in ctl.tries                                   # taken: the count starts over
print("heater outdoor give-up ok")
