"""0.28: the electricity per compressor frequency and high pressure (powermodel.py) for Power limit now: the fit on
steady 5-minute periods, its guards, and the coordinator using it (with the pressure now) instead of the plan model."""
import importlib, os, random, sys, asyncio, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
PMOD = importlib.import_module("wpo.powermodel")
LV = importlib.import_module("wpo.live")

rnd = random.Random(7)
rows = []
for k in range(600):                                             # 50 h of steady 5-minute periods, 19-48 Hz, 1.6-3.4 MPa
    f = rnd.uniform(19, 48); p = 1600 + (f - 19) * 40 + rnd.uniform(-150, 150)
    pel = -0.035 + f * (0.0064 + 0.0116 * p / 1000) + rnd.gauss(0, 0.015)
    rows.append({"f": f, "fmin": f - 1, "fmax": f + 1, "pel": pel, "hp_p": p, "dhw": 0.0})
m = PMOD.fit_power_model(rows)
assert m and abs(m["a"] + 0.035) < 0.02 and abs(m["b"] - 0.0064) < 0.001 and abs(m["c"] - 0.0116) < 0.0005, m
assert m["rmse_w"] <= 20 and m["n"] == 600, m
assert abs(PMOD.power_at(m, 30, 2200) - (m["a"] + 30 * (m["b"] + m["c"] * 2.2))) < 1e-12
# guards: unsteady, hot water, stopped, no pressure, too few, too narrow
bad = [{**r, "fmax": r["fmin"] + 5} for r in rows]
assert PMOD.fit_power_model(bad) is None                        # unsteady
assert PMOD.fit_power_model([{**r, "dhw": 2.0} for r in rows]) is None
assert PMOD.fit_power_model([{**r, "hp_p": None} for r in rows]) is None
assert PMOD.fit_power_model(rows[:100]) is None
narrow = [{**r, "f": 20 + (i % 3), "fmin": 19.5, "fmax": 22.5} for i, r in enumerate(rows)]
assert PMOD.fit_power_model(narrow) is None
print("power model fit ok", m)


async def _coord():
    saved = dict(T.src)
    T.src.update(high_pressure="sensor.hp_pressure")
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    await c.async_replan()
    st = c.step_at(_t.time())
    plan_route = c._elec_of_hz(st)(30.0)
    c.power_model = m
    hass.states.set("sensor.hp_pressure", 2200)
    assert c._elec_of_hz(st)(30.0) == plan_route                  # not running: the standstill pressure says nothing
    el = c._elec_of_hz(st, 30.0)                                   # running at 30 Hz
    assert abs(el(30.0) - PMOD.power_at(m, 30.0, 2200)) < 1e-12
    # another frequency at the pressure it would bring (+7.3 kPa/Hz), not the one now (8 Dec: the limit moved against
    # the compressor and widened every step)
    assert abs(el(40.0) - PMOD.power_at(m, 40.0, 2200 + 10 * LV.PRESSURE_PER_HZ_KPA)) < 1e-12
    hz_a = c.plimit.hz_limit(1200, 19, 70, c._elec_of_hz(st, 33.0))
    hass.states.set("sensor.hp_pressure", 2200 + 11 * LV.PRESSURE_PER_HZ_KPA)          # 11 Hz higher, its pressure with it
    hz_b = c.plimit.hz_limit(1200, 19, 70, c._elec_of_hz(st, 44.0))
    assert abs(hz_a - hz_b) < 0.05, (hz_a, hz_b)                   # the same limit from either side
    hass.states.set("sensor.hp_pressure", "unavailable")          # no reading now: the plan model
    assert c._elec_of_hz(st)(30.0) == plan_route
    T.src.clear(); T.src.update(saved)
    print("power model in the coordinator ok")

asyncio.run(_coord())
