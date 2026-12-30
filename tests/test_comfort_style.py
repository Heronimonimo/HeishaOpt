"""The comfort styles (30 Dec 2026): the distance to the target counts by its square and relative to what heat costs, so
a style means the same at every price level; the lowest room temperature is hard; changing the heat costs a little; the
old bands become the nearest style once; and what each style saves (plan/style_saving.py)."""
import asyncio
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
INP, SS = importlib.import_module("wpo.plan.inputs"), importlib.import_module("wpo.plan.style_saving")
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
keep.correct(rows(0.6), 0.0)
assert start == CO.normal_weight(0.3) == keep.weight(bal)                           # the first plan: no time has passed
keep.correct(rows(0.6), 900.0)
one = keep.weight(bal) / start
assert 1.02 < one < 1.10, one                                                       # a quarter hour: a few percent
for k in range(2, 97):
    keep.correct(rows(0.6), k * 900.0)
assert abs(keep.weight(bal) / start - 5) < 1e-9                                     # at most five times
top = keep.weight(bal)
keep.correct(rows(0.27), 97 * 900.0)
assert keep.weight(bal) == top                                                      # within the range: stays as it is
for k in range(98, 400):
    keep.correct(rows(0.05), k * 900.0)
assert abs(keep.weight(bal) - start) < 1e-9                                         # room to spare: back to normal, not below
keep.firmest(rows(0.6))
keep.correct(rows(0.6), 400 * 900.0)
assert abs(keep.weight(bal) - start) < 1e-9                                         # it can't be held at all: not chased
keep.firmest([])                                                                    # no such plan today: the last one stays
assert keep._held
assert keep.weight({**bal, "comfort_style": "comfort"}) == CO.normal_weight(0.2)    # another range: its own weight at once
again = CO.ComfortKeeper()
again.load(json.loads(json.dumps(keep.to_dict())))
assert again.to_dict() == keep.to_dict()
for bad in (None, {}, {"range": "x"}, {**keep.to_dict(), "held": 3}):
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

# the lowest room temperature keeps clear of the range
low = lambda **kw: round(20.0 - INP.room_limits({"target_temp": 20.0, "room_below": 1.0, **bal, **kw})[0], 3)     # noqa: E731
assert low() == 1.0 and low(room_below=0.3) == 0.8 and low(comfort_style="own", comfort_range=1.0) == 1.5

# what each style saves: more with a looser one, against a house held at its target; once a day, over the days together
def work_out(keep, run, *args):
    async def one(*a):
        return run(*a)
    return asyncio.run(keep.work_out(one, *args))


saving = SS.StyleSaving()
noon, three = datetime(2026, 12, 30, 12), datetime(2026, 12, 30, 15, 5)
assert saving.info() is None and saving.due(noon)                                   # nothing yet: at once
s = O.Settings(min_on_steps=2, min_off_steps=1)
firm = work_out(saving, O.optimise, noon, p, s, day(steps=96), 21.0, True, None)
assert len(firm) == 96 and max(abs(r["t_room"] - 21.0) for r in firm) < 0.15           # held at its target
info = saving.info()
print(info)
assert info["days"] == 1 and 0 < info["saving"]["comfort"] < info["saving"]["balanced"] < info["saving"]["flexible"] < 0.4
assert not saving.due(three) and not saving.due(datetime(2026, 12, 31, 9)) and saving.due(datetime(2026, 12, 31, 15))
again = SS.StyleSaving()
again.load([*saving.to_list(), {"day": "2026-01-01"}, None])                        # damaged entries are dropped
assert again.info() == info
work_out(saving, lambda *a: NS(ok=False, steps=[], message="no"), three, p, s, day(steps=96), 21.0, True, None)
assert saving.info() == info                                                        # no plan: the old days stay
warm = SS.StyleSaving()
warm.load([{"day": "2026-06-01", "exact": 0.0, "comfort": 0.0, "balanced": 0.0, "flexible": 0.0}])
assert warm.info() is None                                                          # nothing to heat: nothing shown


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
