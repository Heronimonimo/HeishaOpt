import time
"""Smoke test of the coordinator with stand-in HA modules: live updates, water target, health,
replanning, and sensors becoming unavailable."""
import asyncio, importlib, os, sys, time, types
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "modelbuild", "hw")]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402
C = importlib.import_module("wpo.coordinator")

src = {"room": "sensor.room", "price": "sensor.price",
       "heat_power": "sensor.hp_heat", "elec_power": "sensor.hp_elec", "outlet": "sensor.outlet", "inlet": "sensor.inlet",
       "pump_flow": "sensor.flow", "compressor_freq": "sensor.freq", "defrost": "switch.defrost_routine",
       "outdoor_hp": "sensor.hp_out", "outdoor_pipe": "sensor.pipe", "three_way_valve": "sensor.valve"}
now = datetime.now(timezone(timedelta(hours=1)))
mid = now.replace(hour=0, minute=0, second=0, microsecond=0)
raw = lambda d: [{"start": (mid + timedelta(days=d, hours=h)).isoformat(), "end": (mid + timedelta(days=d, hours=h + 1)).isoformat(),
                  "value": 0.10 + 0.05 * (17 <= h < 21)} for h in range(24)]
fc = [{"datetime": (now + timedelta(hours=h)).isoformat(), "temperature": 3.0, "wind_speed": 4.0} for h in range(24)]


def om_forecast(hours=60, temp=3.0):
    """Open-Meteo's forecast as plan/forecast.py keeps it: (fetched, [(ts, temp, wind km/h, W/m², rh %)], current)."""
    h0 = time.time() // 3600 * 3600
    return (time.time(), [(h0 + 3600 * k, temp, 14.4, 0.0, 85) for k in range(-1, hours)], (temp, 14.4, None, 85))


def setup(forecast, settled=True):
    hass = ha_stub.Hass(forecast)
    s = hass.states
    s.set("sensor.room", 20.3, {"unit_of_measurement": "°C"})
    s.set("sensor.price", 0.12, {"raw_today": raw(0), "raw_tomorrow": raw(1)})
    s.set("sensor.hp_out", 2.5); s.set("sensor.pipe", -4.0)
    s.set("sensor.hp_heat", 2500, {"unit_of_measurement": "W"}); s.set("sensor.hp_elec", 600, {"unit_of_measurement": "W"})
    s.set("sensor.outlet", 28.0); s.set("sensor.inlet", 25.0); s.set("sensor.flow", 14.0); s.set("sensor.freq", 22)
    s.set("switch.defrost_routine", "off"); s.set("sensor.valve", "Room")
    coord = C.WpoCoordinator(hass, ha_stub.sys.modules["homeassistant.config_entries"].ConfigEntry(src))
    # no home location in this stub: Open-Meteo's forecast as if just fetched (the fetch: test_coordinator_parts);
    # forecast None: none, so the heat pump's outdoor reading held flat
    if forecast is not None:
        coord.forecast._om = om_forecast()
    stub = DefaultUnit()                               # the stand-in heat pump (the integration has only fitted models)
    coord.unit_live.unit_model = lambda: stub

    async def _stays():                                # the stand-in is the heat pump
        return True
    coord.unit_live.async_load_unit = _stays
    # the stand-in unit has no Model sensor: taken as a Steerable Model, its frequency limits verified (else mode on
    # runs as shadow, heatpump/frequency_report.py; tested there, in test_frequency_report and test_mode_select)
    coord.frequency_report._support_cache = (None, {"state": "steerable", "points": 10, "reason": None})
    if settled:
        coord._started -= importlib.import_module("wpo.plan.replan").ROOM_SETTLE_S              # as if started a while ago
    return hass, coord


async def main():
    hass, c = setup(fc, settled=False)                 # just started: the first plan waits for the room sensor
    await c.planner.async_replan()
    assert c.planner.plan is None and "settle" in c.plan_message, c.plan_message
    hass, c = setup(fc)
    # replans on the clock: just after each quarter hour, or to catch up after 16 min
    from datetime import datetime as _dt
    c.planner._last_plan = time.time()
    due = [m for m in range(4, 60, 5) if c.planner._replan_due(_dt(2026, 12, 1, 7, m, 30))]
    assert due == [14, 29, 44, 59], due
    c.planner._last_plan = time.time() - 17 * 60
    assert c.planner._replan_due(_dt(2026, 12, 1, 7, 10, 30))
    c.live.update_target()
    await c.planner.async_replan()
    print("plan:", c.plan_message, "| steps", len(c.planner.plan.steps) if c.planner.plan else 0, "| target", c.steer.target_now,
          f"({c.steer.target_reason}) | health", c.health()[0])
    assert c.planner.plan and c.planner.plan.ok and c.steer.target_now is not None and c.health()[0] == "ok", c.health()
    assert abs(c.live.heat_power - 14 / 60 * 4.186 * 3) < 0.01
    # the corrected water now and the heat counters (measured_history): stored with the rest
    assert c.live.water_corrected["flow"] == 28.0 and c.live.water_corrected["inlet"] == 25.0 and c.live.water_corrected["lpm"] == 14.0
    assert c._stored()["heat_counters"] == c.heat_counters.to_list()

    # defrost state unknown → water target left unchanged, health degraded
    before = c.steer.target_now
    hass.states.set("switch.defrost_routine", "unavailable")
    hass.states.set("sensor.outlet", 31.0)
    c.live.update_target()
    st, info = c.health()
    print("defrost unknown:", c.steer.target_reason, "| health", st, info["reduced"])
    assert c.steer.target_now == before and "unknown" in c.steer.target_reason and st == "degraded"
    assert "defrost" in info["unavailable_since"]
    hass.states.set("switch.defrost_routine", "off")

    # hot water: the House heat power 0, the Heat power (all water) goes to the tank
    checked, sample = [], c.elec_check.sample
    c.elec_check.sample = lambda now, running, kw: (checked.append(running), sample(now, running, kw))
    c.live.update_target()
    hass.states.set("sensor.valve", "Tank"); c.live.update_target()
    assert checked == [True, False], checked           # the electricity check: not during hot water (#91)
    c.elec_check.sample = sample
    assert c.live.house_heat_power == 0.0 and c.live.dhw_now and c.live.hot_water_heat_power == c.live.heat_power
    hass.states.set("sensor.valve", "Room"); c.live.update_target()

    # no weather forecast at all → the heat pump's outdoor reading held flat, not 0 °C
    hass2, c2 = setup(None)
    await c2.planner.async_replan()
    print("no weather:", c2.plan_message, "| fallback:", c2.forecast._weather_fallback, "| t_out", c2.planner.plan.steps[0]["t_out"])
    assert c2.planner.plan and c2.planner.plan.steps[0]["t_out"] == 2.5
    assert c2.forecast._weather_fallback and "sensor.hp_out" in c2.forecast._weather_fallback
    # and with the heat pump's outdoor reading gone too → no plan instead of a wrong one
    hass3, c3 = setup(None)
    hass3.states.set("sensor.hp_out", "unavailable")
    await c3.planner.async_replan()
    print("no outdoor at all:", c3.plan_message, "| health", c3.health()[0])
    assert c3.planner.plan is None and "no outdoor temperature" in c3.plan_message and c3.health()[0] == "no plan"

    # room unavailable → no new plan; after the stale limit the plan stops driving the target
    hass.states.set("sensor.room", "unavailable")
    await c.planner.async_replan()
    c.planner.plan_at = c.planner.plan_at - timedelta(minutes=c.settings["plan_stale_min"] + 1)
    c.live.update_target()
    st, info = c.health()
    print("room unavailable + stale:", c.plan_message, "|", c.steer.target_reason, "| health", st)
    assert c.planner.current_step() is None and st == "no plan" and info["plan_stale"]

    # HeishaMon's heat sensor missing: the calculated heat (flow × ΔT) carries on, no gap
    hass.states.set("sensor.hp_heat", "unavailable"); c.live.update_target()
    assert not c.observer._gap and c.live.heat_power is not None
    # no heat at all (pump flow missing too): the bias window is skipped, not counted as zero heat
    hass.states.set("sensor.flow", "unavailable"); c.live.update_target()
    assert c.observer._gap and c.room_filter._gap
    print("coordinator smoke test ok")

if __name__ == "__main__":
    asyncio.run(main())


# replans do not pile up: many requests while one runs leave at most one waiting (3-4 Dec: dozens queued at a restart)
async def _pile():
    hass, c = setup(fc)
    c.live.update_target()
    n = {"plans": 0}
    orig = c.planner._replan

    async def slow():
        n["plans"] += 1
        await asyncio.sleep(0.05)
        await orig()
    c.planner._replan = slow
    await asyncio.gather(*[c.planner.async_replan() for _ in range(20)])
    assert n["plans"] == 2, n
    # the room listener: no replan while the plan only waits for start-up
    c.plan_message = "start-up: the room temperature settles (2 min)"
    calls = []
    c.hass.async_create_task = lambda coro: (calls.append(1), coro.close())
    c._on_room(type("E", (), {"data": {"new_state": type("S", (), {"state": "20.5"})()}})())
    assert not calls
    print("replan queue ok")
asyncio.run(_pile())


# the daily plans of the comfort styles hold up nothing: the plan is in use before them, a new one that waits goes
# between two of them, and they run once at a time
async def _styles_between():
    hass, c = setup(fc)
    pl, order, running = c.planner, [], asyncio.Event()
    go_on = asyncio.Event()

    async def plan():
        order.append("plan")
        pl._style_input = ()

    async def work_out(run, now):
        for _ in range(4):
            await run()
        return []

    async def job(fn, *args):
        if fn != pl.process.run:                       # something else, such as a file
            return fn(*args)
        order.append("style")
        running.set()
        await go_on.wait()
    pl._replan, pl.styles.work_out, pl.styles.due = plan, work_out, lambda now: order.count("style") < 4
    hass.async_add_executor_job = job
    await pl.async_replan()
    first = pl._style_task
    assert order == ["plan"] and not first.done(), order
    await running.wait()
    new = asyncio.ensure_future(pl.async_replan())
    await asyncio.sleep(0)                             # it waits for the first of the four
    go_on.set()
    await asyncio.gather(new, first)
    assert pl._style_task is first
    assert order == ["plan", "style", "plan", "style", "style", "style"], order
asyncio.run(_styles_between())


# after a restart the stored plan steers until the first new plan (4 Dec: 10 minutes on the last target, then a stop)
async def _restore():
    import time as _t
    hass, c = setup(fc)
    await c.planner.async_replan()
    assert c.planner.plan and c.planner.plan.ok and not c.planner.plan_restored
    stored = c._plan_store.data
    assert stored and stored["plan"]["steps"] and stored["plan_at"]
    _h2, c2 = setup(fc)
    c2._plan_store.data = stored
    await c2._restore_plan()
    assert c2.planner.plan_restored and c2.planner.plan.steps == c.planner.plan.steps and c2.planner.current_step() is not None, c2.plan_message
    assert c2.plan_message.startswith("restored plan from"), c2.plan_message
    c2._started = _t.time()                                   # the start-up wait: the restored plan stays in use
    await c2.planner._replan()
    assert c2.planner.plan_restored and "restored plan from" in c2.plan_message and "first new plan" in c2.plan_message, c2.plan_message
    c2._started = _t.time() - 3600                            # the first new plan replaces it
    await c2.planner.async_replan()
    assert c2.planner.plan.ok and not c2.planner.plan_restored and c2.plan_message.startswith("ok"), c2.plan_message
    # a stale stored plan is not restored
    _h3, c3 = setup(fc)
    old = dict(stored); old["plan_at"] = (datetime.fromisoformat(stored["plan_at"]) - timedelta(hours=8)).isoformat()
    c3._plan_store.data = old
    await c3._restore_plan()
    assert c3.planner.plan is None and not c3.planner.plan_restored
    print("plan restore ok")

if __name__ == "__main__":
    asyncio.run(_restore())


# min on / min off time as hard limits on the heat pump, whatever the plan says (4 Dec 08:26, 08:30: a plan computed
# from the state minutes earlier stopped the compressor 46-55 s after a start)
async def _guard():
    import time as _t
    hass, c = setup(fc)
    c._started = _t.time() - 3600
    await c.planner.async_replan()
    now = _t.time()
    st = c.planner.step_at(now)
    assert st is not None
    st["q_set"], st["mode"] = 0.0, "off"                         # the plan: off now
    c.live._was_running, c.live.heating.start, c.live.dhw_now = True, now - 120, False   # started 2 minutes ago (by us)
    g = c.planner.current_step()
    assert g["q_set"] > 0 and g["mode"] == "low" and g["guard"].startswith("min on time"), g
    assert not c.pump._plan_off_for(now, 60)                         # the pump and the heat pump switch see the heat too
    c.live.heating.start = c._started + 1                                 # already running when the integration started: not ours
    assert c.planner.current_step()["q_set"] == 0.0
    c.live.heating.start = now - 40 * 60                                  # past the min on time
    assert c.planner.current_step()["q_set"] == 0.0
    st["q_set"], st["mode"] = 3.0, "normal"                       # the plan: on now
    c.live._was_running, c.live.heating.start, c.live.heating.stop = False, None, now - 5 * 60   # stopped 5 minutes ago
    g = c.planner.current_step()
    assert g["q_set"] == 0.0 and g["guard"].startswith("min off time"), g
    c.live.heating.stop = now - 20 * 60
    assert c.planner.current_step()["q_set"] == 3.0 and "guard" not in c.planner.current_step()
    c.live.update_target()
    c.live.heating.stop = c._started + 30                                 # a stop seen right after the integration started
    assert c.planner.current_step()["q_set"] == 3.0 and "guard" not in c.planner.current_step()
    # an unavailable reading (HeishaMon reconnecting) is not a stop (4 Dec 11:00:49)
    c.live.heating.stop = None
    hass.states.set("sensor.freq", 22); hass.states.set("sensor.hp_heat", 2500, {"unit_of_measurement": "W"})
    c.live._measure(); assert c.live._was_running and c.live.heating.stop is None
    hass.states.set("sensor.freq", "unavailable"); hass.states.set("sensor.hp_heat", "unavailable")
    c.live._measure(); assert c.live._was_running and c.live.heating.stop is None
    hass.states.set("sensor.freq", 0)
    c.live._measure(); assert not c.live._was_running and c.live.heating.stop is not None   # a real stop still counts
    print("min on / min off guard ok")
    # the controller is told when the compressor heats the tank: the heartbeat goes on in a hot-water run (#126)
    c.settings["mode"] = "shadow"
    c.live._control(now, c.planner.current_step())           # settles the controller for this mode
    seen, decide = [], c.live.controller.decide
    c.live.controller.decide = lambda t, want, cur, *a, **k: (seen.append(cur), decide(t, want, cur, *a, **k))[1]
    c.live._was_running = True
    for tank in (True, False):
        c.live.dhw_now = tank
        c.live._control(now, c.planner.current_step())
    assert [(s.hot_water, s.steps) for s in seen] == [(True, False), (False, True)], seen
    print("hot water told to the controller ok")

if __name__ == "__main__":
    asyncio.run(_guard())


# files of earlier versions (the own 5-minute history, the forecast log) are removed at the start; nothing written since
async def _old_files():
    import os
    hass, c = setup(fc)
    paths = [hass.config.path(".storage", f"wp_optimizer.{c.entry.entry_id}.history"),
             hass.config.path("wp_optimizer", f"forecast_log_{c.entry.entry_id}.jsonl")]
    for pth in paths:
        os.makedirs(os.path.dirname(pth), exist_ok=True)
        open(pth, "w").write("{}")
    await c._remove_old_files()
    assert not any(os.path.exists(pth) for pth in paths) and not os.path.exists(hass.config.path("wp_optimizer"))
    await c.planner.async_replan()
    assert not os.path.exists(hass.config.path("wp_optimizer"))           # no forecast log any more
    print("old files removed ok")

if __name__ == "__main__":
    asyncio.run(_old_files())
