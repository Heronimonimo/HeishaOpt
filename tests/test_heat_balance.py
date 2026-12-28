"""Heat balance for the dashboard: the daily demand per outdoor temperature against the heat pump's maximum, without
and with the alternative sensor, and where the demand passes the maximum."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"

hass, co = T.setup(T.fc)
p = co.local_fit.params()
hb = co.local_fit.heat_balance()
assert hb and len(hb["points"]) == 41 and hb["points"][0][0] == -20 and hb["points"][-1][0] == 20, hb
tin = co.settings["target_temp"]
t, d, dw, off, on, _best = hb["points"][20]                    # 0 °C
assert abs(d - round((p.heat_loss + p.heat_loss_wind * hb["wind_kmh"][0]) * (tin - t) - p.internal_heat_gain, 2)) < 0.011, (d, p)
assert dw >= d and off is not None, hb["points"][20]
best = hb["points"][20][5]
assert best <= d <= dw, hb["points"][20]                 # the band: calm and sunny <= typical <= windy and grey
lo, hi = hb["short_below_range"]
assert lo is None or hi is None or lo <= hi, hb["short_below_range"]
assert all(a[1] >= b[1] for a, b in zip(hb["points"], hb["points"][1:])), "demand falls as it gets warmer"
# the maximum from the fitted model (here the stand-in unit) or the settings
assert hb["capacity"] in ("fitted model", "settings")
sb = hb["short_below_hp"]
if sb is not None:                                      # below it the demand is more than the heat pump's maximum
    below = [x for x in hb["points"] if x[0] <= sb - 1]
    assert all(x[1] > x[3] for x in below), (sb, below[:3])
print("heat balance ok", hb["capacity"], hb["short_below"])
# the highest room temperature held over a day: per °C, typical / windy grey / calm sunny
for h in (hb,):
    mr = h["max_room"]
    assert len(mr) == 41 and mr[0][0] == -20, mr[:2]
    for t, typ, worst, best in mr:
        assert typ is not None and worst <= typ <= best, (t, typ, worst, best)
    # warmer outside it holds a warmer room, except where the heat pump's own frequency limit steps down
    assert mr[-1][1] >= mr[0][1], (mr[0], mr[-1])
    sb = h["short_below_alt"] if h["short_below_alt"] is not None else h["short_below"]
    if sb is not None and -19 < sb < 19:               # at the shortfall point the most it holds is about the setting
        x = min(mr, key=lambda r: abs(r[0] - sb))
        assert abs(x[1] - h["target"]) < 1.5, (sb, x, h["target"])
print("max room ok", hb["max_room"][10], hb["max_room"][20])
# Max flow temperature binds before the heat pump does (KweNi on Tweakers: "keeps up to -8 °C" over a graph that held
# 15 °C there): the shortfall point counts it in and agrees with the warmest room it holds; the heat pump's own stays
import importlib
_M = importlib.import_module("wpo.models.house_model")
inp = co.local_fit._balance_inputs(p)
import dataclasses as _dc
_need = max(0.5, (p.heat_loss + p.heat_loss_wind * hb["wind_kmh"][0]) * (tin - 2.0) - p.internal_heat_gain)    # the demand at +2 °C
low = _M.flow_for(p, _need, tin)
_FR = importlib.import_module("wpo.history.fit_run")
cool = _FR.balance(inp._replace(s=_dc.replace(inp.s, flow_max=low)))
warm = _FR.balance(inp._replace(s=_dc.replace(inp.s, flow_max=60.0)))
assert abs(cool["short_below"] - 2.0) < 0.3, (cool["short_below"], low)
assert abs(next(r[1] for r in cool["max_room"] if r[0] == 2) - tin) <= 0.2, cool["max_room"][20:24]
assert warm["short_below_hp"] == warm["short_below"] and (cool["short_below_hp"] is None or cool["short_below_hp"] < 1.0), (warm["short_below"], cool["short_below_hp"])
assert abs(cool["radiators_kw"] - _need) < 0.02 and warm["radiators_kw"] > cool["radiators_kw"]
print("max flow temperature in the shortfall ok", cool["short_below"], cool["short_below_hp"])

# #80: the cache key is by value (the unit view is a new copy with every params(): its id never matched, so the
# balance, seconds of work, ran with every sensor update)
lf = co.local_fit
import copy
p1, p2 = lf.params(), lf.params()
p2.unit = copy.copy(p1.unit)                      # as unit_view.with_flow makes it in Home Assistant
assert p1.unit is not p2.unit and lf._balance_key(p1) == lf._balance_key(p2), (lf._balance_key(p1), lf._balance_key(p2))
n_calc = [0]
_calc = _FR.balance
def counted(inp):
    n_calc[0] += 1
    return _calc(inp)
_FR.balance = counted
lf._balance_cache = None
a = lf.heat_balance(); b = lf.heat_balance(); c3 = lf.heat_balance()
assert n_calc[0] == 1 and a is b is c3, n_calc
# ... and a new comfort target is a new balance
co.settings["target_temp"] = float(co.settings["target_temp"]) + 0.5
lf.heat_balance()
assert n_calc[0] == 2, n_calc
# in Home Assistant (a running event loop) the sensor never waits: it gets the previous balance at once, the new one
# is computed in the executor, then the sensors are told
import asyncio
async def in_loop():
    notified = []
    co._listeners.append(lambda: notified.append(1))
    prev = lf.heat_balance()                           # cached: no work
    co.settings["target_temp"] = float(co.settings["target_temp"]) - 0.5
    before = n_calc[0]
    got = lf.heat_balance()                            # a new key: the old balance now, the new one scheduled
    assert got is prev and n_calc[0] == before, (n_calc, before)
    assert lf.heat_balance() is prev and lf._balance_busy is not None   # asked again while busy: no second job
    for _ in range(5):
        await asyncio.sleep(0)
    assert n_calc[0] == before + 1 and lf._balance_busy is None and notified, (n_calc, notified)
    new = lf.heat_balance()
    assert new is not prev and new["target"] == co.settings["target_temp"], new["target"]
asyncio.run(in_loop())
print("heat balance cache and executor ok")
