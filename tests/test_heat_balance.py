"""Heat balance for the dashboard: the daily demand per outdoor temperature against the heat pump's maximum, without
and with the alternative sensor, and where the demand passes the maximum."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"

hass, co = T.setup(T.fc)
p = co.params()
hb = co.heat_balance()
assert hb and len(hb["points"]) == 41 and hb["points"][0][0] == -20 and hb["points"][-1][0] == 20, hb
tin = co.settings["target_temp"]
t, d, dw, off, on, _best = hb["points"][20]                    # 0 °C
assert abs(d - round((p.heat_loss + p.heat_loss_wind * hb["wind_kmh"][0]) * (tin - t) - p.internal_gain, 2)) < 0.011, (d, p)
assert dw >= d and off is not None, hb["points"][20]
best = hb["points"][20][5]
assert best <= d <= dw, hb["points"][20]                 # the band: calm and sunny <= typical <= windy and grey
lo, hi = hb["short_below_range"]
assert lo is None or hi is None or lo <= hi, hb["short_below_range"]
assert all(a[1] >= b[1] for a, b in zip(hb["points"], hb["points"][1:])), "demand falls as it gets warmer"
# with only the settings (no learned capacity) there is no alternative-sensor curve
assert hb["capacity"] in ("learned", "table", "settings") and (hb["capacity"] == "learned" or hb["short_below_alt"] is None)
sb = hb["short_below"]
if sb is not None:                                      # below it the demand is more than the maximum
    below = [x for x in hb["points"] if x[0] <= sb - 1]
    assert all(x[1] > x[3] for x in below), (sb, below[:3])
# a learned capacity with a higher step for the alternative sensor's colder reading
co.capacity = {"levels": {"35": 4.0, "45": 5.5}, "slope": 0.05, "steps": [[-6, 45], [None, 35]]}
co.settings["use_alt"] = True; co.sources
co._sources["alt_sensor"] = co._sources.get("alt_sensor") or "switch.alt"
hb2 = co.heat_balance()
assert hb2["capacity"] == "learned", hb2
p0 = {x[0]: x for x in hb2["points"]}
assert p0[-3][4] is not None and p0[-3][4] >= p0[-3][3], p0[-3]
if hb2["short_below"] is not None and hb2["short_below_alt"] is not None:
    assert hb2["short_below_alt"] <= hb2["short_below"], hb2
print("heat balance ok", hb["capacity"], hb["short_below"], "| learned:", hb2["short_below"], hb2["short_below_alt"])
# the highest room temperature held over a day: per °C, typical / windy grey / calm sunny
for h in (hb, hb2):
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
print("max room ok", hb["max_room"][10], hb["max_room"][20], hb2["max_room"][20])
