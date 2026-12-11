"""Unit maps downloaded per Model (mapfile.py, ADR-0009): the file format, the hash check and the lookup with the
pump flow as an axis."""
import array, gzip, hashlib, importlib, json, math, os, sys, types
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
MF = importlib.import_module("wpo.mapfile")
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
head = {"format": 1, "name": "WH-TEST 5 1ph HP", "code": "TEST", "map_version": "t1", "order": order, "axes": ax}
data = gzip.compress(json.dumps(head).encode() + b"\n" + vals.tobytes())
entry = {"name": head["name"], "code": "TEST", "map_version": "t1", "size": len(data),
         "sha256": hashlib.sha256(data).hexdigest(), "electronics_kw": 0.01, "file": "TEST-t1.map.gz"}

# ---- the hash and size check
assert MF.verify(data, entry) is None
assert MF.verify(data + b"x", entry)                                   # size
assert MF.verify(data, {**entry, "sha256": "0" * 64})                   # hash
try:
    MF.load(data, {**entry, "map_version": "t2"}); raise AssertionError("version mismatch accepted")
except ValueError:
    pass
assert MF.entry_for("TEST", {"maps": [entry]}) is entry and MF.entry_for("WH-TEST 5 1ph HP", {"maps": [entry]}) is entry
assert MF.entry_for("OTHER", {"maps": [entry]}) is None

# ---- the lookup
u = MF.load(data, entry, lpm=12.0, pump_kw=lambda l: 0.002 * l)
assert u.n[0] == 3 and min(u.n) == 2                                    # the NaN ends one column after 2 points
q = u.heat(40, 0.0, 35.0, 75)
assert abs(q - 4.0) < 1e-4, q                                          # heat is linear: exact
hz, e = u.by_heat(4.0, 0.0, 35.0, 75)
assert abs(hz - 40) < 0.01, hz
ret = 35.0 - 4.0 / (CW * 12.0)
cop = 3 - 0.03 * (ret - 30)
assert abs(e - (4.0 / cop + 0.024 + 0.01)) < 0.02, e                   # + pump at 12 l/min + electronics (1/COP is curved: the 20 K grid adds ~1 %)
e8, e16 = u.by_heat(4.0, 0.0, 35.0, 75, lpm=8)[1], u.by_heat(4.0, 0.0, 35.0, 75, lpm=16)[1]
assert e8 != e16                                                       # the flow is a lookup axis
assert u.cop(4.0, 0.0, 35.0) > 2.5
assert u.heat(60, 10, 45, 50) > 0                                      # a corner column with its end: still a value
assert u.info()["map_version"] == "t1" and u.top_hz() == 60
print("mapfile ok")
