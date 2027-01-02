"""Plan hot water (ADR-0012 stage 4; heatpump/tank_control.py, live.py, the Controller): what is written to the heat pump.

* TankSteer alone: a planned run sets the Normal tank target, then Force DHW once (when the heat pump shows the target,
  at most force_after_s later); never again while it runs; reset once when the unit keeps it set; the run ends with the
  Tank floor when the plan pauses it or the room is below its lowest temperature (after the Minimum run time, not before), at once
  when the power limit falls below the run's electricity, and when the heat pump ended it; no restart inside one
  planned block; a run whose valve never goes to the tank counts, and fail_limit of them block the day (the Normal tank
  target handed back); no plan with the tank: the Normal tank target; switched off after steering: handed back once.
* On a stand-in Home Assistant (tests/test_coordinator_smoke): the service calls of a planned run, a cold room, the
  power-limit stop, a mode without hot water (unavailable, nothing written, the switch refuses), the switch off
  (nothing written), no tank at all (inert: nothing written, no tank in the panel data), the hand-back when switched
  off or out of mode on; the fallback rules' tank step and the conflict check."""
import asyncio, importlib, os, sys, time, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as S  # noqa: E402  (stand-in HA, the package as "wpo")
TC = importlib.import_module("wpo.heatpump.tank_control")
TM = importlib.import_module("wpo.models.tank_model")
HR = importlib.import_module("wpo.heatpump.heishamon_rules")
RD = importlib.import_module("wpo.heatpump.rules_delivery")


def _mod(name, **kw):                    # the switch's Home Assistant modules (as tests/test_defrost_guard.py)
    m = sys.modules.get(name) or types.ModuleType(name)
    m.__dict__.update(kw)
    sys.modules[name] = m
    return m


HomeAssistantError = getattr(sys.modules.get("homeassistant.exceptions"), "HomeAssistantError", None) or type(
    "HomeAssistantError", (Exception,), {})
_mod("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
_mod("homeassistant.helpers.device_registry", DeviceInfo=dict)
if not hasattr(sys.modules.get("homeassistant.helpers.entity"), "Entity"):
    _mod("homeassistant.helpers.entity", Entity=type("Entity", (), {}))
async def _added(self): return None


_mod("homeassistant.helpers.restore_state", RestoreEntity=type("RestoreEntity", (), {"async_added_to_hass": _added}))
_mod("homeassistant.components.switch", SwitchEntity=type("SwitchEntity", (), {}))
if not hasattr(sys.modules.get("homeassistant.const"), "EntityCategory"):
    _mod("homeassistant.const", EntityCategory=types.SimpleNamespace(CONFIG="config", DIAGNOSTIC="diagnostic"))

FLOOR, NORMAL, MIN_RUN = 40.0, 48.0, 30 * 60.0


def d(ts, now, planned, enabled=True, **kw):
    n = TC.TankNow(now=now, planned=planned, **{"valve_tank": False, "day": "2026-12-18", "hour": 14, **kw})
    w = ts.decide(n, enabled=enabled, floor=FLOOR, normal=NORMAL, min_run_s=MIN_RUN)
    return (w.target, w.force)


# ---------------------------------------------------------------- 1. TankSteer alone
t0 = 1_000_000.0
ts = TC.TankSteer()
assert d(ts, t0, False, target=48.0) == (FLOOR, None)                       # outside a planned run: the floor
assert d(ts, t0 + 60, True, target=40.0) == (NORMAL, None)                  # a run: the Normal tank target first ...
assert d(ts, t0 + 90, True, target=48.0) == (NORMAL, True)                  # ... Force DHW once the unit shows it
assert d(ts, t0 + 120, True, target=48.0, force_on=True) == (NORMAL, None)   # never again (the valve not there yet)
assert d(ts, t0 + 200, True, target=48.0, force_on=True, valve_tank=True) == (NORMAL, False)   # kept set: reset once
assert d(ts, t0 + 260, True, target=48.0, force_on=True, valve_tank=True) == (NORMAL, None)    # ... only once
assert d(ts, t0 + 300, True, target=48.0, force_on=False, valve_tank=True) == (NORMAL, None)
assert d(ts, t0 + 900, False, target=48.0, valve_tank=True) == (NORMAL, None)   # paused within the Minimum run time: held
assert ts.last.state == "run" and "held" in ts.last.reason
assert d(ts, t0 + 199 + MIN_RUN, False, target=48.0, valve_tank=True) == (NORMAL, None)   # it counts from the valve on the tank
assert d(ts, t0 + 200 + MIN_RUN, False, target=48.0, valve_tank=True) == (FLOOR, None)   # after it: the floor ends it
assert ts.fails_today == 0
# a Tank floor below 40 °C (#146): the heat pump takes no lower Tank target, so 40 °C is written
ts = TC.TankSteer()
low = lambda n: ts.decide(n, enabled=True, floor=32.0, normal=NORMAL, min_run_s=MIN_RUN)  # noqa: E731
assert low(TC.TankNow(now=t0, planned=False, valve_tank=False, tank=34.0)).target == 40.0
w = low(TC.TankNow(now=t0 + 60, planned=True, valve_tank=False, tank=33.0, target=40.0, delta=-8.0))
assert w.target == NORMAL and w.force is None and w.state == "starting"     # a cold tank: a calm start at the run's own target
# the Force DHW timeout: the target not shown after force_after_s, Force DHW anyway
ts = TC.TankSteer()
d(ts, t0, False)
assert d(ts, t0 + 10, True, target=None) == (NORMAL, None)
assert d(ts, t0 + 10 + TC.FORCE_AFTER_S, True, target=None) == (NORMAL, True)
# the heat pump ends the run at its target (the valve leaves the tank): the floor, no new Force DHW in the same block
ts = TC.TankSteer()
d(ts, t0, True, target=48.0)
assert ts.last.force is True
d(ts, t0 + 60, True, target=48.0, valve_tank=True)
assert d(ts, t0 + 1800, True, target=48.0, valve_tank=False, defrost=True) == (NORMAL, None)   # a defrost: not the end
assert d(ts, t0 + 2400, True, target=48.0, valve_tank=False) == (FLOOR, None)
assert d(ts, t0 + 2700, True, target=40.0) == (FLOOR, None) and ts.last.force is None          # no restart in the block
d(ts, t0 + 3600, False, target=40.0)
assert d(ts, t0 + 4500, True, target=48.0) == (NORMAL, True)                                    # the next block: a new run
# the heat pump at its maximum: the compressor off for 5 minutes, the valve still on the tank (an electric heater going on)
def running(**kw):  # noqa: E302
    ts = TC.TankSteer()
    d(ts, t0, True, target=48.0, compressor=False)
    assert d(ts, t0 + 60, True, target=48.0, valve_tank=True, compressor=False) == (NORMAL, None)
    d(ts, t0 + 1000, True, target=48.0, valve_tank=True, compressor=False)     # not started yet: not a stop
    assert ts.run_on
    d(ts, t0 + 1100, True, target=48.0, valve_tank=True, compressor=True)
    return ts


ts = running()
assert d(ts, t0 + 1200, True, target=48.0, valve_tank=True, compressor=False) == (NORMAL, None)
assert d(ts, t0 + 1499, True, target=48.0, valve_tank=True, compressor=False) == (NORMAL, None)
assert d(ts, t0 + 1500, True, target=48.0, valve_tank=True, compressor=False) == (FLOOR, None) and "stopped" in ts.last.reason
assert d(ts, t0 + 1600, True, target=40.0, valve_tank=True, compressor=False) == (FLOOR, None)   # no restart in the block
for kw in (dict(compressor=True), dict(compressor=None), dict(compressor=False, defrost=True)):  # water drawn, not known, a defrost
    ts = running()
    d(ts, t0 + 1200, True, target=48.0, valve_tank=True, compressor=False)
    d(ts, t0 + 1300, True, target=48.0, valve_tank=True, **kw)
    d(ts, t0 + 1501, True, target=48.0, valve_tank=True, compressor=False)                       # counts from here again
    assert ts.run_on, kw
# the room below its lowest temperature: a run that is on gets its Minimum run time first (#165), then it ends
cold = dict(target=48.0, room=19.9, hard_min=20.0)
ts = TC.TankSteer()
d(ts, t0, True, target=48.0, room=20.5, hard_min=20.0)
assert d(ts, t0 + 120, True, valve_tank=True, **cold) == (NORMAL, None) and ts.last.state == "run"
assert d(ts, t0 + 120 + MIN_RUN - 1, True, valve_tank=True, **cold) == (NORMAL, None)
assert d(ts, t0 + 120 + MIN_RUN, True, valve_tank=True, **cold) == (FLOOR, None) and "lowest temperature" in ts.last.reason
# a run that is not on yet (a calm start, the valve not on the tank) does not start, nor does a new one
ts = TC.TankSteer()
d(ts, t0, True, target=40.0, tank=40.0, delta=-8.0, room=20.5, hard_min=20.0)
assert ts.last.state == "starting" and ts.force_at is None
assert d(ts, t0 + 60, True, tank=40.0, delta=-8.0, **cold) == (FLOOR, None) and not ts.run_on
ts = TC.TankSteer()
assert d(ts, t0, True, **cold) == (FLOOR, None) and "waits" in ts.last.reason
# the power limit below the run's electricity: at once (also before a start: the run waits)
ts = TC.TankSteer()
d(ts, t0, True, target=48.0, limit_w=2000, run_kw=1.2)
assert ts.run_on
assert d(ts, t0 + 120, True, target=48.0, limit_w=1000, run_kw=1.2, valve_tank=True) == (FLOOR, None)
assert "power limit" in ts.last.reason
ts = TC.TankSteer()
assert d(ts, t0, True, target=40.0, limit_w=1000, run_kw=1.2) == (FLOOR, None) and "waits" in ts.last.reason
assert d(ts, t0 + 300, True, target=40.0, limit_w=1500, run_kw=1.2) == (NORMAL, None)            # the limit allows it
# the calm start (#96): the target raised above the tank by the reheat delta and a margin, no Force DHW; down to the run's
# own target once the run is on
ts = TC.TankSteer()
c8 = dict(tank=43.0, delta=-8.0)
assert d(ts, t0, False, target=40.0, **c8) == (FLOOR, None)
assert d(ts, t0 + 60, True, target=40.0, **c8) == (53.0, None) and "calm" in ts.last.reason            # 43 + 8 + 2
assert d(ts, t0 + 90, True, target=53.0, **c8) == (53.0, None)
assert d(ts, t0 + 150, True, target=53.0, valve_tank=True, **c8) == (53.0, None)                       # on the tank ...
assert d(ts, t0 + 150 + TC.CALM_LOWER_S, True, target=53.0, valve_tank=True, **c8) == (NORMAL, None)   # ... down
assert d(ts, t0 + 600, True, target=48.0, valve_tank=True, **{**c8, "tank": 47.5}) == (NORMAL, None) and ts.last.state == "run"
assert d(ts, t0 + 700, False, target=48.0, valve_tank=True, **c8) == (NORMAL, None)                    # held: Minimum run time
assert d(ts, t0 + 1500, True, target=48.0, **c8) == (FLOOR, None) and ts.calm_fails == ts.fails_today == 0
assert not ts.force_ours
# the plan drops the run before it is on the tank: the floor at once
ts = TC.TankSteer()
d(ts, t0, True, target=40.0, **c8)
assert d(ts, t0 + 200, False, target=53.0, **c8) == (FLOOR, None)
# hard stop while the target is raised: the floor at once; no plan: the Normal tank target
ts = TC.TankSteer()
d(ts, t0, True, target=40.0, room=20.5, hard_min=20.0, **c8)
assert d(ts, t0 + 60, True, target=53.0, room=19.9, hard_min=20.0, **c8) == (FLOOR, None) and ts.calm is None
ts = TC.TankSteer()
d(ts, t0, True, target=40.0, **c8)
assert d(ts, t0 + 60, None, target=53.0, **c8) == (NORMAL, None) and ts.calm is None
ts = TC.TankSteer()
d(ts, t0, True, target=40.0, **c8)
assert d(ts, t0 + 60, True, enabled=False, target=53.0, **c8) == (NORMAL, None) and ts.calm is None     # switched off
# it does not start by itself: Force DHW after CALM_WAIT_S, the Minimum run time from when the tank heats; after two in a row at once
ts = TC.TankSteer()
now = t0
for k in range(TC.CALM_FAIL_LIMIT):
    d(ts, now, False, target=40.0, **c8)
    assert d(ts, now + 60, True, target=40.0, **c8) == (53.0, None)
    assert d(ts, now + 60 + TC.CALM_WAIT_S, True, target=53.0, **c8) == (NORMAL, True) and ts.calm_fails == k + 1
    assert d(ts, now + 120 + TC.CALM_WAIT_S, True, target=48.0, valve_tank=True, force_on=False, **c8) == (NORMAL, None)
    assert d(ts, now + 60 + MIN_RUN + 60, False, target=48.0, valve_tank=True, **c8) == (NORMAL, None)
    assert d(ts, now + 119 + TC.CALM_WAIT_S + MIN_RUN, False, target=48.0, valve_tank=True, **c8) == (NORMAL, None)
    assert d(ts, now + 120 + TC.CALM_WAIT_S + MIN_RUN, False, target=48.0, valve_tank=True, **c8) == (FLOOR, None)
    now += 7200
d(ts, now, False, target=40.0, **c8)
assert d(ts, now + 60, True, target=48.0, **c8) == (NORMAL, True) and ts.fails_today == 0
# the Minimum run time counts from when the tank really heats (#186: 30 minutes planned, 12 of them spent waiting for the
# start): the valve on the tank and the compressor running, not from the planned start
ts = TC.TankSteer()
d(ts, t0, True, target=40.0, compressor=True, **c8)                         # the compressor still heats the house: no count
assert ts.heat_at is None
d(ts, t0 + TC.CALM_WAIT_S, True, target=53.0, compressor=False, **c8)
d(ts, t0 + 700, True, target=48.0, valve_tank=True, compressor=False, **c8)  # on the tank, the compressor not yet
assert ts.heat_at is None
d(ts, t0 + 800, True, target=48.0, valve_tank=True, compressor=True, **c8)
d(ts, t0 + 1200, True, target=48.0, valve_tank=True, compressor=False, **c8)  # a short stop: the count goes on
assert ts.heat_at == t0 + 800
assert d(ts, t0 + 1400, False, target=48.0, valve_tank=True, compressor=True, **c8) == (NORMAL, None) and "held" in ts.last.reason
assert d(ts, t0 + 799 + MIN_RUN, False, target=48.0, valve_tank=True, compressor=True, **c8) == (NORMAL, None)
assert d(ts, t0 + 800 + MIN_RUN, False, target=48.0, valve_tank=True, compressor=True, **c8) == (FLOOR, None)
# ... and a new run counts again; a compressor that never starts does not hold the run past the Minimum run time
d(ts, t0 + 7100, False, target=40.0, **c8)
d(ts, t0 + 7200, True, target=48.0, **c8)
assert ts.run_on and ts.heat_at is None
d(ts, t0 + 7300, True, target=48.0, valve_tank=True, compressor=False, tank=47.5, delta=-8.0)
assert d(ts, t0 + 7200 + TC.CALM_WAIT_S + MIN_RUN, False, target=48.0, valve_tank=True, compressor=False, **c8) == (FLOOR, None)
# a tank too warm to start below 55 °C, or one not known: Force DHW as before; without TOP22 its initial 8 K; a small delta
for kw, want in ((dict(tank=46.0, delta=-8.0), 55.0), (dict(tank=47.0, delta=-8.0), None), (dict(tank=None), None),
                 (dict(tank=44.0), 54.0), (dict(tank=50.0, delta=-2.0), 54.0), (dict(tank=41.0, delta=-3.0), 48.0)):
    ts = TC.TankSteer()
    assert d(ts, t0, True, target=48.0, **kw) == ((want, None) if want else (NORMAL, True)), kw
# the heat pump heats the tank already: only the run's target
ts = TC.TankSteer()
assert d(ts, t0, True, target=40.0, valve_tank=True, **c8) == (NORMAL, None) and ts.calm is None
assert d(ts, t0 + 60, True, target=48.0, valve_tank=True, **c8) == (NORMAL, None) and ts.last.state == "run"
# runs that do not start: counted, the run ends with the floor; fail_limit of them block the day
ts = TC.TankSteer()
now = t0
for k in range(TC.FAIL_LIMIT):
    d(ts, now, False, target=40.0)
    d(ts, now + 60, True, target=48.0)
    assert ts.last.force is True
    w = d(ts, now + 60 + TC.START_WAIT_S, True, target=48.0)
    assert ts.fails_today == k + 1
    now += 7200
assert ts.blocked and w == (NORMAL, None) and ts.last.state == "handed back"
assert d(ts, now, True, target=48.0) == (NORMAL, None)                     # blocked: the heat pump's own reheat
n = TC.TankNow(now=now + 86400, planned=False, valve_tank=False, day="2026-12-19", hour=1)
assert ts.decide(n, enabled=True, floor=FLOOR, normal=NORMAL, min_run_s=MIN_RUN).target == FLOOR and not ts.blocked
assert ts.fails[-1]["hour"] == 14 and not ts.fails[-1]["night"]
# no plan, or a plan without the tank: the Normal tank target
ts = TC.TankSteer()
assert d(ts, t0, None, target=40.0) == (NORMAL, None)
# switched off: nothing when it never steered; the Normal tank target back once after steering (our Force DHW reset)
ts = TC.TankSteer()
assert d(ts, t0, True, enabled=False) == (None, None)
d(ts, t0, True, target=48.0)
assert d(ts, t0 + 60, True, enabled=False, target=48.0, force_on=True) == (NORMAL, False)
assert d(ts, t0 + 120, True, enabled=False, target=48.0, force_on=True) == (None, None)
# the operating mode
assert TC.mode_has_dhw("Heat+DHW") and TC.mode_has_dhw("DHW only") and TC.mode_has_dhw("4") and TC.mode_has_dhw("Auto(Heat)+DHW")
assert TC.mode_has_dhw("Heat only") is False and TC.mode_has_dhw("1") is False and TC.mode_has_dhw("unavailable") is None
# Tank preloading (ADR-0012 decision 11): the run's Tank target is its planned end, whole degrees, between the Normal
# and the Maximum tank target; Force DHW once the unit shows it; no planned end or no top: the Normal tank target


def dp(ts, now, planned, top=53.0, **kw):
    n = TC.TankNow(now=now, planned=planned, **{"valve_tank": False, "day": "2026-12-18", "hour": 14, **kw})
    w = ts.decide(n, enabled=True, floor=FLOOR, normal=NORMAL, min_run_s=MIN_RUN, top=top)
    return (w.target, w.force)


ts = TC.TankSteer()
assert dp(ts, t0, False, target=40.0) == (FLOOR, None)
assert dp(ts, t0 + 60, True, target=40.0, run_end=51.4) == (51.0, None)          # the planned end, rounded
assert "51 °C" in ts.last.reason
assert dp(ts, t0 + 90, True, target=48.0, run_end=51.4) == (51.0, None)          # 48 shown: not yet 51, no Force DHW
assert dp(ts, t0 + 120, True, target=51.0, run_end=51.4) == (51.0, True)         # 51 shown: Force DHW
assert dp(ts, t0 + 400, True, target=51.0, run_end=52.6, valve_tank=True) == (53.0, None)   # a replan: the new end
ts = TC.TankSteer()
dp(ts, t0, False)
assert dp(ts, t0 + 60, True, target=40.0, run_end=58.0) == (53.0, None)          # never above the Maximum tank target
ts = TC.TankSteer()
dp(ts, t0, False)
assert dp(ts, t0 + 60, True, target=40.0, run_end=45.0) == (NORMAL, None)        # never below the Normal tank target
ts = TC.TankSteer()
dp(ts, t0, False)
assert dp(ts, t0 + 60, True, target=40.0) == (NORMAL, None)                      # no planned end: the Normal target
ts = TC.TankSteer()
dp(ts, t0, False, top=None)
assert dp(ts, t0 + 60, True, top=None, target=40.0, run_end=51.0) == (NORMAL, None)   # no top: no preloading
print("Tank preloading: the run's Tank target is its planned end ok")
print("TankSteer ok")

# ---------------------------------------------------------------- 2. the fallback rules and the conflict check
v = {"model": "X", "offset": -5.0, "slope": -0.1, "line": [[-10.0, -20.0], [5.0, -5.0]], "min_heating_min": 40.0,
     "pipe_below_min": 3.0, "auto_force_after_h": None, "auto_force_below_c": None}
plain, tank = HR.generate(v, 80), HR.generate(v, 80, 48.0)
assert "SetDHWTemp" not in plain.text and plain.digest == tank.digest            # the guard's hash: the same
assert "@SetDHWTemp = 48;" in tank.text and f"on timer={HR.TANK} then" in tank.text
assert HR.check(tank.text, tank).ok and HR.check(plain.text, tank).ok           # the guard check is about the guard
assert HR.tank_fallback(tank.text, tank) is None and "no step" in HR.tank_fallback(plain.text, tank)
assert "not 50" in HR.tank_fallback(tank.text, HR.generate(v, 80, 50.0))
assert HR.tank_fallback(plain.text, plain) is None
own = "on mytank then\n   @SetDHWTemp = 55;\nend\non myforce then\n   @SetForceDHW = 1;\nend\n"
a0, a1 = RD.analyse(tank.text + "\n" + own, tank), RD.analyse(tank.text + "\n" + own, tank, tank=True)
assert a0["conflicts"] == [] and [c["block"] for c in a1["conflicts"]] == ["mytank", "myforce"], (a0, a1)
assert RD.analyse(tank.text, tank, tank=True)["conflicts"] == []                 # HeishaOpt's own tank step: no conflict
print("fallback rules and conflicts ok")


# ---------------------------------------------------------------- 3. on a stand-in Home Assistant
def tank_model():
    use = [0.0] * 24
    use[7] = use[19] = 1.5
    run = lambda t: {"t_out": t, "heat_kw": 3.0, "elec_kw": 1.2, "cop": 2.5, "hz": 40.0, "length_h": 0.75, "runs": 5}
    return TM.TankModel(ok=True, loss_k=0.15, use_h=use, capacity=0.25, run_bands=[run(2.5)], run_all=run(None),
                        runs=10, days=12)


TANK_SRC = {"tank_temp": "sensor.tank", "tank_target": "number.tank_target", "force_dhw": "switch.force_dhw",
            "operating_mode": "select.operating_mode", "dhw_installed": "binary_sensor.dhw_installed"}


def setup(tank=True, mode_state="Heat+DHW", switch=True):
    src = S.src
    S.src = {**src, **(TANK_SRC if tank else {})}
    try:
        hass, c = S.setup(S.fc)
    finally:
        S.src = src
    st = hass.states
    if tank:
        st.set("sensor.tank", 47.5)                    # too warm for a calm start: Force DHW
        st.set("number.tank_target", 48.0); st.set("switch.force_dhw", "off")
        st.set("select.operating_mode", mode_state); st.set("binary_sensor.dhw_installed", "on")
        c.local_fit.tank = tank_model()
    c.settings.update(mode="on", plan_hot_water=switch, control_target=False)
    return hass, c


STEP = {"ts": time.time() - 60, "tank": True, "tank_pel": 1.2, "q_set": 0.0, "mode": "off", "t_room": 20.6,
        "tmin": 20.0, "target": 20.8, "t_out": 3.0}


def tank_calls(hass):
    return [x for x in hass.services.calls if x[2].get("entity_id") in ("number.tank_target", "switch.force_dhw")]


async def tick(hass, c, now, step, **states):
    for k, v in states.items():
        hass.states.set(k, v)
    c.planner.current_step = lambda: step
    c.live._measure()
    c.live._control(now, step)
    await asyncio.sleep(0)


async def main():
    now = time.time()
    # a planned run: the floor outside it, the Normal tank target then Force DHW once, the reset, the floor after
    hass, c = setup()
    assert c.hot_water.available() == (True, "") and c.hot_water.steering_on()
    await tick(hass, c, now, {**STEP, "tank": False})
    assert tank_calls(hass) == [("number", "set_value", {"entity_id": "number.tank_target", "value": 40.0})], hass.services.calls
    hass.services.calls.clear()
    await tick(hass, c, now + 60, STEP, **{"number.tank_target": 40.0})
    assert tank_calls(hass) == [("number", "set_value", {"entity_id": "number.tank_target", "value": 48.0})], tank_calls(hass)
    await tick(hass, c, now + 90, STEP, **{"number.tank_target": 48.0})
    assert tank_calls(hass)[1:] == [("switch", "turn_on", {"entity_id": "switch.force_dhw"})], tank_calls(hass)
    for k in range(5):                                # the run goes on: nothing more, Force DHW never again
        await tick(hass, c, now + 120 + 60 * k, STEP, **{"switch.force_dhw": "on", "sensor.valve": "Room"})
    assert len(tank_calls(hass)) == 2, tank_calls(hass)
    await tick(hass, c, now + 500, STEP, **{"sensor.valve": "Tank"})      # the run started, Force DHW kept on: reset once
    await tick(hass, c, now + 560, STEP)
    assert tank_calls(hass)[2:] == [("switch", "turn_off", {"entity_id": "switch.force_dhw"})], tank_calls(hass)
    await tick(hass, c, now + 900, {**STEP, "tank": False}, **{"switch.force_dhw": "off"})   # within the Minimum run time
    assert len(tank_calls(hass)) == 3
    await tick(hass, c, now + 500 + MIN_RUN + 1, {**STEP, "tank": False})   # the plan pauses it: the floor
    assert tank_calls(hass)[3:] == [("number", "set_value", {"entity_id": "number.tank_target", "value": 40.0})], tank_calls(hass)
    assert {x["item"] for x in c.live.control_last} <= {"tank", "force", "pump", "alt", "hp", "heater"}
    w = c.heishamon.writes.info(time.time())["per_item"]
    assert w.get("tank") == 3 and w.get("force") == 2, w
    info = c.local_fit.tank_info()["steer"]
    assert info["switch"] and info["available"] and info["on"] and info["fails_today"] == 0 and not info["night_block"] and info["outside_run"] is None, info
    print("a planned run on the stand-in: floor, target, Force DHW once, reset once, floor ok")

    # a calm start (#96): the raised target, the run's own once it is on the tank, the floor; Force DHW never sent
    hass, c = setup()
    val = lambda: [x[2]["value"] for x in tank_calls(hass) if x[0] == "number"]
    await tick(hass, c, now, {**STEP, "tank": False}, **{"sensor.tank": 43.0})
    await tick(hass, c, now + 60, STEP, **{"number.tank_target": 40.0})
    assert val() == [40.0, 53.0], tank_calls(hass)
    await tick(hass, c, now + 90, STEP, **{"number.tank_target": 53.0})
    await tick(hass, c, now + 150, STEP, **{"sensor.valve": "Tank"})
    await tick(hass, c, now + 300, STEP)
    assert val() == [40.0, 53.0, 48.0], tank_calls(hass)
    await tick(hass, c, now + 330, STEP, **{"number.tank_target": 48.0})
    await tick(hass, c, now + 2400, {**STEP, "tank": False}, **{"sensor.tank": 47.0})
    assert val() == [40.0, 53.0, 48.0, 40.0] and all(x[0] == "number" for x in tank_calls(hass)), tank_calls(hass)
    print("a calm start on the stand-in: raised, lowered, floor, no Force DHW ok")

    # the room below its lowest temperature during a run: nothing written within the Minimum run time (#165), then the floor
    hass, c = setup()
    await tick(hass, c, now, STEP, **{"number.tank_target": 40.0})
    await tick(hass, c, now + 30, STEP, **{"number.tank_target": 48.0})
    hass.services.calls.clear()
    await tick(hass, c, now + 120, STEP, **{"sensor.room": 19.8, "sensor.valve": "Tank"})
    assert tank_calls(hass) == [], tank_calls(hass)
    await tick(hass, c, now + 120 + 1801, STEP, **{"sensor.room": 19.8, "sensor.valve": "Tank"})
    assert tank_calls(hass) == [("number", "set_value", {"entity_id": "number.tank_target", "value": 40.0})], tank_calls(hass)
    print("a cold room during a run ok")

    # the power limit in force below the run's electricity: the floor at once
    hass, c = setup()
    await tick(hass, c, now, STEP, **{"number.tank_target": 40.0})
    await tick(hass, c, now + 30, STEP, **{"number.tank_target": 48.0})
    hass.services.calls.clear()
    c.settings["power_limit"] = 800.0
    await tick(hass, c, now + 120, STEP, **{"sensor.valve": "Tank"})
    assert tank_calls(hass) == [("number", "set_value", {"entity_id": "number.tank_target", "value": 40.0})], tank_calls(hass)
    assert "power limit" in c.hot_water.steer.last.reason
    # a run HeishaOpt did not plan is never blocked: the valve on the tank, no planned run, a low limit: nothing more
    hass.services.calls.clear()
    await tick(hass, c, now + 4000, {**STEP, "tank": False}, **{"number.tank_target": 40.0})
    assert tank_calls(hass) == [], tank_calls(hass)
    print("power-limit stop ok")

    # a mode without hot water: unavailable (the switch says why and refuses), nothing written
    hass, c = setup(mode_state="Heat only")
    ok, why = c.hot_water.available()
    assert not ok and "no hot water" in why and not c.hot_water.steering_on(), why
    await tick(hass, c, now, STEP)
    assert tank_calls(hass) == []
    SW = importlib.import_module("wpo.switch")
    s = SW.WpoSwitch(c, "plan_hot_water", "Plan hot water", False, "mdi:x")
    s.async_write_ha_state = lambda: None
    assert s.available and s.extra_state_attributes["available_reason"] == why
    c.settings["plan_hot_water"] = False
    try:
        await s.async_turn_on()
    except HomeAssistantError as err:
        assert "no hot water" in str(err)
    else:
        raise AssertionError("not refused")
    assert not c.settings["plan_hot_water"]
    # the choice after a restart: kept by itself, also when the switch was unavailable when Home Assistant stopped
    async def restart(state, extra):
        w = SW.WpoSwitch(c, "plan_hot_water", "Plan hot water", False, "mdi:x")
        async def last():
            return None if state is None else types.SimpleNamespace(state=state)
        async def more():
            return extra
        w.async_get_last_state, w.async_get_last_extra_data = last, more
        w.async_on_remove = lambda f: f()                  # its listener off again
        c.settings["plan_hot_water"] = None
        await w.async_added_to_hass()
        return c.settings["plan_hot_water"]
    c.settings["plan_hot_water"] = True
    kept_on = s.extra_restore_state_data
    c.settings["plan_hot_water"] = False
    kept_off = s.extra_restore_state_data
    assert kept_on.as_dict() == {"on": True} and kept_off.as_dict() == {"on": False}
    assert await restart("unavailable", kept_on) is True and await restart("unavailable", kept_off) is False
    assert await restart("on", None) is True and await restart("off", None) is False      # saved by an older version
    assert await restart("unavailable", None) is False and await restart(None, None) is False
    c.settings["plan_hot_water"] = False
    # HeishaMon's values come in after the start: the switch shows it by itself (#109: unavailable until touched)
    w = SW.WpoSwitch(c, "plan_hot_water", "Plan hot water", False, "mdi:x")
    async def none():
        return None
    w.async_get_last_state = w.async_get_last_extra_data = none
    off, wrote, there = [], [], [False]
    w.async_on_remove, w.async_write_ha_state = off.append, lambda: wrote.append(w.available)
    real, c.local_fit.tank_present = c.local_fit.tank_present, lambda: there[0]
    await w.async_added_to_hass()
    c._notify()
    there[0] = True
    c._notify(); c._notify()                               # written once: nothing changed the second time
    there[0] = False
    c._notify()
    assert wrote == [False, True, False], wrote
    off[0]()
    there[0] = True
    c._notify()
    assert len(wrote) == 3
    c.local_fit.tank_present = real
    # the reason in the log, once: a warning while Plan hot water is on
    import logging
    seen = []
    h = logging.Handler(); h.emit = lambda r: seen.append((r.levelno, r.getMessage()))
    lg = logging.getLogger(type(c.live).__module__.rsplit(".", 2)[0] + ".coordinator"); old = lg.level
    lg.addHandler(h); lg.setLevel(logging.INFO)
    c.hot_water._why = None; c.settings["plan_hot_water"] = True
    for state in ("Heat only", "unknown", "Heat only", "Heat+DHW", "Heat+DHW", "Heat only"):
        await tick(hass, c, now, STEP, **{"select.operating_mode": state})
    lg.removeHandler(h); lg.setLevel(old)
    seen = [x for x in seen if "Plan hot water is" in x[1]]
    assert [x[0] for x in seen] == [logging.WARNING, logging.INFO, logging.WARNING] and "no hot water" in seen[0][1], seen
    # in mode shadow the plan holds the tank only with Plan hot water on (#109)
    for sw in (False, True):
        hass, c = setup(switch=sw)
        c.settings["mode"] = "shadow"
        c.live.update_target()
        await c.planner.async_replan()
        assert c.planner.plan.ok and ("tank" in c.planner.plan.steps[0]) == sw, (sw, c.plan_message)
    # in mode on the plan holds the tank only with Plan hot water steering (else stage 2's gate), and not when blocked
    for sw in (False, True):
        hass, c = setup(switch=sw)
        c.live.update_target()
        await c.planner.async_replan()
        assert c.planner.plan.ok and ("tank" in c.planner.plan.steps[0]) == sw, (sw, c.plan_message)
    c.hot_water.steer.blocked = True
    await c.planner.async_replan()
    assert "tank" not in c.planner.plan.steps[0]
    print("a mode without hot water: unavailable, nothing written ok")

    # the switch off: nothing written; switched off after steering: the Normal tank target back once
    hass, c = setup(switch=False)
    for k in range(3):
        await tick(hass, c, now + 60 * k, STEP, **{"number.tank_target": 48.0})
    assert tank_calls(hass) == []
    hass, c = setup()
    await tick(hass, c, now, {**STEP, "tank": False})
    hass.states.set("number.tank_target", 40.0)
    c.settings["plan_hot_water"] = False
    hass.services.calls.clear()
    await tick(hass, c, now + 60, {**STEP, "tank": False})
    await tick(hass, c, now + 120, {**STEP, "tank": False})
    assert tank_calls(hass) == [("number", "set_value", {"entity_id": "number.tank_target", "value": 48.0})], tank_calls(hass)
    # ... also when the mode leaves on (shadow writes nothing else)
    hass, c = setup()
    await tick(hass, c, now, {**STEP, "tank": False})
    hass.states.set("number.tank_target", 40.0)
    c.settings["mode"] = "shadow"
    hass.services.calls.clear()
    await tick(hass, c, now + 60, {**STEP, "tank": False})
    assert tank_calls(hass) == [("number", "set_value", {"entity_id": "number.tank_target", "value": 48.0})], tank_calls(hass)
    assert c._stored()["hplink"]["tank_by_us"] is False
    print("switch off: nothing; handed back after steering ok")

    # no tank at all: inert (nothing written, no tank in the panel data, the switch unavailable)
    hass, c = setup(tank=False)
    c.settings["plan_hot_water"] = True
    await tick(hass, c, now, STEP)
    assert tank_calls(hass) == [] and not [x for x in hass.services.calls if "tank" in str(x) or "force" in str(x)]
    assert c.local_fit.tank_info() is None and not c.hot_water.available()[0]
    assert not SW.WpoSwitch(c, "plan_hot_water", "Plan hot water", False, "mdi:x").available
    print("no tank: inert ok")

asyncio.run(main())
print("tank steering ok")
