"""The Water correction (models/water_correction.py) and the emitters' exponent in the joint fit: learned from hours whose water is
warmer than the model says, bounded, kept over a restart, and in the plan's flow. Run: python tests/test_water_correction.py"""
import asyncio, importlib, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_coordinator_smoke as T  # noqa: E402  (stand-in HA, the package as "wpo")
import numpy as np
M = importlib.import_module("wpo.models.house_model"); W = importlib.import_module("wpo.models.water_correction")
AP = importlib.import_module("wpo.plan.array_physics"); SP = importlib.import_module("wpo.plan.step_physics")

p = M.Params(emitter_u=0.2, emitter_n=1.3, water_mass=0.25, water_resistance=0.5)


def hours(shift, n=72, p=p, first=1000):
    """n hours, off every sixth, with water that reads shift K above the model's while heating."""
    x, out = M.water_steady(p, 3.0), []
    for h in range(n):
        q = 0.0 if h % 6 == 5 else 3.0 + h % 3
        end = M.water_step(p, x, q, 1.0)[0]
        out.append((first + h, q, 0.5 * (x + end) + (0.5 * q + shift if q else 0.0)))
        x = end
    return out


assert abs(W.correction(hours(0.0), p)) < 0.1
for shift in (1.2, -1.2):                              # most of it: an error is averaged with ZERO_H hours without one
    got = W.correction(hours(shift), p)
    assert 0.6 < got / shift < 1.0, (shift, got)
assert W.correction(hours(9.0), p) == W.MAX_K and W.correction(hours(-9.0), p) == -W.MAX_K
assert 0 < W.correction(hours(1.2, 8), p) < 0.7 * W.correction(hours(1.2), p)                  # little data: in part
assert W.correction([], p) == 0.0 and W.correction(hours(1.2), M.Params(emitter_u=0.0)) == 0.0
assert abs(W.correction([h if k % 9 else (h[0], h[1], None) for k, h in enumerate(hours(1.2))], p) - 1.0) < 0.25   # a tank run
shifted = M.Params(**{**p.as_dict(), "water_shift": 1.0})
assert W.correction(hours(1.2), shifted) == W.correction(hours(1.2), p), "a correction in use must not correct itself"

# live: the hours are made from the readings
c, t0 = W.WaterCorrection(), 3600.0 * 1000
for h, q, water in hours(1.2):
    for k in range(60):
        c.sample(3600.0 * h + 60 * k, q, water, p)
assert len(c.hours) == 71 and abs(c.value - W.correction(hours(1.2, 71), p)) < 0.1, (len(c.hours), c.value)
n = len(c.hours)
c.sample(3600.0 * 1080, 3.0, 9.0, p); c.sample(3600.0 * 1081 + 30, 3.0, 9.0, p)                 # a gap: no hour from it
assert len(c.hours) <= n + 1
d = W.WaterCorrection(); d.load(c.to_dict(), 3600.0 * 1082)
assert d.hours == c.hours and d.value == c.value
d.load(c.to_dict(), 3600.0 * 5000); assert not d.hours and d.value == 0.0                        # too old
for bad in (None, {}, {"value": "x", "hours": []}, {"value": 1, "hours": [[1]]}):
    e = W.WaterCorrection(); e.load(bad, 0.0); assert e.value == 0.0 and not e.hours

# the plan's water: the same in all three forms, only while heating
for dts in (None, [[2.0, 3.0], [6.0, 5.0]]):
    a = M.Params(**{**p.as_dict(), "loop_dt": dts}); b = M.Params(**{**a.as_dict(), "water_shift": 0.8})
    qs = np.array([0.0, 0.5, 2.0, 4.0, 9.0])
    assert np.allclose(AP.rise_np(b)(qs), [SP.rise_function(b)(q) for q in qs]) and np.allclose(AP.rise_np(b)(qs), [M.water_rise(b, q) for q in qs])
    assert np.allclose([M.flow_for(b, q, 20.0) - M.flow_for(a, q, 20.0) for q in qs], [0, .8, .8, .8, .8])
    assert abs(M.water_reading(a, 35.0, 31.0, 4.0) - M.water_reading(b, 35.0, 31.0, 4.0) - 0.8) < 1e-9
    assert M.water_reading(a, 35.0, 31.0, 0.0) == M.water_reading(b, 35.0, 31.0, 0.0)


async def main():
    _hass, c = T.setup(T.fc)
    c.settings.update(p_emitter_u=0.25, p_emitter_n=1.2)
    c.live.update_target()
    await c.planner.async_replan()
    before = [s["flow"] for s in c.planner.plan.steps if s["q"] > 0]
    c.water_correction_live.value = 1.5
    assert c.local_fit.params().water_shift == 1.5
    await c.planner.async_replan()
    after = [s["flow"] for s in c.planner.plan.steps if s["q"] > 0]
    assert before and after and max(after) > max(before), (max(before), max(after))
    _h, c2 = T.setup(T.fc)                             # over a restart
    c2._store.data = {"water_correction": {"value": 0.7, "hours": [[int(T.time.time() // 3600) - 1, 3.0, 9.0]]}}
    await c2.async_load()
    assert c2.water_correction_live.value == 0.7
    return max(before), max(after)

print("water correction ok: highest outlet %.1f -> %.1f °C" % asyncio.run(main()))
