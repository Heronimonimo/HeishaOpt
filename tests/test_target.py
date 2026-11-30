"""Direct water target with soft start: a simulated start-up sequence."""
import importlib, os, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
T = importlib.import_module("wpo.target")
s = T.TargetSettings()
step = {"q_set": 3.0, "flow": 30.0}
minload = {"q_set": 2.1, "flow": 26.0}
off = {"q_set": 0.0, "flow": None}
L = lambda **kw: T.Live(**{**dict(outlet=24.0, running=False, freq=0, min_freq=18.0, minutes_since_start=None,
                                  soft_done_at_min=None, defrost=False), **kw})

cases = [
    ("planned off", off, L(), (20, "planned off")),
    ("start", step, L(), (29, "start")),
    ("soft start, high Hz", step, L(running=True, freq=45, minutes_since_start=3, outlet=25.0), (24, "soft start")),
    ("min load", minload, L(running=True, freq=18, minutes_since_start=40, soft_done_at_min=8, outlet=26.0), (25, "minimum load")),
    ("ramping", step, L(running=True, freq=19, minutes_since_start=12, soft_done_at_min=8, outlet=26.0), (27, "ramping")),
    ("reached plan", step, L(running=True, freq=25, minutes_since_start=40, soft_done_at_min=8, outlet=29.5), (30, "planned flow")),
    ("defrost", step, L(running=True, freq=40, defrost=True), (None, "defrost")),
    # above the minimum frequency at normal load: straight to the planned flow, no ramp
    ("above min, plan higher", {"q_set": 4.0, "flow": 33.0}, L(running=True, freq=40, minutes_since_start=20, soft_done_at_min=8, outlet=30.0), (33, "planned flow")),
    # stepping down above the minimum frequency: at most 3 K below the outlet, the heat pump follows
    ("above min, plan lower", {"q_set": 3.0, "flow": 30.0}, L(running=True, freq=40, minutes_since_start=60, soft_done_at_min=8, outlet=34.0), (31, "stepping down to planned flow")),
    ("above min, plan a bit lower", {"q_set": 3.0, "flow": 32.4}, L(running=True, freq=40, minutes_since_start=60, soft_done_at_min=8, outlet=34.0), (32, "stepping down to planned flow")),
    ("min load from 34 Hz", minload, L(running=True, freq=34, minutes_since_start=60, soft_done_at_min=8, outlet=35.25), (33, "stepping down to minimum load")),
    # at the minimum frequency: the hold again (< 2 K, else it stops)
    ("min load at minimum", minload, L(running=True, freq=19, minutes_since_start=60, soft_done_at_min=8, outlet=33.0), (32, "minimum load")),
]
for name, st, live, (want, why) in cases:
    v, r = T.water_target(st, 2.0, live, s)
    print(f"{name:22s} → {v} ({r})")
    assert v == want and r.startswith(why), (name, v, r)

# soft start ends when the frequency is back near the minimum, or after the timeout
assert not T.soft_start_finished(L(running=True, freq=45, minutes_since_start=5), s)
assert T.soft_start_finished(L(running=True, freq=19.5, minutes_since_start=6), s)
assert T.soft_start_finished(L(running=True, freq=45, minutes_since_start=31), s)
assert T.planned_target(minload, 2.0, s) == 25 and T.planned_target(step, 2.0, s) == 30 and T.planned_target(off, 2.0, s) == 20
# hold target: always below the outlet and never 2 K or more below it (the compressor would stop)
for sb in (0.5, 1.0, 1.5, 1.9):
    for i in range(0, 300):
        o = 22 + i / 37.0
        h = T._hold(o, T.TargetSettings(soft_below=sb))
        assert 0 < o - h < 2, (sb, o, h)
print("water target tests ok (hold gap checked for 1200 outlet values)")
