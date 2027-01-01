"""Direct water target with soft start: a simulated start-up sequence."""
import importlib, os, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only fitted models)
T = importlib.import_module("wpo.heatpump.water_target")
FC = importlib.import_module("wpo.heatpump.frequency_control")


def water_target(*a):
    """(target or None, reason) of a decision."""
    d = T.decide(*a)
    return d.value, d.reason


s = T.TargetSettings(t_high=55.0)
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
    v, r = water_target(st, 2.0, live, s)
    print(f"{name:22s} → {v} ({r})")
    assert v == want and r.startswith(why), (name, v, r)

assert T.planned_target({**minload, "mode": "low"}, s) == 25 and T.planned_target({**step, "mode": "normal"}, s) == 30
assert T.planned_target({**off, "mode": "off"}, s) == 20
# hold target: always below the outlet and never 2 K or more below it (the compressor would stop)
for sb in (0.5, 1.0, 1.5, 1.9):
    for i in range(0, 300):
        o = 22 + i / 37.0
        h = T._hold(o, T.TargetSettings(soft_below=sb))
        assert 0 < o - h < 2, (sb, o, h)
# jitter: outlet 32.5↔33 at the minimum load kept 31↔32 flipping; now the current target stays
ml = {"q_set": 2.1, "flow": 26.0, "mode": "low"}
seq = [water_target(ml, 2.0, L(running=True, freq=19, min_freq=19.0, outlet=o, current=32.0), s)[0] for o in (33.0, 32.5, 33.0, 32.5, 33.25)]
assert seq == [32] * 5, seq
assert water_target(ml, 2.0, L(running=True, freq=19, min_freq=19.0, outlet=32.0, current=32.0), s)[0] == 31   # not below the outlet
assert water_target(ml, 2.0, L(running=True, freq=19, min_freq=19.0, outlet=34.0, current=32.0), s)[0] == 33   # 2 K: too far below
assert water_target(ml, 2.0, L(running=True, freq=19, min_freq=19.0, outlet=33.0, current=None), s)[0] == 32
# frequency 24↔25 (minimum 19) while stepping down to a planned 33 at outlet 35: stays at 33
nm = {"q_set": 3.6, "flow": 33.0, "mode": "normal"}
seq = [water_target(nm, 2.0, L(running=True, freq=f, min_freq=19.0, outlet=35.0, current=c), s)[0] for f, c in ((25, 34.0), (24, 33.0), (25, 33.0), (24, 33.0))]
assert seq == [33, 33, 33, 33], seq
assert water_target(nm, 2.0, L(running=True, freq=20, min_freq=19.0, outlet=35.0, current=33.0), s)[0] == 34   # at the minimum (19/20): hold
# seen 2026-12-01: minimum load at 24-25 Hz (minimum 19), outlet 32.25, target 31: the hold alone took 50 min
# to 22 Hz and stayed there. Now: 30 (2.25 K below) for at most 2 min, then 1 min at the hold, and again
ml19 = lambda **kw: L(**{**dict(running=True, freq=24, min_freq=19.0, outlet=32.25, current=31.0), **kw})
assert water_target(ml, 2.0, ml19(), s) == (30, "stepping down to minimum load")
assert water_target(ml, 2.0, ml19(freq=21), s)[0] == 30
assert water_target(ml, 2.0, ml19(freq=20), s)[0] == 31

# pulses: deep at most pulse_s, then rest_s at the hold, then deep again; a pulse ending early also rests
pu = FC.Pulse()
seq, t = [], 0.0
while t <= 400:
    ok = pu.ok(t, s)
    v, r = water_target(ml, 2.0, ml19(deep_ok=ok), s)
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
pu = FC.Pulse()
assert pu.update(0, True, s) == 120 and pu.ok(50, s)
assert pu.update(50, False, s) == 110 and not pu.ok(100, s) and pu.ok(110, s)          # ended early: rests 60 s
assert pu.update(115, False, s) is None
print("water target tests ok (hold gap checked for 1200 outlet values)")

# ---- control by frequency (aimed at the heat pump's checks; the closed loop is in test_checkctl.py)
FC = importlib.import_module("wpo.heatpump.frequency_control")
CK = importlib.import_module("wpo.heatpump.check_control")
sf = T.TargetSettings(control="frequency", t_high=55.0)
st42 = {"q_set": 4.2, "flow": 34.0, "mode": "normal"}


def clock_at(t0):
    c = CK.CheckClock(); c.t0, c.confirmed = t0, t0
    return c


def F(**kw):
    """Live for frequency control; the outlet steady over the last minute unless outlet_lo/hi are given."""
    a = {**dict(running=True, min_freq=19.0, outlet=31.75, current=31.0, hz_want=30.0, hz_cap=47.0,
                now=1000.0), **kw}
    a.setdefault("outlet_lo", a["outlet"]); a.setdefault("outlet_hi", a["outlet"])
    return L(**a)
D = lambda live, st=st42, s_=sf: T.decide(st, 2.7, live, s_)
# clock unknown: an aimed target at once (it finds the clock), outside the dead band, never the fast route
d = D(F(freq=19.5, clock=CK.CheckClock()))
assert d.kind == "aimup" and 2.0 <= d.value - 31.75 < CK.FAST_GAP and "finding" in d.reason, d
# far below (more than FAR_HZ), check in 40 s: the aimed target at once, and it goes up with a warming outlet (#187)
c = clock_at(1040.0)
d = D(F(freq=17.5, clock=c, min_freq=17.0))
assert d.kind == "aimup" and d.value == 35, d
assert D(F(freq=17.5, clock=c, min_freq=17.0, now=1010.0, outlet=33.0, outlet_lo=31.75)).value == 36
# clock known, check in 40 s: wait inside the dead band; 12 s before the check: the aimed target
c = clock_at(1040.0)
d = D(F(freq=21.5, clock=c))
assert d.kind == "await" and -1.25 < d.value - 31.75 <= 1.0, d
d = D(F(freq=21.5, clock=c, now=1028.0))
assert d.kind == "aimup" and d.value == 34 and c.aim.chk == 1040.0, d             # +2.25: expect ~+6 Hz
assert D(F(freq=21.5, clock=c, now=1045.0, outlet=32.0)).value == 34                # kept until 12 s after the check
d = D(F(freq=26.0, clock=c, now=1053.0, outlet=32.0))
assert d.kind == "await" and d.value == 34 and "kept" in d.reason, d              # step 7: the aim kept until the next check
                                                                                  # (+2.0 K: below the fast route, no write)
d = D(F(freq=26.0, clock=c, now=1053.0, outlet=35.0, outlet_lo=34.25, outlet_hi=35.0))
assert d.kind == "await" and d.value <= 35, d                                     # overshot (target below the outlet): not kept
# closer: a smaller gap (3 Hz to go: +2.25 K would overshoot by ~3 Hz, so +1.25 K; at outlet 32.0 it is +2.0 K)
d = D(F(freq=26.9, clock=clock_at(1010.0), now=1000.0))
assert d.kind == "aimup" and d.value == 33, d
d = D(F(freq=26.9, outlet=32.0, clock=clock_at(1010.0), now=1000.0))
assert d.kind == "aimup" and d.value == 34 and "expect +3 Hz" in d.reason, d
# a jumpy outlet (31.75 / 32.25 in the last minute): not the +2 K that may become +2.25 K (+6 Hz)
d = D(F(freq=27.4, outlet=32.25, outlet_lo=31.75, outlet_hi=32.25, clock=clock_at(1010.0), now=1000.0))   # 2.6 Hz to go
assert d.kind == "fhold" and d.value <= 33, d                                     # no +2 K push (it may become +2.25 K)
# 2 Hz to go is inside the 2.5 Hz band since step 7 (write reduction): held
assert D(F(freq=28.0, outlet=32.25, clock=clock_at(1010.0), now=1000.0)).kind == "fhold"
# just after a step up: an overshoot of 3.5 Hz is not chased back down (the reverse band is 4 Hz for 3 minutes)
c = clock_at(1010.0); c.last_move = ("up", 990.0)
assert D(F(freq=33.5, clock=c, now=1000.0)).kind == "fhold"
c.last_move = ("up", 700.0)
assert D(F(freq=33.5, clock=c, now=1000.0)).kind in ("aimdown", "await")
# within the band: hold
assert D(F(freq=29.0, clock=clock_at(1010.0))).kind == "fhold"
d = D(F(freq=36.0, hz_want=55.0, outlet=36.0, current=36.0, clock=CK.CheckClock()), s_=T.TargetSettings(control="frequency", t_high=40.0))
assert d.value <= 40, d                                                           # never above the maximum water temperature
# lowering: an aimed target below the outlet at the check (short: never the 3-minute stop rule)
d = D(F(freq=38.0, outlet=34.0, current=34.0, clock=clock_at(1010.0)))
assert d.kind == "aimdown" and 1.5 <= 34.0 - d.value <= CK.MAX_DOWN, d
# cap, minimum, start, minimum load, default mode
d = D(F(freq=34.6, hz_want=45.0, hz_cap=35.0, outlet=36.0, current=36.0))
assert d.kind == "fhold" and d.reason == "holding 35 Hz", d                      # at the cap: no pushing
assert D(F(freq=19.5, hz_want=12.0, outlet=32.0, current=32.0)).reason == "holding 19 Hz"
assert D(F(freq=0, running=False)).kind == "start"
d = T.decide(ml, 2.0, F(freq=40.0, outlet=35.0, current=35.0, hz_want=None, clock=clock_at(1010.0)), sf)
assert d.kind == "aimdown" and "minimum" in d.reason, d                           # minimum load: lower to the minimum
assert T.decide(ml, 2.0, F(freq=19.6, outlet=33.0, current=31.0, hz_want=None), sf).kind == "minhold"
assert water_target(st42, 2.7, F(freq=19.5), s)[1].startswith("planned flow")   # default: water temperature
# minimum-load step-down in water temperature mode: starts at min + 2, goes on until about min + 1
assert T.decide(ml, 2.0, ml19(freq=20.6), s).kind == "minhold"
assert T.decide(ml, 2.0, ml19(freq=21.0), s).kind == "stepdown"
assert T.decide(ml, 2.0, ml19(freq=20.4, prev_kind="stepdown"), s).kind == "stepdown"
print("frequency control tests ok")

# 30-s mean (diagnostics): a reading alternating 20/21 averages to ~20.5
a = FC.HzAvg(30)
for k in range(0, 300, 5):
    a.add(k, 20.0 if (k // 5) % 2 else 21.0)
assert abs(a.mean(300) - 20.5) < 0.1, a.mean(300)
a = FC.HzAvg(30); a.add(0, 30.0); assert a.mean(500) == 30.0; a.add(500, 40.0); assert abs(a.mean(515) - 35.0) < 1e-9
M = importlib.import_module("wpo.models.house_model")
pl = M.Params(unit=DefaultUnit(hz_kw0=0.1097, hz_kw1=0.0048))                  # a line through zero
assert abs(M.hz_at(pl, 4.2, 6.0) - 30.32) < 0.05
po = M.Params(unit=DefaultUnit(hz_kw0=0.0932, hz_kw1=0.0037, hz_c=0.4786))     # with the offset (fitted this season)
assert abs(M.heat_at(po, 19.0, 6.8) - 2.728) < 0.005                         # minimum load ≈ 2.7-2.9 kW measured
for hz in (19.0, 30.0, 45.0):
    assert abs(M.hz_at(po, M.heat_at(po, hz, 6.8), 6.8) - hz) < 1e-9   # the inverse
assert M.heat_at(po, 40, 6.8) / 40 < M.heat_at(po, 20, 6.8) / 20                 # less heat per Hz at speed
print("frequency control tests ok")

# early start of a frequency change: half the ramp time before the step, at most 3 minutes
assert FC.early_lead_s(19.0, 30.0) == 11 / 6.0 * 30          # up 11 Hz: ~55 s early (about 6 Hz per check)
assert abs(FC.early_lead_s(30.0, 19.0) - 11 / 6.0 * 30) < 1e-9  # down the same
assert FC.early_lead_s(19.0, 60.0) == 180.0 and FC.early_lead_s(30.0, 31.5) == 0.0 and FC.early_lead_s(None, 30) == 0.0
print("early start tests ok")


# move log: a rise 19.5 → 30 with aimed gaps 4 → 3 → 2 (waits between checks in the same move), stopping at 29.5, then 31 Hz within the minute: overshoot 1
m = FC.MoveLog()
m.update(0, "aimup", 4.0, 19.5, 30.0); m.update(30, "await", 0.0, 24.0, 30.0); m.update(50, "aimup", 3.0, 27.0, 30.0)
m.update(60, "aimup", 2.0, 28.0, 30.0)
m.update(70, "fhold", 0.0, 29.5, 30.0); m.update(100, "fhold", 0.0, 31.0, 30.0)
assert m.done == []                                                         # still watching the minute after
m.update(131, "fhold", 0.0, 30.5, 30.0)
r = m.done[-1]
assert (r["dir"], r["hz_start"], r["hz_end"], r["secs"], r["levels"], r["overshoot"]) == ("up", 19.5, 29.5, 70, [4.0, 3.0, 2.0], 1.0), r
m.update(200, "aimdown", 3.0, 36.0, 30.0); m.update(320, "await", 0.0, 33.0, 30.0); m.update(380, "aimdown", 2.0, 32.0, 30.0)
m.update(420, "fhold", 0.0, 30.8, 30.0); m.update(490, "fhold", 0.0, 29.5, 30.0)
r = m.done[-1]
assert (r["dir"], r["levels"], r["overshoot"]) == ("down", [3.0, 2.0], 0.5), r   # one move through its waits
print("move log tests ok")

# warm-up after a start: at least 25 °C for 15 minutes (a hold below a cold outlet stopped the compressor, 3 Dec)
_l = T.Live(outlet=23.5, running=True, freq=26.0, min_freq=19.0, defrost=False, since=1.0)
_d = T.decide({"q_set": 2.9, "flow": 31.0, "mode": "low"}, 2.9, _l, T.TargetSettings(t_high=55.0))
assert _d.kind == "warmup" and _d.value == 25, _d
_l = T.Live(outlet=30.0, running=True, freq=26.0, min_freq=19.0, defrost=False, since=6.0)          # warm, after the start ramp: as before
assert T.decide({"q_set": 2.9, "flow": 31.0, "mode": "low"}, 2.9, _l, T.TargetSettings(t_high=55.0)).kind != "warmup"
_l = T.Live(outlet=23.5, running=True, freq=26.0, min_freq=19.0, defrost=False, since=20.0)         # at most 15 minutes
assert T.decide({"q_set": 2.9, "flow": 31.0, "mode": "low"}, 2.9, _l, T.TargetSettings(t_high=55.0)).kind != "warmup"
assert T.decide({"q_set": 0.0, "flow": None}, 2.9, T.Live(outlet=23.5, running=True, freq=26.0, min_freq=19.0, defrost=False,
                                                         since=1.0), T.TargetSettings(t_high=55.0)).kind == "off"   # planned off stays off
# the ramp ends when the outlet stops rising (4 Dec 08:23: 30 Hz held for 3 minutes by a fixed 5-minute window)
_l = T.Live(outlet=31.0, running=True, freq=31.0, min_freq=19.0, defrost=False, since=2.5, current=30.0, outlet_rate=0.2)
_d = T.decide({"q_set": 2.9, "flow": 30.0, "mode": "low"}, 2.9, _l, T.TargetSettings(t_high=55.0))
assert not _d.reason.startswith("start ramp"), _d
_l.since = 1.0                                                                            # but at least 1.5 minutes
assert T.decide({"q_set": 2.9, "flow": 30.0, "mode": "low"}, 2.9, _l, T.TargetSettings(t_high=55.0)).reason.startswith("start ramp")
_l = T.Live(outlet=30.75, running=True, freq=31.0, min_freq=19.0, defrost=False, since=4.0, current=29.0, outlet_rate=0.6,
            ramp_done=True)                                       # ended before: a 0.5 K step does not bring it back
assert not T.decide({"q_set": 2.9, "flow": 30.0, "mode": "low"}, 2.9, _l, T.TargetSettings(t_high=55.0)).reason.startswith("start ramp")
# step 7 write reduction: the start target stays while the outlet moves at most 1.5 K; the start / warm-up target is
# re-set only when the outlet is more than 3 K above it
st_ = {"q_set": 2.9, "flow": 31.0, "mode": "low"}
_l = T.Live(outlet=26.0, running=False, freq=0.0, min_freq=19.0, defrost=False, prev_kind="start", current=31.0)
assert T.decide(st_, 2.9, _l, T.TargetSettings(t_high=55.0)).value == 31.0                      # 26 + 5 = 31: as is
_l.outlet = 25.0
_d = T.decide(st_, 2.9, _l, T.TargetSettings(t_high=55.0))
assert _d.value == 31.0 and "kept" in _d.reason, _d                                    # would be 30: kept
_l.outlet = 24.25
assert T.decide(st_, 2.9, _l, T.TargetSettings(t_high=55.0)).value == 29                           # 1.75 K: re-set
_l = T.Live(outlet=26.0, running=False, freq=0.0, min_freq=19.0, defrost=False, prev_kind="planned off", current=21.0)
assert T.decide(st_, 2.9, _l, T.TargetSettings(t_high=55.0)).value == 31                           # a new start: at once
_l = T.Live(outlet=29.5, running=True, freq=30.0, min_freq=19.0, defrost=False, since=1.0, prev_kind="start", current=27.0,
            outlet_rate=2.0)
_d = T.decide(st_, 2.9, _l, T.TargetSettings(t_high=55.0))
assert _d.kind == "warmup" and _d.value == 27.0 and "kept" in _d.reason, _d             # 2.5 K above it: kept
_l.outlet = 30.25
_d = T.decide(st_, 2.9, _l, T.TargetSettings(t_high=55.0))
assert _d.kind == "warmup" and _d.value > 27.0, _d                                      # 3.25 K above: re-set
print("warm-up ok")
# the start ramp (4 Dec 08:00): outlet rising fast, frequency 35 Hz, minimum load: the target follows the outlet's hold
for _o in (26.25, 28.0, 30.25):
    _l = T.Live(outlet=_o, running=True, freq=35.0, min_freq=19.0, defrost=False, since=0.8, current=25.0)
    _d = T.decide({"q_set": 2.9, "flow": 30.0, "mode": "low"}, 2.9, _l, T.TargetSettings(t_high=55.0))
    assert _o - _d.value < 2.0 and _d.value >= 25, (_o, _d)
    _l.since, _l.outlet_rate = 3.0, 3.5                                                  # still rising fast: the ramp
    assert T.decide({"q_set": 2.9, "flow": 30.0, "mode": "low"}, 2.9, _l, T.TargetSettings(t_high=55.0)).value == _d.value
    _l.since = 6.0                                                                       # after the ramp: as before
    assert T.decide({"q_set": 2.9, "flow": 30.0, "mode": "low"}, 2.9, _l, T.TargetSettings(t_high=55.0)).kind != "warmup" or _o < 26.5

# just after a start (a 5H on b23, 20 Dec 12:14): the frequency (or the plan's frequency) is missing for one cycle; the
# flow steering then wrote 33 between two frequency holds of 30. Now the target stays until both are there.
_fs = T.TargetSettings(control="frequency", t_high=55.0)
_st = {"q_set": 5.3, "flow": 32.6, "mode": "normal"}
for _kw in (dict(freq=None, hz_want=61.5), dict(freq=61.9, hz_want=None)):
    _l = T.Live(outlet=30.5, running=True, min_freq=17.5, defrost=False, since=40.0, current=30.0, fresh=True, **_kw)
    _d = T.decide(_st, 1.6, _l, _fs)
    assert _d.value is None and "just started" in _d.reason, (_kw, _d)
    _l.fresh = False                                                                     # later: as before
    assert T.decide(_st, 1.6, _l, _fs).value is not None
print("start wait ok")
