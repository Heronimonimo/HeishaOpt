"""0.28: Steer the backup heater (HeishaMon SET45 blocked / free): free in the steps the plan uses it, within the
power limit; the heater's power from the Model (catalogue); the controller's command; the coordinator's wiring."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
HC = importlib.import_module("wpo.heatpump.heater_control")
C = importlib.import_module("wpo.heatpump.controller")

# the heater's power: the installer menu (TOP147), the Model's (catalogue backup_heater_kw, Model file)
CAT = importlib.import_module("wpo.models.catalogue")
assert all(e.get("backup_heater_kw") == 3.0 for e in CAT.models() if e["series"] == "J")   # the J monoblocs: 3 kW
assert all(e.get("backup_heater_kw") is None for e in CAT.models() if e["series"] == "L")  # L: 3 or 6 kW by indoor unit (TOP147, else the default)

step = {"q_set": 6.1, "q_max": 6.2, "target": 21.0, "tmin": 20.0}
D = HC.HeaterDecider()
up = lambda now, st=step, plan=3.0, room=20.5, lim=0.0, elec=1.4, on=False, run=True, dhw=False, dfr=False: \
    D.update(now, st, plan, room, 3.0, lim, elec, on, run, dhw, dfr)
assert up(0, plan=0.0) is False and "not in the plan" in D.reason    # the plan does not use it, however cold the room
assert D.free_for(0) == 0
assert up(1) is True and "in the plan" in D.reason                # it does: free, also with the room near its target
assert up(601, room=20.95) is True and D.free_for(601) == 600
assert up(3, plan=0.0) is True and "after" in D.reason            # its hour is over: blocked, but not within 10 min
assert up(3 + HC.DWELL_S, plan=0.0) is False
assert up(4 + 2 * HC.DWELL_S, run=False) is False and "heat pump off" in D.reason
# without it in the plan (a hybrid's second heat source has its place): the heat pump at its maximum and the room
# below its lowest temperature
D = HC.HeaterDecider()
assert up(0, plan=None) is False                                 # colder than the target only: blocked
assert up(1, plan=None, room=19.9) is True and "below 20.00" in D.reason
assert up(2 + HC.DWELL_S, plan=None, room=19.9, st={**step, "q_set": 4.0}) is False and "keeps up" in D.reason
D = HC.HeaterDecider()
assert up(0, lim=4000) is False and "power limit" in D.reason
assert up(1, lim=5000) is True
assert up(2, lim=4000, elec=4.4, on=True) is False               # the limit drops while it heats: blocked at once
assert up(3, lim=5000, elec=1.4) is False                        # free again only after the dwell
assert up(3 + HC.DWELL_S, lim=5000, elec=1.4) is True
# hot water, no plan: blocked; defrost: left as it is
assert up(10_000, dhw=True) is False
D2 = HC.HeaterDecider(); D2.want = True
assert D2.update(0, step, 3.0, 20.5, 3.0, 0, 1.0, False, True, False, True) is True and "defrost" in D2.reason
assert HC.HeaterDecider().update(0, None, None, 20.5, 3.0, 0, 1.0, False, True, False, False) is False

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
    assert c.heater.kw() == 3.0
    now = _t.time()
    st = c.planner.step_at(now)
    st.update(q_set=6.0, q_max=6.0, target=21.3, mode="normal", q_heater=3.0)
    c.live._was_running, c.live._start_ts, c.live.dhw_now = True, now - 3600, False
    c.room_filter.value = 20.7
    c.heater.update(now, True, False, c.planner.current_step(), False)
    assert c.heater.want is None                                 # not switched on: not steered
    assert c.heater.plan_kw() == 0 and not c.planner.opt_settings().hybrid
    c.set_setting("control_heater", True)
    s = c.planner.opt_settings()                                 # ... and then the plan has it as a second heat source
    assert s.source_heater and s.boiler_max_kw == 3.0 and s.src_min_on_steps == 4
    c.set_setting("hybrid", True)
    assert c.heater.plan_kw() == 0 and not c.planner.opt_settings().source_heater      # a hybrid keeps its own
    c.set_setting("hybrid", False)
    c.heater.update(now, True, False, c.planner.current_step(), False)
    assert c.heater.want is True, (c.heater.decider.reason, c.settings.get("control_heater"), c.sources.get("room_heater_set"))
    assert c.heater.free_now() is False and c.heater.info()["want"] == "free" and c.heater.info()["kw"] == 3.0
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
    assert c.heater.kw() == 3.0                                    # TOP147 unknown (-1): the Model's (or the default)
    hass.states.set("sensor.heater_cap", 6); assert c.heater.kw() == 6.0   # the installer menu's setting wins
    await c.planner.async_replan()
    c.set_setting("control_heater", True)
    c.heater._outdoor_update()
    assert c.heater.outdoor_want == 20.0 and c.heater.outdoor_user == 0.0
    hass.states.set("number.heater_out", 20.0)
    c.set_setting("control_heater", False)
    c.heater._outdoor_update()
    assert c.heater.outdoor_want == 0.0                            # steering off: yours back
    hass.states.set("number.heater_out", 0.0); c.heater._outdoor_update()
    assert c.heater.outdoor_want is None and c.heater.outdoor_user is None
    # #48: a setting within 1 K of the highest already never blocks: no write; the entity's own maximum caps it
    c.set_setting("control_heater", True)
    hass.states.set("number.heater_out", 19.0); c.heater._outdoor_update()
    assert c.heater.outdoor_want is None and c.heater.outdoor_user is None
    hass.states.set("number.heater_out", 5.0, {"max": 15, "min": -15}); c.heater._outdoor_update()
    assert c.heater.outdoor_want == 15.0 and c.heater.outdoor_user == 5.0
    hass.states.set("number.heater_out", 15.0, {"max": 15}); c.heater._outdoor_update()
    assert c.heater.outdoor_want is None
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
