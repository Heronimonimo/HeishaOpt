"""HeishaMon's readings gone for a moment (a dropped connection, a restart where the sources come in one by one): the live water
excess, the plan's start, must not jump to the bare outlet; unknown heat for longer: the reading, as before. Run:
python tests/test_water_dropout.py"""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_coordinator_smoke as T  # noqa: E402  (stand-in HA, the package as "wpo")

SOURCES = {"sensor.outlet": 32.7, "sensor.inlet": 28.9, "sensor.flow": 15.6, "sensor.hp_heat": 4140, "sensor.room": 20.8}
WATTS = {"unit_of_measurement": "W"}


def put(hass, eid, value):
    hass.states.set(eid, value, WATTS if eid == "sensor.hp_heat" else {"unit_of_measurement": "°C"})


def house():
    """A floor: what 4 kW needs from the water into the store makes the bare outlet read 4 K too high."""
    hass, c = T.setup(T.fc)
    c.settings.update(p_water_mass=1.0, p_water_resistance=0.6, p_emitter_u=0.25, p_emitter_n=1.2)
    for eid, value in SOURCES.items():
        put(hass, eid, value)
    c.live.water_x = c.live._water_ts = None
    return hass, c


async def dropout():
    """Every order in which one reading is still there, or back, while others are not."""
    hass, c = house()
    c.live.update_target()
    x0 = c.live.water_x
    assert x0 is not None and x0 < 32.7 - 20.8 - 3.0, x0
    orders = [list(SOURCES), list(SOURCES)[::-1], ["sensor.inlet", "sensor.hp_heat", "sensor.flow", "sensor.room", "sensor.outlet"]]
    for order in orders:
        for eid in order:
            hass.states.set(eid, "unavailable"); c.live.update_target()
            assert abs(c.live.water_x - x0) < 0.05, (order, eid, "gone", x0, c.live.water_x)
        for eid in order:
            put(hass, eid, SOURCES[eid]); c.live.update_target()
            assert abs(c.live.water_x - x0) < 0.05, (order, eid, "back", x0, c.live.water_x)
    print(f"dropout ok: {x0:.2f} K stays {c.live.water_x:.2f} K")


async def restart():
    """A stored value, 20 minutes old, and the outlet, flow and room in before the inlet and the heat."""
    for stored in (4.0, None):                         # None: a first start, or a stored value too old
        hass, c = house()
        for eid in ("sensor.inlet", "sensor.hp_heat"):
            hass.states.set(eid, "unavailable")
        if stored is not None:
            c.live.water_x, c.live._water_ts = stored, T.time.time() - 1200
        c.live.update_target()
        assert c.live.water_x == stored, (stored, c.live.water_x)
        put(hass, "sensor.inlet", SOURCES["sensor.inlet"]); c.live.update_target()
        x = c.live.water_x
        assert x is not None and x < 32.7 - 20.8 - 3.0, x
        assert stored is None or 4.0 < x < 6.0, x      # carried on over the 20 minutes with the heat now
        print(f"restart ok: stored {stored} -> {x:.2f} K")


async def long_gap():
    """Unknown heat for long (a boiler that heats unplanned): held for 10 minutes, then the reading. The heat back after a
    short gap: the value goes on over the gap with that heat."""
    _hass, c = house()
    track, t = c.live._track_water, 1_800_000_000.0
    args = (15.6, 32.7, 28.9, False, 20.8)
    track(t, 4.0, *args)
    x0 = c.live.water_x
    for minute in range(1, 10):
        track(t + 60 * minute, None, *args)
        assert c.live.water_x == x0, (minute, x0, c.live.water_x)
    track(t + 660, 4.0, *args)
    assert abs(c.live.water_x - x0) < 0.3, (x0, c.live.water_x)
    for minute in (12, 20, 22):                        # unknown again: a gap of its own
        track(t + 60 * minute, None, *args)
    x = c.live.water_x
    assert abs(x - (0.5 * (32.7 + 28.9) - 20.8)) < 1e-6, x
    track(t + 1380, None, None, None, None, False, 20.8)   # everything gone: it cools down by the model, as with the pump off
    assert c.live.water_x < x, c.live.water_x
    print("long gap ok")


for case in (dropout, restart, long_gap):
    asyncio.run(case())
