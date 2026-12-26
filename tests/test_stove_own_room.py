"""A heat source that heats only its own room (models/other_heat.py own_room; owner, 18 Dec 2026): a stove in the living
room with the doors shut. While it is on (and colder outside than its threshold) the plan leaves its heat out and starts
from min(room, target), so the heat pump keeps heating the rest of the house; the building mass and the model bias hold;
the House model fit leaves its hours and the fade-out after them out. Above the threshold it counts as before."""
import asyncio, importlib, os, sys, time as _t

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
OH = importlib.import_module("wpo.models.other_heat")

# ---------------------------------------------------------------- the option
s = OH.parse_sources([{"name": "Stove", "on_entity": "switch.stove", "kind": "fuel", "own_room": True, "own_room_below_c": "5"},
                      {"name": "Airco", "on_entity": "climate.ac", "kind": "airco"}])
assert s[0]["own_room"] is True and s[0]["own_room_below_c"] == 5.0
assert s[1]["own_room"] is False and s[1]["own_room_below_c"] is None
assert OH.own_room_now(s[0], True, 3.0) and not OH.own_room_now(s[0], True, 5.0) and not OH.own_room_now(s[0], False, 0.0)
assert OH.own_room_now(s[0], True, None)                                  # outdoor unknown: counts as below
assert not OH.own_room_now(s[1], True, -5.0)
assert OH.own_room_now({**s[0], "own_room_below_c": None}, True, 15.0)    # no threshold: always
c0 = OH.clean_sources([{"name": "Stove", "on_entity": "switch.stove", "own_room": True, "own_room_below_c": None}])
assert c0[0]["own_room"] is True and c0[0]["own_room_below_c"] is None
print("own room option ok")


# ---------------------------------------------------------------- in the coordinator
async def _run():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    await c.planner.async_replan()
    base = sum(r["q_set"] for r in c.planner.plan.steps)
    target = c.planner.plan.steps[0]["target"]
    stove = {"name": "Stove", "on_entity": "switch.stove", "kind": "fuel", "own_room": True}
    c.entry.options = {**c.entry.options, "heat_sources": [stove]}
    c.other_heat.learn({"stove": {"identified": True, "kw": 3.0, "kw_sd": 0.2, "on_hours": 50}})
    hass.states.set("switch.stove", "on")
    now = _t.time()
    assert c.other_heat.sample(now, 3.0) is None                          # a gap for the bias observer and the room filter
    assert c.other_heat.own_room == ["Stove"] and c.other_heat.kw == 3.0  # the sensor still shows its heat
    info = c.other_heat.info()["sources"][0]
    assert info["own_room_now"] and "own room" in info["note"]
    # the building mass holds
    c.t_mass = (now - 600, 20.0)
    assert c.planner.update_mass(24.0) == 20.0 and c.t_mass[1] == 20.0 and c.t_mass[0] >= now
    # the room at 24 °C from the stove: planned from the target, its heat not in the steps, the heat pump heats as without it
    hass.states.set("sensor.room", 24.0, {"unit_of_measurement": "°C"})
    c.room_filter.reset()
    # the stove goes off while the plan is worked out (minutes): the message is about what it was planned with
    run = c.planner.process.run
    def stove_off(*args, **more):
        c.other_heat.own_room = []
        return run(*args, **more)
    c.planner.process.run = stove_off
    await c.planner.async_replan()
    c.planner.process.run = run
    steps = c.planner.plan.steps
    assert all(r["q_other"] == 0.0 for r in steps), [r["q_other"] for r in steps[:4]]
    assert f"Stove heats only its own room: planned from {target:.1f} °C" in c.plan_message, c.plan_message
    own = sum(r["q_set"] for r in steps)
    assert own > 0.8 * base, (own, base)
    # above its threshold the stove counts as before: its heat in the steps and the warm room, the heat pump waits
    c.entry.options = {**c.entry.options, "heat_sources": [{**stove, "own_room_below_c": 0.0}]}
    assert c.other_heat.sample(_t.time(), 3.0) is not None and c.other_heat.own_room == []
    c.room_filter.reset()                                                # the same 24 °C room
    await c.planner.async_replan()
    assert c.planner.plan.steps[0]["q_other"] > 1.0 and "own room" not in c.plan_message
    counted = [r["q_set"] for r in c.planner.plan.steps]
    assert sum(counted[:8]) < 0.5 * sum(r["q_set"] for r in steps[:8]), (counted[:8], [r["q_set"] for r in steps[:8]])
    print("own room in the coordinator ok")

    # the fit: the hours it heated its own room and the fade-out after them are left out
    c.entry.options = {**c.entry.options, "heat_sources": [stove]}
    h0 = int(_t.time() // 3600 * 3600) - 20 * 3600
    c.other_heat.log.hours = {"stove": {h0 + k * 3600: ([3600.0, 3600.0, None] if 5 <= k < 8 else [0.0, 3600.0, None])
                                        for k in range(20)}}
    rows = [{"ts": float(h0 + k * 3600), "q": 2.0, "out": 3.0} for k in range(20)]
    note = await c.other_heat.rows(rows)
    gone = [k for k, r in enumerate(rows) if r["q"] is None]
    L = importlib.import_module("wpo.history.other_heat_live")
    last = 7 + 1 + OH.DECAY_H["fuel"] * L.OWN_ROOM_FADE                    # the last on-hour's end plus the fade-out
    assert gone == [k for k in range(20) if 5 <= k < last], gone
    assert all("other" not in rows[k] for k in gone)
    assert rows[4]["q"] == 2.0 and rows[19]["q"] == 2.0 and "heating only its own room left out" in note, note
    print("own room in the fit ok")

asyncio.run(_run())
