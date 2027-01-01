"""A source that drops out for a moment is unknown, not off: the compressor for a plan made just then, the three-way valve
during a hot-water run, the switch of a stove that heats only its own room. Run: python tests/test_source_dropout.py"""
import asyncio, importlib, os, sys
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_coordinator_smoke as T  # noqa: E402  (stand-in HA, the package as "wpo")

DT = sys.modules["homeassistant.util.dt"]
WATTS, DEG = {"unit_of_measurement": "W"}, {"unit_of_measurement": "°C"}


async def plan():
    """Without the frequency and the heat the plan starts from the compressor as it was; never read since the start: it
    isn't held off in the step that has begun."""
    for gone, seen in (((), True), (("sensor.freq", "sensor.hp_heat"), True), (("sensor.freq", "sensor.hp_heat"), False)):
        hass, c = T.setup(T.fc)
        c._started -= 90000                             # past the start-up
        got, run = {}, c.planner.process.run

        def spy(*a):
            got.update(on0=a[4], hold=a[9])
            return run(*a)
        c.planner.process.run = spy
        if seen:
            c.live.update_target()
            assert c.live._was_running
        for eid in gone:
            hass.states.set(eid, "unavailable")
        c.live.update_target()
        now, ha_now = T.time.time, DT.now
        ts = now() // 900 * 900 + 300
        try:                                            # 5 minutes into a quarter: the plan keeps the heat pump as it is
            T.time.time, DT.now = lambda: ts, lambda: datetime.fromtimestamp(ts, DT.get_default_time_zone())
            await c.planner.async_replan()
        finally:
            T.time.time, DT.now = now, ha_now
        assert c.planner.plan is not None and c.planner.plan.ok, c.plan_message
        assert got["on0"] is seen and got["hold"] is seen, (gone, seen, got)
    print("plan during a dropout ok")


def tank(valve, gap_s, stored=6.0):
    hass, c = T.setup(T.fc)
    c.settings.update(p_water_mass=1.0, p_water_resistance=0.6, p_emitter_u=0.25, p_emitter_n=1.2)
    for eid, value in {"sensor.outlet": 52.0, "sensor.inlet": 47.0, "sensor.flow": 14.0, "sensor.hp_heat": 4900,
                       "sensor.freq": 45}.items():
        hass.states.set(eid, value, WATTS if eid == "sensor.hp_heat" else DEG)
    hass.states.set("sensor.valve", valve)
    c.live.water_x, c.live._water_ts = stored, None if stored is None else T.time.time() - gap_s
    c.live.update_target()
    return hass, c


async def valve():
    """The valve in last after a restart in a hot-water run: the tank's heat and water are not the house's."""
    for gap in (5, 120, 600, 1800):
        right = tank("Tank", gap)[1].live.water_x
        for unknown in ("unknown", "unavailable"):
            hass, c = tank(unknown, gap)
            assert c.live.house_heat_power is None and c.live.water_x == 6.0, (c.live.house_heat_power, c.live.water_x)
            hass.states.set("sensor.valve", "Tank"); c.live.update_target()
            assert abs(c.live.water_x - right) < 0.05 and c.live.house_heat_power == 0.0, (gap, right, c.live.water_x)
    hass, c = tank("unknown", 0, None)
    assert c.live.water_x is None
    hass.states.set("sensor.valve", "Room"); c.live.update_target()
    assert c.live.house_heat_power > 4 and c.live.water_x is not None
    hass.states.set("sensor.valve", "unavailable"); c.live.update_target()
    c.live._valve_gone_ts -= 3600                       # gone for good: on the house, as without a valve
    c.live.update_target()
    assert c.live.house_heat_power > 4
    print("valve ok")


async def stove():
    """The stove burns and its switch drops out: still on for an hour, then not known."""
    first = {}
    for state in ("on", "unavailable"):
        hass, c = T.setup(T.fc)
        c.entry.options = {**(c.entry.options or {}), "heat_sources": [
            {"name": "stove", "on_entity": "switch.stove", "kind": "fuel", "own_room": True}]}
        hass.states.set("switch.stove", "on"); hass.states.set("sensor.room", 24.0, DEG)
        c.t_mass = (T.time.time(), 21.3)
        c._started -= 90000
        c.live.update_target()
        hass.states.set("switch.stove", state); c.live.update_target()
        assert c.other_heat.own_room == ["stove"], (state, c.other_heat.own_room)
        await c.planner.async_replan()
        first[state] = [s["q_set"] for s in c.planner.plan.steps[:48]]
    assert abs(sum(first["on"]) - sum(first["unavailable"])) < 0.5, first
    now = T.time.time()
    c.other_heat.sample(now + 3500, 5.0)
    assert c.other_heat.own_room == ["stove"]
    c.other_heat.sample(now + 3700, 5.0)
    assert c.other_heat.own_room == []
    print("stove ok")


async def defrost():
    """A defrost takes heat out of the heating water, and its frequency isn't held at the heating limit."""
    hass, c = tank("Room", 5, 9.0)
    for eid, value in {"sensor.room": 20.8, "sensor.outlet": 31.0, "sensor.inlet": 28.0, "sensor.hp_heat": 3000}.items():
        hass.states.set(eid, value, WATTS if eid == "sensor.hp_heat" else DEG)
    now = T.time.time
    t0 = now()
    try:
        T.time.time = lambda: t0
        c.live.water_x, c.live._water_ts = 9.0, t0
        c.live.update_target()
        for eid, value in {"switch.defrost_routine": "on", "sensor.outlet": 20.0, "sensor.inlet": 25.0, "sensor.flow": 20.0,
                           "sensor.freq": 110}.items():
            hass.states.set(eid, value, DEG)
        before, seen = c.live.water_x, []
        for k in range(1, 41):                          # 5 minutes at 7 kW: 0.58 kWh out of 1.0 kWh/K, and the radiators
            T.time.time = lambda: t0 + 7.5 * k
            c.live.update_target()
            seen.append(c.steer.fest.x)
        assert c.live.heat_power < -6.5, c.live.heat_power
        p, lost = c.local_fit.params(), before - c.live.water_x
        plain = before - importlib.import_module("wpo.models.house_model").water_step(p, before, 0.0, 300 / 3600)[0]
        assert 0.5 < (lost - plain) * p.water_mass < 0.65, (before, c.live.water_x, plain)
        assert min(seen[-20:]) > 105, seen[-6:]
    finally:
        T.time.time = now
    print("defrost ok")


def run_of(c, hass, t0, script):
    """The heating run after the readings of script: (seconds, {source: value}) one after the other."""
    for at, values in script:
        for eid, value in values.items():
            hass.states.set(eid, value, WATTS if eid == "sensor.hp_heat" else DEG)
        T.time.time = lambda: t0 + at
        c.live.update_target()
    return c.live.heating.start, c.live.heating.stop


async def run():
    """One heating run (#183): not ended by readings that come back one by one, nor by the compressor standing still in a
    defrost; ended by a real stop, also right after a defrost."""
    on, off = {"sensor.freq": 60, "sensor.hp_heat": 3000}, {"sensor.freq": 0, "sensor.hp_heat": 0}
    gone = {"sensor.freq": "unavailable", "sensor.hp_heat": "unavailable"}
    frost, clear = {"switch.defrost_routine": "on"}, {"switch.defrost_routine": "off"}
    now = T.time.time
    t0 = now()
    cases = {"back one by one": ([(3600, gone), (3650, {"sensor.hp_heat": 0}), (3655, on)], True),
             "no frequency for long": ([(3600, gone), (3650, {"sensor.hp_heat": 0}), (3600 + 900, {})], False),
             "a pause in a defrost": ([(3600, frost), (3680, off), (3740, on), (4200, {**frost, **off}), (4230, on),
                                       (4240, clear)], True),
             "off after a defrost": ([(3600, frost), (3680, off), (4200, clear)], False),
             "a defrost that never ends": ([(3600, {**frost, **off}), (3600 + 1500, {})], False),
             "a stop": ([(3600, off)], False)}
    try:
        for name, (script, goes_on) in cases.items():
            T.time.time = lambda: t0
            hass, c = tank("Room", 5, 6.0)
            start = run_of(c, hass, t0, [(0, {**clear, **on}), (3590, {})])[0]
            assert start is not None, name
            got, stop = run_of(c, hass, t0, script)
            assert (got == start and stop is None) if goes_on else (got is None and stop is not None), (name, got, stop)
            if name == "a pause in a defrost":              # a plan made in the pause: heating, and for how long
                run_of(c, hass, t0, [(5000, {**frost, **off})])
                assert c.live._was_running is False and c.live.in_run(False) is True
                c._started = t0 - 90000
                blocks, is_on = c.planner._run_steps([T.types.SimpleNamespace(ts=t0 + 5400),
                                                      T.types.SimpleNamespace(ts=t0 + 6300)], True)
                assert is_on is True and blocks == 6, (blocks, is_on)
    finally:
        T.time.time = now
    print("one run ok")


async def main():
    await plan()
    await valve()
    await stove()
    await defrost()
    await run()


asyncio.run(main())
