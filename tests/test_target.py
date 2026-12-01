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

# ---- control by frequency (model-based; the closed loop is tested in test_freqctl.py)
FC = importlib.import_module("wpo.freqctl")
sf = T.TargetSettings(control="frequency")
st42 = {"q_set": 4.2, "flow": 34.0, "mode": "normal"}
F = lambda **kw: L(**{**dict(running=True, min_freq=19.0, outlet=31.75, current=31.0, hz_want=30.0, hz_cap=47.0,
                             model=FC.Model()), **kw})
D = lambda live, st=st42, s_=sf: T.decide(st, 2.7, live, s_)
d = D(F(freq=19.5))
assert d.kind == "up" and d.value - 31.75 > 1.0 and "~" in d.reason, d          # a push beyond the dead band
assert FC.time_to(FC.Model(), 19.5, 30.0, d.value, 31.75) <= 60, d              # ... that gets there in about a minute
assert D(F(freq=27.5)).value < d.value                                            # closer: a weaker push
d = D(F(freq=36.0, hz_want=55.0, outlet=36.0, current=36.0), s_=T.TargetSettings(control="frequency", t_high=40.0))
assert d.value <= 40, d                                                           # never above the maximum water temperature
# within a move: the sent target is kept (the heat pump reports it back late), until the stop
d = D(F(freq=24.0, outlet=32.0, current=31.0, sent=36.0, prev_kind="up"))
assert (d.value, d.kind) == (36, "up"), d
d = D(F(freq=29.6, outlet=32.5, current=36.0, sent=36.0, prev_kind="up"))
assert d.kind == "fhold" and -1.0 <= d.value - 32.5 <= 0.5, d                   # reached: inside the dead band
# not moving: within 2 Hz → hold; after a minute holding, more than 1.2 Hz off → fine-tune
assert D(F(freq=28.5, outlet=33.0, current=33.0, prev_kind="fhold", kind_age=10)).kind == "fhold"
assert D(F(freq=28.5, outlet=33.0, current=33.0, prev_kind="fhold", kind_age=70)).kind == "up"
d = D(F(freq=30.0, outlet=34.75, current=33.0, prev_kind="fhold"))
assert (d.value, d.kind) == (35, "fhold"), d                                    # outlet drifted > 1 K: follow it
# lowering: below the dead band, in pulses
d = D(F(freq=36.0, outlet=34.0, current=34.0))
assert d.kind == "down" and 34.0 - d.value >= 1.5 and 34.0 - d.value <= sf.down_max, d
d = D(F(freq=36.0, outlet=34.0, current=31.0, sent=31.0, deep_ok=False, prev_kind="down"))
assert d.kind == "pause" and d.value >= 33, d                                  # the pause keeps the move
d = D(F(freq=30.2, outlet=34.0, current=31.0, sent=31.0, prev_kind="down"))
assert d.kind == "fhold", d                                                       # reached: stop
# cap, minimum, start, minimum load, default mode
d = D(F(freq=34.6, hz_want=45.0, hz_cap=35.0, outlet=36.0, current=36.0))
assert d.kind == "fhold" and d.reason == "holding 35 Hz", d                      # at the cap: no pushing
assert D(F(freq=19.5, hz_want=12.0, outlet=32.0, current=32.0)).reason == "holding 19 Hz"
assert D(F(freq=0, running=False)).kind == "start"
d = T.decide(ml, 2.0, F(freq=40.0, outlet=35.0, current=35.0, hz_want=None), sf)
assert d.kind == "down" and "minimum" in d.reason, d                              # minimum load: lower to the minimum
assert T.decide(ml, 2.0, F(freq=19.6, outlet=33.0, current=31.0, hz_want=None), sf).kind == "minhold"
assert T.water_target(st42, 2.7, F(freq=19.5), s)[1].startswith("planned flow")   # default: water temperature
# minimum-load step-down in water temperature mode: starts at min + 2, goes on until about min + 1
assert T.decide(ml, 2.0, ml19(freq=20.6), s).kind == "minhold"
assert T.decide(ml, 2.0, ml19(freq=21.0), s).kind == "stepdown"
assert T.decide(ml, 2.0, ml19(freq=20.4, prev_kind="stepdown"), s).kind == "stepdown"
assert T.decide(ml, 2.0, ml19(freq=20.4, freq_rate=-6.0, prev_kind="minpause", deep_ok=False), s).kind == "minhold"
print("frequency control tests ok")

# 30-s mean (diagnostics): a reading alternating 20/21 averages to ~20.5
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

# heat-per-Hz correction per frequency range: learning at 47 Hz does not shift 20 Hz
cb = T.HzCorrectionBands()
for k in range(0, 4 * 3600, 30):
    cb.sample(k, 0.85 * 6.5, 6.5, 46.5)                     # high power: 15 % less heat than modelled
assert abs(cb.at(46.5) - 0.85) < 0.01 and cb.at(20.0) == 1.0, cb.values
assert abs(cb.at(36.5) - (1.0 + 0.85) / 2) < 0.02, cb.at(36.5)   # halfway between 31 and 42 Hz: interpolated
assert abs(T.hz_for_banded(2.9, 6.2, 0.1097, 0.0048, cb) - 2.9 / (0.1097 + 0.0048 * 6.2)) < 0.01   # 20.8 Hz, not 24.5
hi = T.hz_for_banded(6.0, 6.2, 0.1097, 0.0048, cb)
assert abs(hi - 6.0 / ((0.1097 + 0.0048 * 6.2) * cb.at(hi))) < 0.05 and hi > 49, hi
cb2 = T.HzCorrectionBands([1.0, 0.95, 0.85]); assert cb2.values == [1.0, 0.95, 0.85]
print("banded correction tests ok")
