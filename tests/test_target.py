"""Direct water target with soft start: a simulated start-up sequence."""
import importlib, os, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
T = importlib.import_module("wpo.target")
s = T.TargetSettings()
step = {"q_set": 3.0, "flow": 30.0}
minload = {"q_set": 2.1, "flow": 26.0}
off = {"q_set": 0.0, "flow": None}
L = lambda **kw: T.Live(**{**dict(outlet=24.0, running=False, freq=0, min_freq=18.0, defrost=False), **kw})

cases = [
    ("planned off", off, L(), (20, "planned off")),
    ("start", step, L(), (29, "start")),
    # a normal step: no soft start, straight to the planned flow (also after a start or a defrost)
    ("start burst, normal step", step, L(running=True, freq=45, outlet=25.0), (30, "planned flow")),
    ("after defrost, normal step", {"q_set": 5.5, "flow": 39.0}, L(running=True, freq=31, outlet=36.25), (39, "planned flow")),
    # a minimum-load step: hold just below the outlet (the soft start), deeper while above the minimum
    ("start burst, min load", minload, L(running=True, freq=45, outlet=25.0), (24, "minimum load")),
    ("min load", minload, L(running=True, freq=18, outlet=26.0), (25, "minimum load")),
    ("min load from 34 Hz", minload, L(running=True, freq=34, outlet=35.25), (33, "stepping down to minimum load")),
    ("min load at minimum", minload, L(running=True, freq=19, outlet=33.0), (32, "minimum load")),
    ("reached plan", step, L(running=True, freq=25, outlet=29.5), (30, "planned flow")),
    ("defrost", step, L(running=True, freq=40, defrost=True), (None, "defrost")),
    ("above min, plan higher", {"q_set": 4.0, "flow": 33.0}, L(running=True, freq=40, outlet=30.0), (33, "planned flow")),
    # stepping down above the minimum frequency: at most 3 K below the outlet, the heat pump follows
    ("above min, plan lower", {"q_set": 3.0, "flow": 30.0}, L(running=True, freq=40, outlet=34.0), (31, "stepping down to planned flow")),
    ("above min, plan a bit lower", {"q_set": 3.0, "flow": 32.4}, L(running=True, freq=40, outlet=34.0), (32, "stepping down to planned flow")),
    # at the minimum frequency a lower plan: not more than the hold below the outlet (else it stops)
    # just above the minimum (22 Hz, min 18 + 5): no deeper step, the hold (30 Nov 06:50 stop)
    ("near min, min load", minload, L(running=True, freq=22, outlet=35.25), (34, "minimum load")),
    ("at min, plan lower", {"q_set": 3.0, "flow": 30.0}, L(running=True, freq=19, outlet=34.0), (33, "at minimum frequency")),
]
for name, st, live, (want, why) in cases:
    v, r = T.water_target(st, 2.0, live, s)
    print(f"{name:22s} → {v} ({r})")
    assert v == want and r.startswith(why), (name, v, r)

assert T.planned_target(minload, 2.0, s) == 25 and T.planned_target(step, 2.0, s) == 30 and T.planned_target(off, 2.0, s) == 20
# hold target: always below the outlet and never 2 K or more below it (the compressor would stop)
for sb in (0.5, 1.0, 1.5, 1.9):
    for i in range(0, 300):
        o = 22 + i / 37.0
        h = T._hold(o, T.TargetSettings(soft_below=sb))
        assert 0 < o - h < 2, (sb, o, h)
# jitter (30 Nov): outlet 32.5↔33 at the minimum load kept 31↔32 flipping; now the current target stays
ml = {"q_set": 2.1, "flow": 26.0, "mode": "low"}
seq = [T.water_target(ml, 2.0, L(running=True, freq=19, min_freq=19.0, outlet=o, current=32.0), s)[0] for o in (33.0, 32.5, 33.0, 32.5, 33.25)]
assert seq == [32] * 5, seq
assert T.water_target(ml, 2.0, L(running=True, freq=19, min_freq=19.0, outlet=32.0, current=32.0), s)[0] == 31   # not below the outlet
assert T.water_target(ml, 2.0, L(running=True, freq=19, min_freq=19.0, outlet=34.0, current=32.0), s)[0] == 33   # 2 K: too far below
assert T.water_target(ml, 2.0, L(running=True, freq=19, min_freq=19.0, outlet=33.0, current=None), s)[0] == 32
# frequency 24↔25 (minimum 19) while stepping down to a planned 33 at outlet 35: stays at 33
nm = {"q_set": 3.6, "flow": 33.0, "mode": "normal"}
seq = [T.water_target(nm, 2.0, L(running=True, freq=f, min_freq=19.0, outlet=35.0, current=c), s)[0] for f, c in ((25, 34.0), (24, 33.0), (25, 33.0), (24, 33.0))]
assert seq == [33, 33, 33, 33], seq
assert T.water_target(nm, 2.0, L(running=True, freq=23, min_freq=19.0, outlet=35.0, current=33.0), s)[0] == 34   # near the minimum: hold
print("water target tests ok (hold gap checked for 1200 outlet values)")
