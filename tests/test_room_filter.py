"""Room filter: the plan starts from the heat stored in the house, not from a jittery air reading."""
import importlib, os, random, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
M = importlib.import_module("wpo.models.house_model")
OB = importlib.import_module("wpo.models.observer")

p = M.Params(heat_loss=0.219, thermal_mass=35.7, internal_heat_gain=1.12, sun_heat_gain=0.0, sun_heat_gain_slow=0.0)


def run(gain, jitter, step_heat=None, seed=1):
    """6 h of replans every 15 min; heat every 5 s. Returns (estimate − truth) per replan."""
    random.seed(seed)
    f, truth, ts, err = OB.RoomFilter(), 21.0, 0.0, []
    for k in range(24):
        q = step_heat(k) if step_heat else 2.8
        for _ in range(180):
            f.sample(ts, q, 6.0)
            truth = M.room_step(p, truth, q, 6.0, 0.0, 0.0, 5 / 3600)
            ts += 5
        reading = truth + random.gauss(0, jitter)
        err.append(f.update(p, ts, reading, 0.0, 0.0, gain) - truth)
    return err


sd = lambda e: (sum(x * x for x in e) / len(e)) ** 0.5
raw, filt = run(1.0, 0.03), run(0.25, 0.03)
print(f"jitter 0.03 K: raw error {sd(raw[4:]):.3f} K, filtered {sd(filt[4:]):.3f} K")
assert sd(filt[4:]) < 0.6 * sd(raw[4:])                       # the jitter is mostly gone
# a real change (the heat doubles for 3 h) comes through without lag: the model predicts it
real = run(0.25, 0.0, step_heat=lambda k: 5.6 if 8 <= k < 20 else 2.8)
assert max(abs(e) for e in real) < 1e-3, real                 # (5-s truth vs a 15-min model step)
# the first plan and after a gap: the reading itself
f = OB.RoomFilter(); f.sample(0, 2.8, 6.0)
assert f.update(p, 0, 21.3, 0, 0, 0.25) == 21.3
f.sample(3 * 3600, 2.8, 6.0); assert f.update(p, 3 * 3600, 20.9, 0, 0, 0.25) == 20.9
print("room filter tests ok")
