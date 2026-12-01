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
    # a minimum-load step: deeper (in pulses) while above the minimum, then the hold just below the outlet
    ("start burst, min load", minload, L(running=True, freq=45, outlet=25.0), (22, "stepping down to minimum load")),
    ("start burst, min load, pause", minload, L(running=True, freq=45, outlet=25.0, deep_ok=False), (24, "minimum load: step-down pause")),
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
    # from 2 Hz above the minimum (the reading alternates 18/19 at the minimum 18): step down
    ("20 Hz, min load", minload, L(running=True, freq=20, outlet=35.25), (33, "stepping down to minimum load")),
    ("19 Hz, min load", minload, L(running=True, freq=19, outlet=35.25), (34, "minimum load: just below")),
    ("above min, plan lower, pause", {"q_set": 3.0, "flow": 30.0}, L(running=True, freq=40, outlet=34.0, deep_ok=False), (33, "step-down pause")),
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
# jitter: outlet 32.5↔33 at the minimum load kept 31↔32 flipping; now the current target stays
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
assert T.water_target(nm, 2.0, L(running=True, freq=20, min_freq=19.0, outlet=35.0, current=33.0), s)[0] == 34   # at the minimum (19/20): hold
# seen 2026-12-01: minimum load at 24-25 Hz (minimum 19), outlet 32.25, target 31: the hold alone took 50 min
# to 22 Hz and stayed there. Now: 30 (2.25 K below) for at most 2 min, then 1 min at the hold, and again
ml19 = lambda **kw: L(**{**dict(running=True, freq=24, min_freq=19.0, outlet=32.25, current=31.0), **kw})
assert T.water_target(ml, 2.0, ml19(), s) == (30, "stepping down to minimum load")
assert T.water_target(ml, 2.0, ml19(freq=21), s)[0] == 30
assert T.water_target(ml, 2.0, ml19(freq=20), s)[0] == 31

# pulses: deep at most pulse_s, then rest_s at the hold, then deep again; a pulse ending early also rests
pu = T.Pulse()
seq, t = [], 0.0
while t <= 400:
    ok = pu.ok(t, s)
    v, r = T.water_target(ml, 2.0, ml19(deep_ok=ok), s)
    pu.update(t, r.startswith("stepping down"), s)
    seq.append((t, v))
    t += 10
deep = [t for t, v in seq if v == 30]
assert deep[0] == 0 and max(t for t in deep if t < 180) == 110 and min(t for t in deep if t > 110) == 180, deep
run = longest = 0                                  # never more than pulse_s in a row below the hold
for _, v in seq:
    run = run + 10 if v == 30 else 0
    longest = max(longest, run)
assert longest == 120, longest
pu = T.Pulse()
assert pu.update(0, True, s) == 120 and pu.ok(50, s)
assert pu.update(50, False, s) == 110 and not pu.ok(100, s) and pu.ok(110, s)          # ended early: rests 60 s
assert pu.update(115, False, s) is None
print("water target tests ok (hold gap checked for 1200 outlet values)")

# ---- control by frequency (steps above minimum load)
sf = T.TargetSettings(control="frequency")
st42 = {"q_set": 4.2, "flow": 34.0, "mode": "normal"}
F = lambda **kw: L(**{**dict(running=True, min_freq=19.0, outlet=31.75, current=31.0, hz_want=30.0, hz_cap=47.0), **kw})
v, r = T.water_target(st42, 2.7, F(freq=19.5), sf)
assert (v, r) == (34, "rising to 30 Hz"), (v, r)                       # 31.75 + 2 → 34 (whole degrees, half up)
v, r = T.water_target(st42, 2.7, F(freq=28.5, outlet=33.0, current=34.0), sf)
assert (v, r) == (34, "holding 30 Hz"), (v, r)                         # in the band: current kept (1 K from the outlet)
v, r = T.water_target(st42, 2.7, F(freq=30.0, outlet=34.75, current=33.0), sf)
assert (v, r) == (35, "holding 30 Hz"), (v, r)                         # outlet drifted > 1 K: follow it
v, r = T.water_target(st42, 2.7, F(freq=36.0, outlet=34.0, current=34.0), sf)
assert (v, r) == (31, "lowering to 30 Hz"), (v, r)                     # too high: the step-down pulse
v, r = T.water_target(st42, 2.7, F(freq=36.0, outlet=34.0, current=31.0, deep_ok=False), sf)
assert r.startswith("pause at the hold") and v == 33, (v, r)
v, r = T.water_target(st42, 2.7, F(freq=34.0, hz_want=45.0, hz_cap=35.0, outlet=36.0, current=36.0), sf)
assert (v, r) == (36, "holding 35 Hz"), (v, r)                         # at the cap: no pushing
v, r = T.water_target(st42, 2.7, F(freq=19.5, hz_want=12.0, outlet=32.0, current=32.0), sf)
assert r == "holding 19 Hz", (v, r)                                    # never below the minimum frequency
assert T.water_target(ml, 2.0, ml19(), sf) == (30, "stepping down to minimum load")   # minimum load: as before
assert T.water_target(st42, 2.7, F(freq=0, running=False), sf)[1].startswith("start")
assert T.water_target(st42, 2.7, F(freq=19.5), s)[1].startswith("planned flow")       # default: water temperature
assert "lowering to 30 Hz".startswith(T.DEEP_PREFIXES) and not "pause at the hold (lowering to 30 Hz)".startswith(T.DEEP_PREFIXES)

# one-minute mean: a reading alternating 20/21 averages to ~20.5, not flipping between the two
a = T.HzAvg(60)
for k in range(0, 300, 5):
    a.add(k, 20.0 if (k // 5) % 2 else 21.0)
assert abs(a.mean(300) - 20.5) < 0.1, a.mean(300)
a = T.HzAvg(60); a.add(0, 30.0); assert a.mean(500) == 30.0; a.add(500, 40.0); assert abs(a.mean(530) - 35.0) < 1e-9
# correction: 8 % more heat than modelled → about 1.08 after a few time constants; clamped
c = T.HzCorrection()
for k in range(0, 4 * 3600, 30):
    c.sample(k, 4.32, 4.0)
assert abs(c.value - 1.08) < 0.005, c.value
for k in range(4 * 3600, 30 * 3600, 30):
    c.sample(k, 9.0, 4.0)
assert 1.249 < c.value <= 1.25, c.value
assert abs(T.hz_for(4.2, 6.0, 0.1097, 0.0048) - 30.32) < 0.05 and abs(T.hz_for(4.2, 6.0, 0.1097, 0.0048, 1.08) - 28.08) < 0.05
print("frequency control tests ok")

# early start of a frequency change: half the ramp time before the step, at most 3 minutes
assert T.early_lead_s(19.0, 30.0) == 11 / 3.5 * 30          # up 11 Hz: ~94 s early
assert abs(T.early_lead_s(30.0, 19.0) - 11 / 2.7 * 30) < 1e-9  # down 11 Hz: ~122 s early
assert T.early_lead_s(19.0, 47.0) == 180.0 and T.early_lead_s(30.0, 31.5) == 0.0 and T.early_lead_s(None, 30) == 0.0
print("early start tests ok")

# start on the 1-minute mean (> 2 Hz off), stop on the 20-second mean (within 1 Hz)
v, r = T.water_target(st42, 2.7, F(freq=28.5, freq_short=28.5, outlet=33.0, current=33.0), sf)
assert r == "holding 30 Hz", r                                           # not moving: 1.5 Hz off is fine
v, r = T.water_target(st42, 2.7, F(freq=27.0, freq_short=28.5, outlet=33.0, current=35.0, moving="up"), sf)
assert r == "rising to 30 Hz" and v == 35, (v, r)                        # moving up: keeps going until within 1 Hz
v, r = T.water_target(st42, 2.7, F(freq=27.5, freq_short=29.2, outlet=33.25, current=35.0, moving="up"), sf)
assert r == "holding 30 Hz" and v == 33, (v, r)                          # 20-s mean within 1 Hz: hold at the outlet
v, r = T.water_target(st42, 2.7, F(freq=32.0, freq_short=31.5, outlet=34.0, current=31.0, moving="down"), sf)
assert r == "lowering to 30 Hz", r                                       # moving down: until within 1 Hz
v, r = T.water_target(st42, 2.7, F(freq=32.0, freq_short=31.5, outlet=34.0, current=33.0, moving="down", deep_ok=False), sf)
assert r.startswith("pause at the hold (lowering"), r                     # the pause keeps the move going
v, r = T.water_target(st42, 2.7, F(freq=31.5, freq_short=30.8, outlet=34.0, current=31.0, moving="down"), sf)
assert r == "holding 30 Hz" and v == 34, (v, r)
v, r = T.water_target(st42, 2.7, F(freq=33.0, freq_short=34.0, hz_cap=35.0, hz_want=45.0, outlet=36.0, current=38.0, moving="up"), sf)
assert r == "holding 35 Hz", r                                           # cap reached while moving: stop
print("start/stop tests ok")
