"""Unit maps downloaded per Model (models/unit_map.py and models/map_file.py, ADR-0009): the manifest (a Model in it is supported; which HeishaMon
string is which Model), the file format, the hash check and the lookup with the pump flow as an axis."""
import array, gzip, hashlib, importlib, itertools, json, math, os, sys, types
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
MF = importlib.import_module("wpo.models.unit_map")       # the catalogue: manifest, identify, verify, load
FF = importlib.import_module("wpo.models.map_file")       # the file: format, column rules, lookup
CW = 4.186 / 60.0

# ---- a synthetic map: heat = 0.1·Hz·(1 + 0.01·air), elec = heat / COP, COP = 3 + 0.05·(air) − 0.03·(ret − 30)
#      + 0.01·(lpm − 12); the last Hz point of one column is NaN (a column end)
ax = {"rh": [50, 100], "lpm": [6, 18], "air": [-10, 0, 10], "ret": [20, 40], "hz": [20, 40, 60]}
order = ["rh", "lpm", "air", "ret", "hz"]
vals = array.array("f")
for rh in ax["rh"]:
    for lpm in ax["lpm"]:
        for air in ax["air"]:
            for ret in ax["ret"]:
                for hz in ax["hz"]:
                    if air == 10 and ret == 40 and hz == 60 and rh == 50 and lpm == 6:
                        vals += array.array("f", [math.nan, math.nan]); continue
                    q = 0.1 * hz * (1 + 0.01 * air)
                    cop = 3 + 0.05 * air - 0.03 * (ret - 30) + 0.01 * (lpm - 12)
                    vals += array.array("f", [q, q / cop])
head = {"format": FF.FORMAT, "name": "WH-TEST 5 1ph HP", "code": "TEST", "map_version": "t1", "order": order,
        "axes": ax, "column_end": FF.COLUMN_END, "aux_loads": {"electronics_kw": 0.01}}
data = gzip.compress(json.dumps(head).encode() + b"\n" + vals.tobytes())
entry = {"code": "TEST", "model": "WH-TEST", "series": "T",
         "heishamon": [{"bytes": "AA BB CC DD EE FF 00 11 22 33", "label": "WH-TEST 5 1ph HP", "kw": 5},
                       {"bytes": "AA BB CC DD EE FF 00 11 22 34", "label": "WH-TEST 5 1ph HP (new version)", "kw": 5}],
         "aliases": ["MXTEST9"],
         "map": {"version": "t1", "file": "TEST-t1.map.gz", "url": "https://example.invalid/TEST-t1.map.gz",
                 "size": len(data), "sha256": hashlib.sha256(data).hexdigest()},
         "oem_validated": True, "user_validated": False}
man = {"format": 2, "maps": [entry]}

# ---- the one writer (the model build's build_maps uses it): parse() reads back what write() wrote, byte-for-byte
#      the same file for the same map (no time stamp in the gzip: a rebuild of the same map has the same hash)
w = FF.write(head, vals)
h2, v2 = FF.parse(w)
assert h2 == head and len(v2) == len(vals) and all((a == b) or (math.isnan(a) and math.isnan(b)) for a, b in zip(v2, vals))
assert FF.write(head, vals) == w

# ---- the hash and size check
assert MF.verify(data, entry) is None
assert MF.verify(data + b"x", entry)                                   # size
assert MF.verify(data, {**entry["map"], "sha256": "0" * 64})            # hash
try:
    MF.load(data, {**entry, "map": {**entry["map"], "version": "t2"}}); raise AssertionError("version mismatch accepted")
except ValueError:
    pass
assert MF.entry_for("TEST", man) is entry and MF.entry_for("OTHER", man) is None and MF.codes(man) == ["TEST"]

# ---- which Model a HeishaMon string is: two HeishaMon entries share the map; unknown = not supported
for raw in ("AA BB CC DD EE FF 00 11 22 34", "WH-TEST 5 1ph HP", "WH-TEST 5 1ph HP (new version)", "WH-TEST 5",
            "IDU: x ODU: WH-TEST", "WH-MXTEST9 9 3ph"):
    assert MF.identify(raw, man) is entry, raw
for raw in ("AA BB CC DD EE FF 00 11 22 99", "WH-OTHER 5 1ph HP", "", None):
    assert MF.identify(raw, man) is None, raw
# the shipped manifest: a K All-in-One 5 kW not in HeishaMon's table yet (issue #17, heishamon_models.yaml index null)
_real = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'custom_components', 'wp_optimizer', 'maps', 'manifest.json'), encoding='utf-8'))
assert (MF.identify("E2 D5 0D 99 94 02 D6 0F 66 95", _real) or {}).get("code") == "UDZ05KE5"
# an L All-in-One 9 kW with byte 8 0D, steerable (Tweakers 18 Dec 2026)
assert (MF.identify("E2 D5 0C 29 99 83 92 0D 29 98", _real) or {}).get("code") == "WDG09LE5"
# a split L 7 kW revised model (heishamon/HeishaMon PR #1162)
assert (MF.identify("E2 D5 0B 34 99 83 92 0D 28 98", _real) or {}).get("code") == "WDG07LE5"

# ---- the lookup
u = MF.load(data, entry, lpm=12.0, pump_kw=lambda l: 0.002 * l)
# at a return temperature (what the model build checks its interpolation error with): the map's own values, no pump
# and no electronics; on a grid point exact; a NaN corner is left out (the weights renormalised), not None
qa, ea = u.at_return(40, 0.0, 20.0, 50, 6)
assert abs(qa - 4.0) < 1e-5 and abs(ea - 4.0 / (3 + 0.3 - 0.06)) < 1e-5, (qa, ea)
assert u.at_return(50, 10.0, 40.0, 50, 6) is not None                  # next to the NaN column end
assert u.n[0] == 3 and min(u.n) == 2                                    # the NaN ends one column after 2 points
q = u.heat(40, 0.0, 35.0, 75)
assert abs(q - 4.0) < 1e-4, q                                          # heat is linear: exact
hz, e = u.by_heat(4.0, 0.0, 35.0, 75)
assert abs(hz - 40) < 0.01, hz
ret = 35.0 - 4.0 / (CW * 12.0)
cop = 3 - 0.03 * (ret - 30)
assert abs(e - (4.0 / cop + 0.024 + 0.01)) < 0.02, e                   # + pump at 12 l/min + the header's Electronics (1/COP is curved: the 20 K grid adds ~1 %)
e8, e16 = u.by_heat(4.0, 0.0, 35.0, 75, lpm=8)[1], u.by_heat(4.0, 0.0, 35.0, 75, lpm=16)[1]
assert e8 != e16                                                       # the flow is a lookup axis
assert u.el_kw == 0.01                                                  # the header's Electronics, added to the Map electricity
assert u.at_return(40, 0.0, 30.0, 75, 12.0)[1] < e                     # the map's own values: no Auxiliary load
# a map without its Auxiliary loads, of format 1 (the electronics in its values) or with other column rules: refused
_ent = lambda d: {**entry, "map": {**entry["map"], "size": len(d), "sha256": hashlib.sha256(d).hexdigest()}}
for bad, why in (({k: v for k, v in head.items() if k != "aux_loads"}, "aux_loads.electronics_kw"),
                 ({**head, "format": 1, "electronics_kw_included": 0.01}, "map format 1"),
                 ({**head, "column_end": "nan-ends"}, "column rules")):
    _old = FF.write(bad, vals)
    try:
        MF.load(_old, _ent(_old))
        raise AssertionError(f"accepted: {why}")
    except ValueError as ex:
        assert why in str(ex), ex
assert u.cop(4.0, 0.0, 35.0) > 2.5
assert u.heat(60, 10, 45, 50) > 0                                      # a corner column with its end: still a value
assert u.info()["map_version"] == "t1" and u.top_hz() == 60
# only the part a plan looks up (plan_process: its own process gets no more): exactly the same values there
part = u.part([60, None], [12.0], [1.0, 3.0])
assert len(part.v) < len(u.v) and len(part.n) == len(part.r) == part._s[0] * len(part.rh) == len(part.v) // (2 * len(u.hz))
for q, air, flow, rh in itertools.product((2.0, 4.0, 9.0), (1.0, 2.2, 3.0), (30.0, 45.0), (60, 68.5, None)):
    assert part.by_heat(q, air, flow, rh) == u.by_heat(q, air, flow, rh), (q, air, flow, rh)
    assert part.heat(45, air, flow, rh) == u.heat(45, air, flow, rh), (air, flow, rh)
# #67: less heat than the floor gives is not extrapolated below the map's lowest frequency: the floor's Hz and electricity
b = u.bottom_hz(); q_floor = u.heat(b, 0.0, 35.0, 75)
hz0, e0 = u.by_heat(0.6 * q_floor, 0.0, 35.0, 75); hzf, ef = u.by_heat(q_floor, 0.0, 35.0, 75)
assert abs(hz0 - b) < 1e-9 and hzf >= b - 0.05 and e0 is not None and ef is not None and e0 >= 0.9 * ef, (b, hz0, e0, hzf, ef)
print("mapfile ok")

# the unit view (architecture #3, 12 Dec 2026): bound() never changes the loaded map; max_hz follows the steps
_rows = [{"outdoor_c": -7.0, "max_hz": 50.0, "min_hz": 20.0}, {"outdoor_c": 2.0, "max_hz": 60.0, "min_hz": 20.0}]
_v = u.bound(_rows, [(-5.0, 45.0), (None, 70.0)], 15.0)
assert u.limits is None and u.steps is None and u.lpm == 12.0 and _v.lpm == 15.0 and _v.v is u.v
assert _v.max_hz(-6.0) == 45.0 and _v.max_hz(0.0) == 70.0          # the steps, not the rows' 60 / 50
assert u.bound(_rows).max_hz(0.0) == 60.0                            # no steps: the rows' nearest warmer point
assert _v.qmax(0.0, 35.0) > u.bound(_rows).qmax(0.0, 35.0)
print("unit view ok")
