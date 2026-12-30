"""The comfort styles (30 Dec 2026): the distance to the target counts by its square and relative to what heat costs, so
a style means the same at every price level; the lowest room temperature is hard; changing the heat costs a little; the
old bands become the nearest style once; and what each style saves (plan/style_saving.py)."""
import importlib
import math
import os
import sys
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace as NS

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_flat_price as F  # noqa: E402  (the package as "wpo", the stand-in house)

O, p = F.O, F.p
INP, SS = importlib.import_module("wpo.plan.inputs"), importlib.import_module("wpo.plan.style_saving")
MIG, C = importlib.import_module("wpo.ha.settings_migrate"), importlib.import_module("wpo.const")
OP = importlib.import_module("wpo.plan.options")


def day(scale=1.0, below=1.0, steps=192, **kw):
    return [O.Step(ts=k * 900.0, dt_h=0.25, price=scale * (0.28 + 0.10 * math.sin(k / 96 * 2 * math.pi)), t_out=3.0,
                   wind=0.0, irr=0.0, tmin=21.0 - below, target=21.0, tmax=22.0, **{"qmax": 5.9, "qmax_off": 5.9, **kw})
            for k in range(steps)]


def plan(style, scale=1.0, **kw):
    s = O.Settings(min_on_steps=2, min_off_steps=1, comfort_weight=INP.comfort_weight({"comfort_style": style, "comfort_weight": 18}))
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

# what each style saves: more with a looser one, against a house held at its target; once a day, over the days together
saving = SS.StyleSaving()
noon, three = datetime(2026, 12, 30, 12), datetime(2026, 12, 30, 15, 5)
assert saving.info() is None and saving.due(noon)                                   # nothing yet: at once
s = O.Settings(min_on_steps=2, min_off_steps=1)
saving.work_out(O.optimise, noon, p, s, day(steps=96), 21.0, True, None)
info = saving.info()
print(info)
assert info["days"] == 1 and 0 < info["saving"]["comfort"] < info["saving"]["balanced"] < info["saving"]["flexible"] < 0.4
assert not saving.due(three) and not saving.due(datetime(2026, 12, 31, 9)) and saving.due(datetime(2026, 12, 31, 15))
again = SS.StyleSaving()
again.load([*saving.to_list(), {"day": "2026-01-01"}, None])                        # damaged entries are dropped
assert again.info() == info
saving.work_out(lambda *a: NS(ok=False, steps=[], message="no"), three, p, s, day(steps=96), 21.0, True, None)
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
