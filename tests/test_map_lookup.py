"""The lookup in a unit map (tools/modelbuild/hw/map_file.MapUnit) over arrays: the same as its definition worked out one value at a
time (map_reference.py) and the same as for single numbers, on a made-up map with everything a real one has: columns
that end early or are empty, flat ones at the current limit; and at points outside the map."""
import array, importlib, math, os, random, sys, types
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]
sys.modules.setdefault("wpo", pkg)
from map_reference import Reference  # noqa: E402
sys.path.insert(0, os.path.join(HERE, ".."))
from tools.modelbuild import core  # noqa: E402
FF, UV = core.load_module("map_file"), core.load_module("models.unit_view")

AXES = {"rh": [40.0, 70.0, 100.0], "lpm": [7.0, 12.0, 20.0, 31.0], "air": [-20.0, -7.0, 0.0, 4.0, 12.0, 25.0],
        "ret": [15.0, 25.0, 35.0, 50.0, 60.0], "hz": [16.0, 24.0, 35.0, 47.0, 60.0, 80.0]}
rnd, vals = random.Random(5), array.array("f")


def some(low, high, *shape):
    return np.array([rnd.uniform(low, high) for _ in range(math.prod(shape))]).reshape(shape)


def solver(air, ret):
    """The heat pump at this air and return: solve(hz) for map_file.column(), with nothing above some Hz (warm air and
    cold water: nothing at all)."""
    per_hz, bend = 0.09 + 0.002 * air + rnd.uniform(-0.005, 0.005), rnd.uniform(0, 6e-4)
    top = 0.0 if air == 25.0 and ret == 15.0 else rnd.choice([99.0] * 5 + [15.0, 20.0, 30.0, 50.0])

    def solve(hz):
        q, cop = per_hz * hz - bend * hz * hz, max(1.2, 5.5 + 0.09 * air - 0.05 * ret - 0.01 * hz)
        return (q, q / cop + 0.05) if hz < top else (math.nan, math.nan)
    return solve


for limit in (None, 2.0, 1.4):                                          # per humidity: the current limit, kW
    for _lpm in AXES["lpm"]:
        for air in AXES["air"]:
            for ret in AXES["ret"]:
                vals.extend(FF.column(AXES["hz"], solver(air, ret), limit))
OTHER_KW = 0.01                                                         # the electronics; the pump: 2 W per l/min
u = FF.MapUnit({"axes": AXES}, vals, pump_kw=lambda lpm: 0.002 * lpm, electronics_kw=OTHER_KW)
slow = Reference(AXES, vals)

# ---- 40 conditions (outdoor air, humidity, pump flow), in each 60 heats and Hz with an outlet
N, K = 40, 60
air, rh, lpm = some(-25, 40, N, 1), some(30, 105, N, 1), some(6, 34, N, 1)
air[:6], rh[3:9], lpm[6:12] = 4.0, 70.0, 12.0                           # on the map's own points too
q, hz, flow = some(0.1, 7, N, K), some(10, 90, N, K), some(12, 75, N, K)
found, power = u.by_heat(q, air, flow, rh, lpm=lpm)
heat = u.heat(hz, air, flow, rh, lpm)
seen = dict.fromkeys(("nothing", "at the lowest Hz", "between", "at the limit", "beyond the map"), 0)
for i, j in np.ndindex(N, K):
    at = [float(x) for x in (air[i, 0], flow[i, j], rh[i, 0], lpm[i, 0])]
    q1, hz1 = float(q[i, j]), float(hz[i, j])
    one = u.heat(hz1, *at)
    assert abs(one - heat[i, j]) < 1e-9 and abs(one - slow.heat(hz1, *at)) < 1e-5, (hz1, at)
    one, want = u.at_return(hz1, *at), slow.at_return(hz1, *at)
    assert one is want is None or max(abs(a - b) for a, b in zip(one, want)) < 1e-5 * max(1.0, *want), (hz1, at)
    one, (want_hz, want) = u.by_heat(q1, *at[:3], lpm=at[3]), slow.by_heat(q1, *at)
    if want is None:
        assert one[1] is None and math.isnan(power[i, j]), (q1, at, one)
        seen["nothing"] += 1
        continue
    want += 0.002 * at[3] + OTHER_KW
    assert type(one[0]) is type(one[1]) is float                        # numpy's own type stays inside
    assert abs(one[0] / found[i, j] - 1) < 1e-9 and abs(one[1] - power[i, j]) < 1e-9, (q1, at, one)
    assert abs(one[0] / want_hz - 1) < 1e-5 and abs(one[1] - want) < 1e-5 * max(1.0, want), (q1, at, one, want_hz, want)
    seen["at the lowest Hz" if want_hz == AXES["hz"][0] else "at the limit" if want_hz in AXES["hz"]
         else "beyond the map" if want_hz > AXES["hz"][-1] else "between"] += 1
assert min(seen.values()) >= 20, seen
# one heat and outlet per condition: only the two return temperatures around it are read
for one, all_heats in zip(u.by_heat(q[:, 0], air[:, 0], flow[:, 0], rh[:, 0], lpm=lpm[:, 0]), (found, power)):
    assert np.allclose(one, all_heats[:, 0], rtol=1e-12, atol=0.0, equal_nan=True)
print(f"map lookup over arrays: {N * K} points as by definition and as one by one ({seen})")

# ---- the part of the map that some conditions read (what a plan's own process gets): the same numbers
few = np.flatnonzero((air[:, 0] > 0) & (air[:, 0] < 12) & (rh[:, 0] < 70))
part = u.cut_to(air[few], rh[few], lpm[few])
assert len(few) >= 3 and part.v.size < 0.5 * u.v.size, (few, part.v.size, u.v.size)
for a, b in zip(part.by_heat(q[few], air[few], flow[few], rh[few], lpm=lpm[few]), (found[few], power[few])):
    assert np.allclose(a, b, rtol=1e-12, atol=0.0, equal_nan=True)
print("map lookup: the part of the map for some conditions ok")

# ---- a table of heats and outlets in one condition, with the pump flows along an axis of their own; its COP
heats, outlets, flows = np.array([[2.0], [3.0], [5.0]]), np.array([20.0, 31.0, 44.0, 58.0]), np.array([8.0, 12.0, 17.5])
table, cops = u.by_heat(heats, 2.0, outlets, 85.0, lpm=flows[:, None, None])[1], u.cop(heats, 2.0, outlets, 85.0)
for k, i, j in np.ndindex(3, 3, 4):
    at = (float(heats[i, 0]), 2.0, float(outlets[j]), 85.0)
    assert abs(table[k, i, j] - u.by_heat(*at, lpm=float(flows[k]))[1]) < 1e-9 and abs(cops[i, j] - u.cop(*at)) < 1e-9
assert UV.cop_of(3.0, None) == 1.0 and list(UV.cop_of(3.0, np.array([math.nan, 1.0, 0.1]))) == [1.0, 3.0, 12.0]
print("map lookup: tables, pump flows and the COP ok")
