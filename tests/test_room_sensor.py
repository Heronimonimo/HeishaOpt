"""The room sensor's quality check (history/room_sensor.py): whole and half degrees and an hourly sensor that skips values
are reported, good sensors are not, also in a steady room; the repair issues set and cleared."""
import asyncio, importlib, math, os, random, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T  # noqa: E402  (stand-in HA, the package as "wpo")
R = importlib.import_module("wpo.history.room_sensor")
MH = importlib.import_module("wpo.history.measured_history")
T0, DAY = 1_800_000_000.0, 86400


def sensor(step, every_s, swing=0.5, noise=0.0, days=3, on_change=True, seed=1):
    """State changes of a sensor with this resolution read every every_s seconds in a room with a daily swing."""
    rnd, out, last = random.Random(seed), [], None
    for i in range(int(days * DAY / every_s)):
        t = i * every_s
        v = 20.8 + swing * math.sin(2 * math.pi * t / DAY) + 0.15 * math.sin(2 * math.pi * t / 7000) + rnd.gauss(0, noise)
        v = f"{round(v / step) * step:.2f}"
        if v != last or not on_change:
            out.append((T0 + t, v))
        last = v
    return out


verdict = lambda s: R.check(s)["verdict"]
assert verdict(sensor(0.1, 60)) == "ok" and verdict(sensor(0.1, 300, noise=0.05)) == "ok"
assert verdict(sensor(0.01, 60)) == "ok" and verdict(sensor(0.1, 900)) == "ok"          # a quarter of an hour is enough
assert verdict(sensor(0.1, 60, on_change=False)) == "ok"                                  # repeated values are no changes
got = R.check(sensor(1.0, 60, noise=0.3))                                                 # whole degrees, jumping (rube)
assert got["verdict"] == "coarse" and got["step"] == 1.0, got
assert verdict(sensor(0.5, 60, swing=0.8)) == "coarse"
got = R.check(sensor(0.1, 3600))                                                          # one reading an hour
assert got["verdict"] == "slow" and got["minutes"] == 60, got
assert verdict(sensor(0.01, 3600)) == "slow"
steady = [(T0 + 7200 * i, f"{20.5 + 0.1 * abs(i % 10 - 5):.1f}") for i in range(36)]     # good, 0.1 °C every 2 hours
assert verdict(steady) == "ok", R.check(steady)
assert verdict([]) is None and verdict([(T0, "20.0"), (T0 + 60, "21.0")]) is None          # too few changes to tell
gap = [(T0 + 60 * i, "20.1" if i % 2 else "unavailable") for i in range(100)]
assert verdict(gap) is None, R.check(gap)                                                  # a jump over a gap is no step
print("room sensor check ok")

ir = sys.modules["homeassistant.helpers.issue_registry"]
hist = []


async def states(hass, eid, a, b):
    return list(hist)
_was, MH.fetch_states = MH.fetch_states, states
try:
    co = types.SimpleNamespace(hass=object(), sources={"room": "sensor.thermostat"})
    run = lambda: asyncio.run(R.async_check(co))
    n = len(ir.ISSUES)
    hist[:] = sensor(1.0, 60, noise=0.3)
    run()
    assert len(ir.ISSUES) == n + 1 and ir.ISSUES[-1][1] == R.COARSE, ir.ISSUES[n:]
    ph = ir.ISSUES[-1][2]["translation_placeholders"]
    assert ph["sensor"] == "sensor.thermostat" and ph["step"] == "1", ph
    hist[:] = []                                       # nothing to tell from: the notice stays
    d = len(ir.DELETED)
    run()
    assert len(ir.DELETED) == d and len(ir.ISSUES) == n + 1
    hist[:] = sensor(0.1, 3600)                        # another sensor: the one gone, the other shown
    run()
    assert ir.ISSUES[-1][1] == R.SLOW and ("wp_optimizer", R.COARSE) in ir.DELETED[d:], (ir.ISSUES[n:], ir.DELETED[d:])
    hist[:] = sensor(0.1, 60)
    run()
    assert {x[1] for x in ir.DELETED[-2:]} == {R.COARSE, R.SLOW} and len(ir.ISSUES) == n + 2
    co.sources = {}
    assert run() is None
finally:
    MH.fetch_states = _was
print("room sensor issues ok")
