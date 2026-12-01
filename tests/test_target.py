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
D = lambda live, st=st42, s_=sf: T.decide(st, 2.7, live, s_)
d = D(F(freq=19.5))
assert (d.value, d.kind, d.level) == (36, "up", 4.0), d                 # 10.5 Hz to go: +4 K (31.75 + 4 → 36)
d = D(F(freq=25.0))
assert (d.value, d.kind, d.level) == (35, "up", 3.0), d                 # 5 Hz to go: +3 K
d = D(F(freq=27.5))
assert (d.value, d.level) == (34, 2.0), d                               # 2.5 Hz to go: +2 K
d = D(F(freq=34.0, hz_want=42.3, outlet=32.25))
assert (d.value, d.level) == (37, 5.0), d                               # 8.3 Hz to go above 30 Hz: 4+1 = +5 K (38 would be 5.75 above: 37)
d = D(F(freq=36.0, hz_want=45.0, outlet=34.0))
assert d.level == 5.0 and d.value == 39, d                              # 9 Hz above 30 Hz: 4+1, at most 5 K (and <= 5.5 above)
d = D(F(freq=36.0, hz_want=55.0, outlet=36.0, current=36.0), s_=T.TargetSettings(control="frequency", t_high=40.0))
assert d.value == 40, d                                                 # never above the maximum water temperature
# within a move: same push level → the target is kept even when the outlet moves (no retargeting)
d = D(F(freq=25.0, outlet=32.5, current=35.0, prev_kind="up", move_level=3.0))
assert (d.value, d.kind) == (35, "up"), d
d = D(F(freq=27.0, outlet=32.75, current=35.0, prev_kind="up", move_level=3.0))
assert (d.value, d.level) == (35, 2.0), d                               # closer: +2 K from the outlet (32.75 + 2 → 35)
# stop: projected 30 s ahead within 1 Hz (a fast climb stops earlier: it coasts on)
d = D(F(freq=28.0, freq_rate=3.0, outlet=33.0, current=35.0, prev_kind="up", move_level=2.0))
assert d.kind == "fhold" and d.value == 33, d                           # 28 + 1.5 = 29.5 >= 29: stop, hold at the outlet
d = D(F(freq=28.0, freq_rate=0.0, outlet=33.0, current=35.0, prev_kind="up", move_level=2.0))
assert d.kind == "up", d                                                 # not climbing: go on
# not moving: within 2 Hz → hold; the 30-s mean right after a stop cannot restart a move
d = D(F(freq=28.5, outlet=33.0, current=33.0))
assert (d.value, d.kind) == (33, "fhold"), d
d = D(F(freq=30.0, outlet=34.75, current=33.0))
assert (d.value, d.kind) == (35, "fhold"), d                            # outlet drifted > 1 K: follow it
# lowering: pulses 2 or 3 K below the outlet
d = D(F(freq=36.0, outlet=34.0, current=34.0))
assert (d.value, d.kind, d.level) == (31, "down", 3.0), d               # 6 Hz too high: -3 K
d = D(F(freq=33.0, outlet=34.25, current=34.0))
assert (d.value, d.level) == (32, 2.0), d                               # 3 Hz too high: -2 K (floor → 2.25 K)
d = D(F(freq=36.0, outlet=34.0, current=31.0, deep_ok=False, prev_kind="down", move_level=3.0))
assert d.kind == "pause" and d.value == 33, d                           # the pause keeps the move (kind pause)
d = D(F(freq=33.5, freq_rate=-2.0, outlet=34.0, current=33.0, prev_kind="pause", move_level=3.0))
assert d.kind == "down", d                                               # 33.5 - 1 = 32.5 > 31: lower on after the pause
d = D(F(freq=31.5, freq_rate=-2.0, outlet=34.0, current=31.0, prev_kind="down", move_level=2.0))
assert (d.kind, d.value) == ("fhold", 34), d                            # 31.5 - 1 = 30.5 <= 31: stop, hold at the outlet
# cap, minimum, start, minimum load, default mode
d = D(F(freq=34.0, hz_want=45.0, hz_cap=35.0, outlet=36.0, current=36.0))
assert (d.value, d.reason) == (36, "holding 35 Hz"), d                  # at the cap: no pushing
d = D(F(freq=19.5, hz_want=12.0, outlet=32.0, current=32.0))
assert d.reason == "holding 19 Hz", d                                   # never below the minimum frequency
assert T.water_target(ml, 2.0, ml19(), sf) == (30, "stepping down to minimum load")
assert D(F(freq=0, running=False)).kind == "start"
assert T.water_target(st42, 2.7, F(freq=19.5), s)[1].startswith("planned flow")   # default: water temperature
# minimum-load step-down: starts at min + 2 (30-s mean), goes on until about min + 1 (projected)
assert T.decide(ml, 2.0, ml19(freq=20.6), s).kind == "minhold"          # alternating 20/21: no start
assert T.decide(ml, 2.0, ml19(freq=21.0), s).kind == "stepdown"
assert T.decide(ml, 2.0, ml19(freq=20.4, prev_kind="stepdown"), s).kind == "stepdown"   # on until <= 20
assert T.decide(ml, 2.0, ml19(freq=20.4, freq_rate=-1.0, prev_kind="minpause", deep_ok=False), s).kind == "minhold"
# 30-s mean: a reading alternating 20/21 averages to ~20.5, not flipping between the two
a = T.HzAvg(30)
for k in range(0, 300, 5):
    a.add(k, 20.0 if (k // 5) % 2 else 21.0)
assert abs(a.mean(300) - 20.5) < 0.1, a.mean(300)
a = T.HzAvg(30); a.add(0, 30.0); assert a.mean(500) == 30.0; a.add(500, 40.0); assert abs(a.mean(515) - 35.0) < 1e-9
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


# move log: a rise 19.5 → 30 with push 4 → 3 → 2, stopping at 29.5, then 31 Hz within the minute: overshoot 1
m = T.MoveLog()
m.update(0, "up", 4.0, 19.5, 30.0); m.update(30, "up", 3.0, 24.0, 30.0); m.update(50, "up", 2.0, 27.0, 30.0)
m.update(70, "fhold", 0.0, 29.5, 30.0); m.update(100, "fhold", 0.0, 31.0, 30.0)
assert m.done == []                                                         # still watching the minute after
m.update(131, "fhold", 0.0, 30.5, 30.0)
r = m.done[-1]
assert (r["dir"], r["hz_start"], r["hz_end"], r["secs"], r["levels"], r["overshoot"]) == ("up", 19.5, 29.5, 70, [4.0, 3.0, 2.0], 1.0), r
m.update(200, "down", 3.0, 36.0, 30.0); m.update(320, "pause", 3.0, 33.0, 30.0); m.update(380, "down", 2.0, 32.0, 30.0)
m.update(420, "fhold", 0.0, 30.8, 30.0); m.update(490, "fhold", 0.0, 29.5, 30.0)
r = m.done[-1]
assert (r["dir"], r["levels"], r["overshoot"]) == ("down", [3.0, 2.0], 0.5), r   # one move through its pause
print("move log tests ok")
