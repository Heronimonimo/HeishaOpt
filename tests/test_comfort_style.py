"""The comfort styles (30 Dec 2026): the distance to the target counts by its square and relative to what heat costs, so
a style means the same at every price level; the lowest room temperature is hard; changing the heat costs a little; the
old bands become the nearest style once."""
import importlib
import json
import math
import os
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_flat_price as F  # noqa: E402  (the package as "wpo", the stand-in house)

O, p = F.O, F.p
INP = importlib.import_module("wpo.plan.inputs")
CO = importlib.import_module("wpo.plan.comfort")
MIG, C = importlib.import_module("wpo.ha.settings_migrate"), importlib.import_module("wpo.const")
OP = importlib.import_module("wpo.plan.options")


def day(scale=1.0, below=1.0, steps=192, **kw):
    return [O.Step(ts=k * 900.0, dt_h=0.25, price=scale * (0.28 + 0.10 * math.sin(k / 96 * 2 * math.pi)), t_out=3.0,
                   wind=0.0, irr=0.0, tmin=21.0 - below, target=21.0, tmax=22.0, **{"qmax": 5.9, "qmax_off": 5.9, **kw})
            for k in range(steps)]


def plan(style, scale=1.0, **kw):
    s = O.Settings(min_on_steps=2, min_off_steps=1, comfort_weight=CO.normal_weight(CO.RANGES[style]))
    out = O.optimise(p, s, day(scale, **kw), 21.0, True)
    assert out.ok, out.message
    return out


off = lambda pl: math.sqrt(sum((x["t_room"] - 21.0) ** 2 for x in pl.steps) / len(pl.steps))      # noqa: E731
styles = {k: plan(k) for k in ("comfort", "balanced", "flexible")}
print({k: (round(off(v), 3), round(v.cost, 2)) for k, v in styles.items()})
assert off(styles["comfort"]) < off(styles["balanced"]) < off(styles["flexible"]) < 0.6

# a price level twice as high or half as high: the same room, twice or half the cost
for scale in (0.5, 2.0):
    other = plan("balanced", scale)
    assert abs(off(other) - off(styles["balanced"])) < 0.03, (scale, off(other), off(styles["balanced"]))
    assert abs(other.cost / scale - styles["balanced"].cost) < 0.02 * styles["balanced"].cost

# the lowest room temperature holds, also when it is closer than the style would go
near = plan("flexible", below=0.3)
assert min(x["t_room"] for x in near.steps) > 21.0 - 0.3 - 0.06, min(x["t_room"] for x in near.steps)

# changing the heat costs a little: without it the heat pump moves more
moves = lambda pl: sum(abs(a["q"] - b["q"]) for a, b in zip(pl.steps, pl.steps[1:]))               # noqa: E731
saved, OP.CHANGE_SHARE = OP.CHANGE_SHARE, 0.0
try:
    loose = plan("balanced")
finally:
    OP.CHANGE_SHARE = saved
print(f"heat moved {moves(styles['balanced']):.1f} kW in 48 h, {moves(loose):.1f} without the cost of a change")
assert moves(styles["balanced"]) < moves(loose)

# the range in degrees: the weight for it, and a small correction after every plan
own = {"comfort_style": "own", "comfort_range": 0.4}
assert CO.comfort_range(own) == 0.4 and CO.comfort_range({**own, "comfort_style": "comfort"}) == 0.2
weights = [CO.normal_weight(k) for k in (0.1, 0.2, 0.3, 0.5, 1.0)]
assert weights == sorted(weights, reverse=True) and abs(weights[1] - 18) < 1e-9 and 8.5 < weights[2] < 9.5, weights
rows = lambda off, t0=0.0: [{"ts": t0 + k * 900.0, "t_room": 21.0 - off, "target": 21.0} for k in range(192)]     # noqa: E731
keep, bal = CO.ComfortKeeper(), {"comfort_style": "balanced", "comfort_range": 0.3}
keep.correct(rows(0.6), 0.0)                                                        # before any setting is known: nothing
start = keep.weight(bal)
assert start == CO.normal_weight(0.3)
# a new range: the first corrections in full, and the plan again at once; done when a full one hardly changes anything
assert keep.correct(rows(0.36), 0.0) is True and abs(keep.weight(bal) / start - 1.2 ** 1.667) < 1e-6
fresh = CO.ComfortKeeper()
fresh.load(json.loads(json.dumps(keep.to_dict())))
assert fresh.correct(rows(0.305), 0.0) is False and fresh.correct(rows(0.6), 0.0) is False   # settled: from now on slowly
settled = fresh.weight(bal)
assert fresh.correct(rows(0.6), 900.0) is False and 1.02 < fresh.weight(bal) / settled < 1.2
assert [keep.correct(rows(0.6), 0.0) for _ in range(4)] == [True, True, False, False]       # never more than three
assert keep.correct([], 0.0) is False
keep.weight({**bal, "comfort_style": "comfort"})
start = keep.weight(bal)
assert keep.correct(rows(0.29), 0.0) is False and keep.weight(bal) == start          # it fits at once: no second plan
keep.correct(rows(0.6), 900.0)
one = keep.weight(bal) / start
assert 1.02 < one < 1.2, one                                                        # a quarter hour: a small step
for k in range(2, 97):
    keep.correct(rows(0.6), k * 900.0)
assert abs(keep.weight(bal) / start - 5) < 1e-9                                     # at most five times
top = keep.weight(bal)
keep.correct(rows(0.27), 97 * 900.0)
assert keep.weight(bal) == top                                                      # within the range: stays as it is
for k in range(98, 400):
    keep.correct(rows(0.05), k * 900.0)
assert abs(keep.weight(bal) - start) < 1e-9                                         # room to spare: back to normal, not below
keep.correct(rows(-0.6), 400 * 900.0)
assert keep.weight(bal) > start                                                     # too warm counts as too cold does
assert keep.weight({**bal, "comfort_style": "comfort"}) == CO.normal_weight(0.2)    # another range: its own weight at once
again = CO.ComfortKeeper()
again.load(json.loads(json.dumps(keep.to_dict())))
assert again.to_dict() == keep.to_dict()
for bad in (None, {}, {"range": "x"}, {**keep.to_dict(), "days": 3}):
    again.load(bad)
assert again.to_dict() == keep.to_dict()

# how the real room did: 90 % of the samples, the last 14 days, at most one sample per 10 minutes
assert keep.info() == {"range": 0.2, "room": None}
for d in range(20):
    for k in range(40):
        t = datetime(2026, 12, 1, 6) + timedelta(days=d, minutes=15 * k)
        keep.count(21.0 + (0.9 if k == 7 else 0.3 if k % 2 else -0.2), 21.0, t)
        keep.count(29.0, 21.0, t + timedelta(minutes=5))
assert keep.info()["room"] == {"days": 14, "within": 0.3}, keep.info()

# comfort hours: the target counts only in part of the day; off by default, and when no quarter hour fits
H = lambda a, b: CO.comfort_hours({"comfort_from": a, "comfort_until": b})                        # noqa: E731
assert H("00:00", "00:00") is None and CO.comfort_hours({}) is None and H("17:00", "17:10") is None and H("x", "23:00") is None
assert H("17:00:00", "23:00") == ("17:00", "23:00")
clock = lambda h: datetime(2026, 12, 1, int(h), int(h % 1 * 60)).timestamp()                      # noqa: E731
for a, b, inside, outside in (("17:00", "23:00", (17, 20, 22.75), (0, 7, 16.75, 23)), ("22:00", "04:00", (22, 0, 3.75), (4, 12, 21.75))):
    assert all(CO.counts_at(H(a, b), clock(h)) for h in inside) and not any(CO.counts_at(H(a, b), clock(h)) for h in outside), (a, b)
assert CO.counts_at(None, clock(3))
eve = {"comfort_style": "comfort", "comfort_range": 0.3, "comfort_from": "17:00", "comfort_until": "23:00"}
assert CO.comfort_band(eve, 21.0, clock(18)) == (20.8, 21.2) and CO.comfort_band(eve, 21.0, clock(12)) == (None, None)
assert CO.comfort_band({**eve, "comfort_until": "17:00"}, 21.0, clock(12)) == (20.8, 21.2)
# the plan: free outside the hours (cooler, never below the lowest), on the target in them, and cheaper than all day
at_hours = [CO.counts_at(H("17:00", "23:00"), clock(k / 4 % 24)) for k in range(192)]
fast = replace(p, thermal_mass=4.0, mass_coupling=0.0)            # a house that cools down quickly
WT = CO.normal_weight(0.2)
all_day = O.optimise(fast, O.Settings(min_on_steps=2, min_off_steps=1, comfort_weight=WT), day(), 21.0, True)
some = O.optimise(fast, O.Settings(min_on_steps=2, min_off_steps=1, comfort_weight=WT),
                  [replace(st, counts=c) for st, c in zip(day(), at_hours)], 21.0, True)
assert all_day.ok and some.ok
inside = [r["t_room"] for r, c in zip(some.steps, at_hours) if c]
outside = [r["t_room"] for r, c in zip(some.steps, at_hours) if not c]
kept = [r["t_room"] for r, c in zip(all_day.steps, at_hours) if not c]
print(f"comfort hours: {min(inside):.2f} to {max(inside):.2f} in them, from {min(outside):.2f} outside (all day {min(kept):.2f})")
assert min(inside) > 20.55 and min(outside) >= 20.0 - 0.06 and min(outside) < min(kept) - 0.2
assert sum(r["p_el"] for r in some.steps) < sum(r["p_el"] for r in all_day.steps)
# the correction and the real room look at the hours only; other hours start afresh
keep = CO.ComfortKeeper()
cool = lambda off_in, off_out: [{"ts": clock(0) + k * 900.0, "target": 21.0, "t_room": 21.0 - (off_in if at_hours[k] else off_out)} for k in range(192)]     # noqa: E731
first = keep.weight(eve)
assert keep.correct(cool(0.5, 0.0), 0.0) is True and keep.weight(eve) > first       # other hours: in full too
keep.weight(bal)
assert keep.weight(eve) == first
keep.correct(cool(0.1, 0.9), 0.0)
keep.correct(cool(0.1, 0.9), 3600.0)
assert keep.weight(eve) == first
keep.correct(cool(0.5, 0.0), 7200.0)
assert keep.weight(eve) > first
for d in (1, 2):
    for h in range(24):
        keep.count(20.9 if 17 <= h < 23 else 20.0, 21.0, datetime(2026, 12, d, h))
assert keep.info() == {"range": 0.2, "room": {"days": 2, "within": 0.1}, "hours": ["17:00", "23:00"]}, keep.info()
again = CO.ComfortKeeper()
again.load(json.loads(json.dumps(keep.to_dict())))
assert again.to_dict() == keep.to_dict() and again.weight(eve) == keep.weight(eve) and again.days
old = {k: v for k, v in keep.to_dict().items() if k != "hours"}                     # stored before there were hours
again.load(old)
assert again.weight({**eve, "comfort_until": "17:00"}) == keep.weight(eve) and again.days
assert again.weight(eve) == first and again.days == []

# the lowest room temperature keeps clear of the range
low = lambda **kw: round(20.0 - INP.room_limits({"target_temp": 20.0, "room_below": 1.0, **bal, **kw})[0], 3)     # noqa: E731
assert low() == 1.0 and low(room_below=0.3) == 0.8 and low(comfort_style="own", comfort_range=1.0) == 1.5


# the update: the bands become the nearest style once, chosen hard limits the lowest room temperature
def hass(**states):
    ids = {f"number.wpo_{k}": NS(state=v) for k, v in states.items()}
    return NS(states=NS(get=ids.get), data={})


MIG._old_state, real = (lambda h, reg, entry, dom, key: (h.states.get(f"{dom}.wpo_{key}") or NS(state=None)).state), MIG._old_state
entry = NS(entry_id="e", options={"room": "sensor.room"})
o = MIG.bands_to_style(hass(soft_band="0.2", hard_band="0.5"), entry)
assert o == {"room": "sensor.room", C.OPT_FIRST: {"comfort_style": "comfort"}}, o   # the default hard limits: 1 K now
o = MIG.bands_to_style(hass(soft_band="0.5", hard_band="1.5"), entry)
assert o[C.OPT_FIRST] == {"comfort_style": "flexible"} and o[C.OPT_SETTINGS] == {"room_below": 1.5}, o
assert MIG.bands_to_style(hass(soft_band="0.3"), NS(entry_id="e", options=o)) is None                  # once
assert MIG.bands_to_style(hass(), entry) is None and MIG.bands_to_style(hass(soft_band="unavailable"), entry) is None
MIG._old_state = real
print("comfort styles ok")
